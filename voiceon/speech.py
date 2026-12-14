"""Language and voice selection, Silero synthesis and the client for the GPU voice worker."""
import io
import json
import logging
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
import urllib.request
from functools import lru_cache

import numpy as np
import soundfile as sf
from num2words import num2words

import translate
from ru import accent, translit
from . import ROOT, qwen_uk
from .http import HTTPException

log = logging.getLogger("voiceon")


# Russian text preparation (translit, RUAccent) and the Silero models list, copied from VoiceLab into ru/
RU = ROOT / "ru"

SPEAKER = os.environ.get("VOICEON_SPEAKER", "xenia")          # Silero v5_ru voice
EN_VOICE = os.environ.get("VOICEON_EN_VOICE", "en_0")         # Silero v3_en voice: en_0 .. en_117; en_0 picked by ear
# Each English paragraph is brought to xenia's active-speech level (measured: about -19 dBFS RMS) with the
# peak under -1 dBFS, so switching language mid-page does not jump in volume.
EN_TARGET_DB = float(os.environ.get("VOICEON_EN_TARGET_DB", "-19"))
SR = 48000
PAUSE = 0.25          # between sentence chunks of one long paragraph
MAX_CHUNK = 700       # characters per Silero call; longer paragraphs are split at sentence ends

THREADS = int(os.environ.get("VOICEON_THREADS", "8"))

ready = threading.Event()
model = None        # Silero v5_ru
en_model = None     # Silero v3_en, None when the file is not on disk

# OmniVoice voices are described, not named: these are the presets offered in the extension
# (any combination of OmniVoice's attribute words is accepted, see engines/catalog.json)
OMNI = "omnivoice:"
OMNI_PRESETS = ["female, middle-aged", "female, young adult", "male, middle-aged", "male, low pitch",
                "male, young adult", "female, elderly", "male, elderly"]
OMNI_LANGS = ("ru", "en", "zh", "uk")


def video_voice(voice):
    return (voice or "").startswith((OMNI, qwen_uk.PREFIX))


def dub_voice(lang, requested, previous):
    """An explicit choice takes precedence. Do not silently reuse an old Ukrainian engine."""
    if requested.startswith(qwen_uk.PREFIX):
        preset = requested[len(qwen_uk.PREFIX):]
        if lang != "uk" or preset not in OMNI_PRESETS:
            raise HTTPException(400, "Invalid Ukrainian voice")
        return requested if qwen_uk.weights() or qwen_uk.supported() else OMNI + preset
    if requested:
        return requested
    if lang == "uk":
        return (qwen_uk.PREFIX if qwen_uk.weights() or qwen_uk.supported() else OMNI) + OMNI_PRESETS[0]
    return previous or OMNI + OMNI_PRESETS[0]


def voices():
    """Voices per language ('random' Silero voices left out: they change every call). OmniVoice voices are
    listed for every language it reads; its worker starts on first use."""
    out = {"ru": [v for v in (model.speakers if model else [SPEAKER]) if v != "random"]}
    if model is None and (ROOT / ".venv/voiceon-only").exists():
        out.clear()
    if en_model:
        out["en"] = [v for v in en_model.speakers if v != "random"]
    if omnivoice_available():
        for lang in OMNI_LANGS:
            out[lang] = [OMNI + v for v in OMNI_PRESETS] + out.get(lang, [])
    return out


def effective(lang, voice=None):
    """(language, voice) a paragraph is really read with. An OmniVoice voice reads the supported languages as they are;
    Silero needs ru (or en with its English model); an unknown voice falls back to the language's default."""
    if (voice or "").startswith(OMNI) and omnivoice_available():
        return lang, voice
    if lang == "ru" and model is None and (ROOT / ".venv/voiceon-only").exists():
        return lang, OMNI + OMNI_PRESETS[0]
    if lang in ("zh", "uk") or (lang == "en" and en_model is None):
        if omnivoice_available():
            return lang, OMNI + OMNI_PRESETS[0]
        if lang == "en":
            raise HTTPException(503, "No English voice is installed. Run sh install.sh --cpu in the VoiceOn folder and restart the server.", "missingEnglish")
        if lang == "uk":
            raise HTTPException(503, "Ukrainian requires OmniVoice.", "missingUkrainian")
        raise HTTPException(503, "To read Chinese, install OmniVoice with CUDA or ROCm support.", "missingChinese")
    selected_model = en_model if lang == "en" else model
    default = EN_VOICE if lang == "en" else SPEAKER
    return lang, voice if selected_model and voice in selected_model.speakers else default

LAT = re.compile(r"[A-Za-z]")
CYR_ALL = re.compile(r"[А-Яа-яЁё]")


def detect(text, hint="ru"):
    """'en' when Latin letters make up more than half of the letters; no letters -> the page's hint.
    A Russian paragraph full of English names stays Russian: translit reads the names."""
    lat, cyr = len(LAT.findall(text)), len(CYR_ALL.findall(text))
    if lat + cyr == 0:
        return hint
    return "en" if lat > cyr else "ru"


CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def resolve(text, mode, hint):
    if mode in OMNI_LANGS:
        return mode
    if len(CJK.findall(text)) > len(LAT.findall(text)) + len(CYR_ALL.findall(text)):
        return "zh"
    hint = "en" if (hint or "").lower().startswith("en") else "ru"
    return detect(text, hint)


SENT_END = re.compile(r"(?<=[.!?…»”\"])\s+")
CYR = re.compile(r"[А-Яа-яЁё]")


def split_long(text, limit=MAX_CHUNK):
    """Cut a paragraph longer than `limit` at sentence ends (Silero is happiest below ~1000 chars). A piece with
    no sentence end in reach (terminal output, code, long lists) is cut at the last space before the limit:
    Silero refuses such text whole ("probably it's too long")."""
    if len(text) <= limit:
        return [text]
    pieces = []
    for sent in SENT_END.split(text):
        while len(sent) > limit:
            cut = sent.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            pieces.append(sent[:cut].strip()); sent = sent[cut:].strip()
        if sent:
            pieces.append(sent)
    out, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) + 1 > limit:
            out.append(cur); cur = piece
        else:
            cur = f"{cur} {piece}".strip()
    if cur:
        out.append(cur)
    return out


def clean(text):
    text = re.sub(r"[​‌‍﻿­]", "", text)       # zero-width, soft hyphen
    text = re.sub(r"\s+", " ", text).strip()
    return text


def synthesize(text, lang, voice, duration=None):
    """Paragraph -> (float32 mono, sample rate). duration (OmniVoice only): speak exactly this many seconds."""
    if voice and voice.startswith(OMNI):
        return worker_synth(clean(text), lang, voice[len(OMNI):], duration)
    if lang == "en" and en_model is not None:
        return synthesize_en(text, voice), SR
    return synthesize_ru(text, voice), SR


YEAR = re.compile(r"(?<![\d.,])(1[1-9]\d\d|20\d\d)(?![\d.,]\d)")
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")


def english_numbers(text):
    """Silero v3_en drops digits: years as years (2015 -> twenty fifteen), the rest as cardinals."""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)                     # 25,000 -> 25000
    text = re.sub(r"(\d)\s?%", r"\1 percent", text).replace("&", " and ")
    text = YEAR.sub(lambda m: num2words(int(m.group(1)), lang="en", to="year"), text)
    def card(m):
        raw = m.group(0)
        return num2words(float(raw) if "." in raw else int(raw), lang="en")
    return NUMBER.sub(card, text)


def synthesize_en(text, voice=None):
    text = english_numbers(clean(text))
    text = CYR_ALL.sub("", text)                         # stray Cyrillic: v3_en has no letters for it
    chunks = []
    for part in split_long(text):
        if not LAT.search(part):
            continue
        a = en_model.apply_tts(text=part, speaker=voice or EN_VOICE, sample_rate=SR).numpy()
        chunks += [a, np.zeros(int(PAUSE * SR), dtype=np.float32)]
    if not chunks:
        return np.zeros(int(0.3 * SR), dtype=np.float32)
    return match_level(np.concatenate(chunks[:-1]), SR)


def match_level(a, sr, target_db=None, peak=0.89):
    """Gain so the RMS of the speech frames (30 ms, above -45 dBFS) hits target_db; never past `peak`."""
    target_db = EN_TARGET_DB if target_db is None else target_db
    f = int(0.03 * sr); n = len(a) // f
    if n == 0 or not np.any(a):
        return a
    rms = np.sqrt((a[: n * f].reshape(n, f) ** 2).mean(1))
    act = rms[rms > 10 ** (-45 / 20)]
    if not len(act):
        return a
    gain = min(10 ** (target_db / 20) / float(np.sqrt((act ** 2).mean())), peak / float(np.abs(a).max()))
    return (a * gain).astype(np.float32)


def synthesize_ru(text, voice=None):
    """Paragraph -> float32 mono at SR. The VoiceLab pipeline, as in voice_book.py: stress and yo always."""
    text = clean(text)
    text = translit.transliterate(text)
    chunks = []
    for part in split_long(text):
        if not CYR.search(part):
            continue
        marked = accent.accent(part)
        a = model.apply_tts(text=marked, speaker=voice or SPEAKER, sample_rate=SR, put_accent=True, put_yo=True).numpy()
        chunks += [a, np.zeros(int(PAUSE * SR), dtype=np.float32)]
    if not chunks:
        return np.zeros(int(0.3 * SR), dtype=np.float32)
    return np.concatenate(chunks[:-1])

# ---- GPU worker (worker/tts_worker.py, its own environment .venv-tts) ---------------------------------
WORKER = f"http://127.0.0.1:{os.environ.get('VOICEON_WORKER_PORT', '3615')}"
WORKER_PY = ROOT / ".venv-tts" / "bin" / "python"
OMNI_MODEL = pathlib.Path(os.environ.get("VOICEON_MODELS", pathlib.Path.home() / "Models" / "tts")) / "OmniVoice" / "model.safetensors"
worker_start = threading.Lock()


def worker_up():
    try:
        with urllib.request.urlopen(WORKER + "/health", timeout=2) as reply:
            health = json.load(reply)
        return bool(health.get("ok") and health.get("device") != "cpu")
    except Exception:
        return False


@lru_cache(maxsize=2)


def worker_has_gpu(python):
    # The server uses CPU-only torch even on GPU installations. Probe the worker's interpreter.
    try:
        check = subprocess.run([str(python), "-c", "import torch, sys; sys.exit(not torch.cuda.is_available())"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return check.returncode == 0
    except OSError:
        return False


def omnivoice_available():
    if WORKER_PY.is_file() and OMNI_MODEL.is_file():
        return worker_has_gpu(WORKER_PY)
    return worker_up()


def require_dub_voice(voice):
    if video_voice(voice) and not omnivoice_available():
        raise HTTPException(503, "Video voice-over requires OmniVoice on a CUDA or ROCm GPU. Run sh install.sh on a supported GPU machine. "
                                 "Page reading works on CPU.", "videoRequiresGPU")


def ensure_worker():
    """Start the GPU worker if it is not running (detached, logs/worker.log), wait until it answers."""
    if worker_up():
        return
    with worker_start:
        if worker_up():
            return
        if not WORKER_PY.exists():
            raise RuntimeError("GPU voices need .venv-tts (see README)")
        (ROOT / "logs").mkdir(exist_ok=True)
        with open(ROOT / "logs" / "worker.log", "ab") as out:
            subprocess.Popen([str(WORKER_PY), str(ROOT / "worker" / "tts_worker.py"), "--preload"], cwd=ROOT,
                             stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        for _ in range(120):
            time.sleep(1)
            if worker_up():
                log.info("GPU worker started")
                return
        raise RuntimeError("GPU worker did not start, see logs/worker.log")


def worker_synth(text, lang, voice, duration=None):
    ensure_worker()
    body = {"engine": "omnivoice", "text": text, "lang": lang, "voice": voice}
    if duration:
        body["duration"] = round(float(duration), 2)
    req = urllib.request.Request(WORKER + "/synth", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        audio, sr = sf.read(io.BytesIO(r.read()), dtype="float32")
    return match_level(audio, sr), sr


BATCH_PHRASES = int(os.environ.get("VOICEON_BATCH", "8"))


def qwen_batch(texts, voice, estimate):
    preset = voice[len(qwen_uk.PREFIX):]
    if preset not in OMNI_PRESETS:
        raise ValueError("invalid Qwen reference")
    ref = "uk-" + "".join(c if c.isalnum() else "_" for c in preset) + ".wav"
    if not (ROOT / "cache/voices" / ref).is_file():
        # The OmniVoice worker persists its Ukrainian reference and transcript on first use.
        worker_synth("Добрий день.", "uk", preset)
        if not (ROOT / "cache/voices" / ref).is_file():
            raise OSError("Ukrainian voice reference unavailable")
    limit = min(900, max(120, int(estimate * 25 + 32)))
    clips = qwen_uk.worker.batch([clean(t) for t in texts], ref, limit)
    return [(match_level(c, 24000), 24000) if len(c) else (c, 24000) for c in clips]


def worker_synth_batch(items, *, steps=32):
    """[{text, lang, voice (OmniVoice description), duration}] -> [(audio, sr)], one GPU call."""
    import base64
    ensure_worker()
    body = {"engine": "omnivoice", "steps": steps, "items": [{**i, "text": clean(i["text"])} for i in items]}
    req = urllib.request.Request(WORKER + "/synth_batch", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        res = json.load(r)
    return [(match_level(np.frombuffer(base64.b64decode(a), dtype="<f4").copy(), res["sr"]), res["sr"]) for a in res["audio"]]


ASR_DIR = pathlib.Path(os.environ.get("VOICEON_ASR_DIR", pathlib.Path.home() / "Models" / "asr" / "whisper-large-v3"))


def asr_device(prepare=None):
    """Where Whisper runs: "gpu" (main mode) or "cpu" (fallback). Setting asr_device in config.json: auto, gpu, cpu."""
    try:
        want = json.loads(translate.CONFIG.read_text()).get("asr_device", "auto")
    except (OSError, ValueError):
        want = "auto"
    if want == "cpu":
        return "cpu"
    from . import models
    if WORKER_PY.exists() and prepare and not models.installed("whisper"):
        prepare("whisper")
    can = WORKER_PY.exists() and models.installed("whisper")
    if want == "gpu" and not can:
        log.warning("asr_device=gpu, but .venv-tts or %s is missing: CPU", ASR_DIR)
    return "gpu" if can else "cpu"


def worker_asr(path, windows, lang):
    """One batch of speech windows recognised by Whisper on the card -> ([[{text, start, end}]], language)."""
    ensure_worker()
    body = {"path": path, "windows": [list(w) for w in windows], "lang": lang}
    req = urllib.request.Request(WORKER + "/asr", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        res = json.load(r)
    return res["windows"], res["language"]


def load_models():
    global model
    if (ROOT / ".venv/voiceon-only").exists():
        ready.set()
        log.info("ready in video-only mode")
        return
    t0 = time.time()
    import torch
    torch.set_num_threads(THREADS)
    from silero import silero_tts
    cwd = os.getcwd()
    os.chdir(RU)                # silero_tts reads latest_silero_models.yml from the cwd
    try:
        model, _ = silero_tts(language="ru", speaker="v5_ru")
    finally:
        os.chdir(cwd)
    log.info("silero loaded in %.1fs", time.time() - t0)
    t1 = time.time()
    accent.load()
    log.info("ruaccent loaded in %.1fs", time.time() - t1)
    accent.accent("Проверка связи.")  # warm the omograph model once
    model.apply_tts(text="Проверка.", speaker=SPEAKER, sample_rate=SR, put_accent=True, put_yo=True)
    load_english()
    ready.set()
    log.info("ready in %.1fs total", time.time() - t0)


def load_english():
    """Silero v3_en from the silero package's model folder; only if the file is already there."""
    global en_model
    from silero import silero_tts
    path = pathlib.Path(sys.modules["silero"].__file__).parent / "model" / "v3_en.pt"
    if not path.is_file():
        log.warning("no %s: English reading needs OmniVoice or installation of the English Silero model", path)
        return
    t0 = time.time()
    cwd = os.getcwd()
    os.chdir(RU)
    try:
        m, _ = silero_tts(language="en", speaker="v3_en")
        m.apply_tts(text="Ready.", speaker=EN_VOICE, sample_rate=SR)
        en_model = m
        log.info("silero v3_en loaded in %.1fs (voice %s)", time.time() - t0, EN_VOICE)
    except Exception as e:
        log.warning("English Silero could not load: %s", e)
    finally:
        os.chdir(cwd)
