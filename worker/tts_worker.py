#!/usr/bin/env python3
"""VoiceOn GPU voice worker: runs GPU voice models for the main server (docs/spec/product.md).

  .venv-tts/bin/python worker/tts_worker.py          # http://127.0.0.1:3615, loopback only

The main server runs on CPU (Silero, translation, captions); GPU models need torch with ROCm/CUDA, so they live
in this separate process and environment (.venv-tts). Models load on first use and stay in GPU memory.

  GET  /health   {"ok", "loaded": [...], "device", "vram_gb"}
  POST /synth    {"engine": "omnivoice", "text": "...", "lang": "ru", "voice": "female, middle-aged",
                  "duration": 8.0 (optional: speak exactly this many seconds)}  -> audio/wav
  POST /synth_batch {"engine": "omnivoice", "steps": 32 (default), 16 or 8, "items": [{"text", "lang", "voice", "duration"}, ...]}
                 -> {"sr", "audio": [base64 float32 little-endian, ...]}: one GPU call for the whole batch
  POST /asr      {"path": "16 kHz mono float32 file", "windows": [[start, end], ...] seconds, "lang": "zh" or null}
                 -> {"windows": [[{"text", "start", "end"}, ...] per window, seconds from its start], "language"}
                 Whisper large-v3 on the card; it is unloaded after ASR_IDLE seconds without work.
"""
import base64, io, json, logging, os, pathlib, sys, threading, time
from http.server import ThreadingHTTPServer

# The GPU environment launches this file directly from its worker directory.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from configfile import DUB_STEPS
from local_http import LoopbackRequestHandler

os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
# Transformers also loads kernels for OmniVoice's nested audio tokenizer. Use the
# installed PyTorch kernels by default so a fresh machine can speak offline.
os.environ.setdefault("USE_HUB_KERNELS", "0")

# MIOpen (ROCm) measures every convolution algorithm on each new input length before choosing one. Every batch of
# phrases has its own length, so that cost 15-25 s a batch; FAST picks by heuristic (docs/spec/video-dub.md, v3).
os.environ.setdefault("MIOPEN_FIND_MODE", "FAST")

import numpy as np
import soundfile as sf
import torch

HOST, PORT = "127.0.0.1", int(os.environ.get("VOICEON_WORKER_PORT", "3615"))
MODELS = pathlib.Path(os.environ.get("VOICEON_MODELS", pathlib.Path.home() / "Models" / "tts"))
ASR_MODEL = pathlib.Path(os.environ.get("VOICEON_ASR_DIR", pathlib.Path.home() / "Models" / "asr" / "whisper-large-v3"))
ASR_BEAMS = int(os.environ.get("VOICEON_ASR_BEAMS", "5"))
VOICES = pathlib.Path(__file__).resolve().parent.parent / "cache" / "voices"   # one reference recording per voice
ASR_IDLE = int(os.environ.get("VOICEON_ASR_IDLE", "300"))   # seconds: then the memory goes back to voice and LLM
log = logging.getLogger("worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
gpu = threading.Lock()            # one generation at a time on the GPU
loaded = {}
loading = threading.Lock()        # one model loads at a time


# A phrase spoken at its own pace gets this much more time than the model's estimate from the text: the estimate
# is tight, and an abbreviation ("KPA" is three letters, said as three syllables) left the last word cut ("Held with
# Splendor" came out "...with Splint", 2026-12-06). The model trims the silence it does not use.
ROOM = 1.12


class OmniVoiceEngine:
    """A voice description ("female, middle-aged") makes the model invent a new person on every call, so a dub
    spoken in batches changed speaker from batch to batch (2026-12-06). Each description is therefore spoken once,
    as a reference recording kept in cache/voices/, and every phrase is cloned from it: one person per voice."""
    LANGS = {"ru": "Russian", "en": "English", "zh": "Chinese", "de": "German", "fr": "French", "es": "Spanish",
             "uk": "Ukrainian", "ja": "Japanese", "ko": "Korean"}
    DEFAULT_VOICE = "female, middle-aged"
    # what the reference recording says: plain narration, 6-8 seconds
    REF_TEXT = {"uk": "Добрий день. Сьогодні я розповім, як це працює, і покажу все на простому прикладі.",
                "ru": "Добрый день. Сегодня я расскажу, как это устроено, и покажу всё на простом примере.",
                "en": "Good afternoon. Today I will explain how this works and show it on a simple example.",
                "zh": "大家好。今天我来讲一讲这个是怎么工作的，并用一个简单的例子来演示。"}
    SEED = 7                      # the same description gives the same person on every machine that builds it

    def __init__(self):
        from omnivoice import OmniVoice
        t = time.time()
        self.m = OmniVoice.from_pretrained(str(MODELS / "OmniVoice"), device_map="cuda:0", dtype=torch.float16)
        self.sr = 24000
        self.prompts = {}
        log.info("omnivoice loaded in %.1fs", time.time() - t)

    def speaker(self, lang, voice):
        """The voice clone prompt of (language, description): from memory, from disk, or made now."""
        from omnivoice.models.omnivoice import VoiceClonePrompt
        voice = voice or self.DEFAULT_VOICE
        key = (lang, voice)
        if key in self.prompts:
            return self.prompts[key]
        name = f"{lang}-" + "".join(c if c.isalnum() else "_" for c in voice)
        path = VOICES / f"{name}.pt"
        if path.exists():
            prompt = VoiceClonePrompt.load(str(path), map_location="cuda:0")
        else:
            text = self.REF_TEXT.get(lang, self.REF_TEXT["en"])
            torch.manual_seed(self.SEED)
            audio = self.m.generate(text=text, language=self.LANGS.get(lang, lang), instruct=voice)[0]
            audio = np.asarray(audio, dtype=np.float32)
            prompt = self.m.create_voice_clone_prompt(ref_audio=(torch.from_numpy(audio), self.sr), ref_text=text)
            VOICES.mkdir(parents=True, exist_ok=True)
            prompt.save(str(path))
            sf.write(VOICES / f"{name}.wav", audio, self.sr)      # to listen to who this voice is
            log.info("voice %s made: %.1fs reference", name, len(audio) / self.sr)
        self.prompts[key] = prompt
        return prompt

    def synth(self, text, lang, voice=None, duration=None):
        audio = self.m.generate(text=text, language=self.LANGS.get(lang, lang),
                                voice_clone_prompt=self.speaker(lang, voice), duration=duration)[0]
        return np.asarray(audio, dtype=np.float32), self.sr

    def synth_batch(self, items, *, steps=32):
        """Several phrases in one generate() call: the model's fixed cost per call is paid once."""
        temperatures = {i.get("position_temperature", 5.0) for i in items}
        if len(temperatures) != 1 or not temperatures <= {0.0, 2.5, 5.0}:
            raise ValueError("expected one supported position temperature per batch")
        audios = self.m.generate(text=[i["text"] for i in items], num_step=steps,
                                 position_temperature=temperatures.pop(),
                                 language=[self.LANGS.get(i.get("lang"), i.get("lang")) for i in items],
                                 voice_clone_prompt=[self.speaker(i.get("lang"), i.get("voice")) for i in items],
                                 duration=[i.get("duration") for i in items],
                                 speed=[None if i.get("duration") else 1 / ROOM for i in items])
        return [np.asarray(a, dtype=np.float32) for a in audios], self.sr


def tie_output(m):
    """Whisper's output layer is its decoder's token embedding: the checkpoint has no proj_out of its own. Once
    (2026-12-06, transformers 5.26) a load left proj_out on the meta device, .to("cuda") failed and recognition fell
    back to the CPU, seven times slower. Tied here by hand whenever it is not tied already."""
    emb = m.model.decoder.embed_tokens.weight
    if m.proj_out.weight is not emb:
        log.warning("whisper proj_out was not tied to embed_tokens (%s): tied now",
                    "left unloaded" if m.proj_out.weight.is_meta else "a copy")
        m.proj_out.weight = emb
    return m


class WhisperEngine:
    """Whisper large-v3 (transformers, fp16): windows of speech of up to 30 s, in one batch."""
    SR = 16000

    def __init__(self):
        from transformers import WhisperForConditionalGeneration, WhisperProcessor
        t = time.time()
        folder = ASR_MODEL
        if not (folder / "model.safetensors").is_file():
            folder = pathlib.Path(__file__).resolve().parents[1] / ".venv-tts/voiceon-models/whisper"
        self.proc = WhisperProcessor.from_pretrained(str(folder), local_files_only=True)
        m = WhisperForConditionalGeneration.from_pretrained(str(folder), local_files_only=True, dtype=torch.float16)
        self.m = tie_output(m).to("cuda:0").eval()
        log.info("whisper loaded in %.1fs", time.time() - t)

    def language(self, feats):
        """The language most windows are in, as Whisper's code ("zh")."""
        ids = self.m.detect_language(input_features=feats).tolist()
        codes = [self.proc.tokenizer.convert_ids_to_tokens(i).strip("<|>") for i in ids]
        return max(set(codes), key=codes.count)

    @torch.inference_mode()
    def run(self, pcm, windows, lang=None):
        pieces = [pcm[int(s * self.SR):int(e * self.SR)] for s, e in windows]
        feats = self.proc.feature_extractor(pieces, sampling_rate=self.SR, return_tensors="pt").input_features
        feats = feats.to("cuda:0", torch.float16)
        lang = lang or self.language(feats)
        seqs = self.m.generate(feats, language=lang, task="transcribe", return_timestamps=True, num_beams=ASR_BEAMS)
        if not torch.is_tensor(seqs):
            seqs = seqs["sequences"]
        out = []
        for seq in seqs:
            dec = self.proc.tokenizer.decode(seq, output_offsets=True, skip_special_tokens=True)
            out.append([{"text": o["text"], "start": float(o["timestamp"][0]),
                         "end": float(o["timestamp"][1] if o["timestamp"][1] is not None else o["timestamp"][0])}
                        for o in dec.get("offsets", [])])
        return out, lang


ENGINES = {"omnivoice": OmniVoiceEngine, "whisper": WhisperEngine}
used = {}                         # engine -> when it last worked


def unload_idle():
    """Whisper is needed for minutes per video; its 3.5 GB go back to the voice and the local translator."""
    while True:
        time.sleep(30)
        with gpu:
            if "whisper" in loaded and time.time() - used.get("whisper", 0) > ASR_IDLE:
                del loaded["whisper"]
                torch.cuda.empty_cache()
                log.info("whisper unloaded after %ds idle", ASR_IDLE)


def engine(name):
    if name not in ENGINES:
        raise KeyError(f"unknown engine '{name}'")
    with loading:                     # two requests at once loaded the same model twice, side by side
        if name not in loaded:
            loaded[name] = ENGINES[name]()
        return loaded[name]


class Handler(LoopbackRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, obj):
        self.reply(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        if self.path != "/health":
            return self.json(404, {"detail": "not found"})
        self.json(200, {"ok": True, "loaded": sorted(loaded), "engines": sorted(ENGINES),
                        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
                        "vram_gb": round(torch.cuda.memory_allocated() / 2**30, 2) if torch.cuda.is_available() else 0})

    def do_POST(self):
        if self.path == "/synth_batch":
            return self.batch()
        if self.path == "/asr":
            return self.asr()
        if self.path != "/synth":
            return self.json(404, {"detail": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            text = (req.get("text") or "").strip()
            if not text:
                return self.json(422, {"detail": "empty text"})
            t = time.time()
            with gpu:
                eng = engine(req.get("engine", "omnivoice"))
                audio, sr = eng.synth(text, req.get("lang", "en"), req.get("voice"), req.get("duration"))
            buf = io.BytesIO(); sf.write(buf, audio, sr, format="WAV", subtype="PCM_16")
            log.info("%s %s %.1fs -> %.1fs audio", req.get("engine", "omnivoice"), req.get("lang"),
                     time.time() - t, len(audio) / sr)
            self.reply(200, buf.getvalue(), "audio/wav")
        except KeyError as e:
            self.json(400, {"detail": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            log.error("synthesis failed (%s)", type(e).__name__)
            self.json(500, {"detail": f"{type(e).__name__}: {e}"})


    def batch(self):
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            steps = req.get("steps", 32)
            if type(steps) is not int or steps not in DUB_STEPS:
                return self.json(422, {"detail": "steps must be 8, 16 or 32"})
            items = [i for i in req.get("items", []) if (i.get("text") or "").strip()]
            if not items:
                return self.json(422, {"detail": "no items"})
            t = time.time()
            with gpu:
                audios, sr = engine(req.get("engine", "omnivoice")).synth_batch(items, steps=steps)
            log.info("batch of %d: %.1fs -> %.1fs audio (%d steps)", len(items), time.time() - t,
                     sum(len(a) for a in audios) / sr, steps)
            self.json(200, {"sr": sr, "audio": [base64.b64encode(a.astype("<f4").tobytes()).decode() for a in audios]})
        except KeyError as e:
            self.json(400, {"detail": str(e)})
        except Exception as e:
            log.error("batch synthesis failed (%s)", type(e).__name__)
            self.json(500, {"detail": f"{type(e).__name__}: {e}"})


    def asr(self):
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            pcm = np.fromfile(req["path"], dtype=np.float32)
            wins = [tuple(w) for w in req.get("windows", [])]
            if not wins:
                return self.json(422, {"detail": "no windows"})
            t = time.time()
            with gpu:
                torch.cuda.empty_cache()           # memory the voice keeps cached goes to Whisper, and back after
                segs, lang = engine("whisper").run(pcm, wins, req.get("lang"))
                used["whisper"] = time.time()
                torch.cuda.empty_cache()
            log.info("asr %s: %d windows, %.0fs of speech in %.1fs", lang, len(wins), sum(e - s for s, e in wins),
                     time.time() - t)
            self.json(200, {"windows": segs, "language": lang})
        except (KeyError, FileNotFoundError) as e:
            self.json(400, {"detail": f"{type(e).__name__}: {e}"})
        except Exception as e:
            log.exception("asr failed")
            self.json(500, {"detail": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.daemon_threads = True
    log.info("worker on http://%s:%d, models in %s", HOST, PORT, MODELS)
    if "--preload" in sys.argv:
        threading.Thread(target=lambda: engine("omnivoice"), daemon=True).start()
    threading.Thread(target=unload_idle, daemon=True).start()
    httpd.serve_forever()
