"""The article's paragraph queue, playhead, audio cache and reader endpoints."""
import collections
import hashlib
import io
import logging
import os
import threading
import time

import soundfile as sf

from . import speech
from .http import BaseModel, HTTPException, Response

log = logging.getLogger("voiceon")


CACHE_BYTES = 400 * 1024 * 1024
# Paragraphs synthesised ahead of the one being fetched. Queueing a whole article at once kept a core busy
# for minutes on long pages (terminal dumps of 90-180 s of speech) while one paragraph was heard.
AHEAD = int(os.environ.get("VOICEON_AHEAD", "4"))

lock = threading.Condition()


class Job:
    __slots__ = ("id", "text", "lang", "voice", "state", "wav", "error", "done", "seconds")

    def __init__(self, id, text, lang, voice):
        self.id, self.text, self.lang, self.voice = id, text, lang, voice
        self.state, self.wav, self.error, self.seconds = "pending", b"", "", 0.0
        self.done = threading.Event()


jobs = collections.OrderedDict()   # id -> Job, LRU by last access (done jobs hold their WAV)
pending = collections.deque()      # ids waiting for the worker, in play order
current_session = None
session_order = []                 # ids of the current page in reading order
session_index = {}                 # id -> position in session_order
playhead = 0                       # position the player last asked for (where newly translated phrases are wanted)
cache_bytes = 0


def job_id(text, lang, voice):
    return hashlib.sha1(f"{lang}:{voice}\0{text}".encode("utf-8")).hexdigest()[:20]


def touch(job):
    jobs.move_to_end(job.id)


def evict():
    global cache_bytes
    while cache_bytes > CACHE_BYTES and jobs:
        for jid, j in list(jobs.items()):
            if j.state == "done" and jid not in pending:
                cache_bytes -= len(j.wav); del jobs[jid]; break
        else:
            return


def to_wav(audio, sr):
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def worker():
    global cache_bytes
    if not (speech.ROOT / ".venv/voiceon-only").exists():
        import torch
        torch.set_num_threads(speech.THREADS)
    while True:
        with lock:
            while not pending:
                lock.wait()
            job = jobs[pending.popleft()]
            job.state = "running"
        t0 = time.time()
        try:
            audio_, sr = speech.synthesize(job.text, job.lang, job.voice)
            wav = to_wav(audio_, sr)
            with lock:
                job.wav, job.state, job.seconds = wav, "done", len(audio_) / sr
                cache_bytes += len(wav); evict()
            log.info("synth %s %s/%s %5.2fs -> %5.1fs audio", job.id, job.lang, job.voice, time.time() - t0, job.seconds)
        except Exception as e:  # a bad paragraph must not stop the page
            with lock:
                job.state, job.error = "error", f"{type(e).__name__}: {e}"
            log.error("synth %s %s/%s failed (%s)", job.id, job.lang, job.voice, type(e).__name__)
        job.done.set()


def enqueue(text, lang, voice=None, front=False, queue=True):
    """Register a paragraph; returns its Job. Done jobs are reused, pending ones can be moved to the front.
    queue=False only registers it: the reading window (want) decides when it is synthesised."""
    lang, voice = speech.effective(lang, voice)
    job = register(job_id(text, lang, voice), text, lang, voice)
    if queue:
        push(job, front)
    return job


def register(jid, text, lang, voice):
    """The Job for jid, made (or remade after an error) if needed. text may be None: a phrase still being
    translated; it is not queued until its text arrives."""
    with lock:
        job = jobs.get(jid)
        if job is None or job.state == "error":
            job = jobs[jid] = Job(jid, text, lang, voice)
        touch(job)
        return job


def push(job, front=False):
    """Queue a pending job that has its text (to the front for a paragraph the player is waiting for)."""
    with lock:
        if job.state != "pending" or job.text is None:
            return
        if job.id in pending:
            if front and pending[0] != job.id:
                pending.remove(job.id); pending.appendleft(job.id)
        else:
            (pending.appendleft if front else pending.append)(job.id)
        lock.notify()


def want(idx):
    """Put paragraphs idx .. idx+AHEAD of the current page at the front of the queue, in reading order.
    Nothing is dropped: a paragraph the player is already waiting for must stay queued. Call under `lock`."""
    for jid in reversed(session_order[idx: idx + AHEAD + 1]):
        job = jobs.get(jid)
        if job is None or job.state != "pending" or job.text is None:
            continue
        if jid in pending:
            pending.remove(jid)
        pending.appendleft(jid)
    lock.notify()


def begin_session(session):
    """Discard pending requests when changing pages."""
    global current_session
    with lock:
        if session != current_session:
            current_session = session
            pending.clear()


def set_order(paragraphs):
    """Set reading order and queue its first window."""
    with lock:
        session_order[:] = [job.id for job in paragraphs]
        session_index.clear()
        session_index.update({jid: i for i, jid in reversed(list(enumerate(session_order)))})
        want(0)


def fill_translations(paragraphs, texts, session, *, fallback=False):
    """Supply delayed text to registered phrases; wake the window at the current playhead."""
    with lock:
        for job, text in zip(paragraphs, texts):
            if job.text is None:
                job.text = speech.clean(text)
        if fallback or session == current_session:
            want(playhead)


class Prefetch(BaseModel):
    paragraphs: list[str]
    session: str = ""
    lang: str = "auto"      # auto | ru | en
    hint: str = ""          # the page's <html lang>, for paragraphs without letters
    voices: dict[str, str] = {}   # {"ru": "xenia", "en": "en_0"}; missing or unknown -> the default voice


class Synth(BaseModel):
    text: str
    lang: str = "auto"
    hint: str = ""
    voice: str = ""


def wait_ready():
    if not speech.ready.wait(timeout=180):
        raise HTTPException(503, "models are still loading")


def health():
    available = speech.voices() if speech.ready.is_set() else {}
    defaults = {}
    for lang, choices in available.items():
        default = {"ru": speech.SPEAKER, "en": speech.EN_VOICE}.get(lang)
        defaults[lang] = default if default in choices else choices[0]
    dub_voices = dict(available)
    if "uk" in available and (speech.qwen_uk.weights() or speech.qwen_uk.supported()):
        dub_voices["uk"] = [speech.qwen_uk.PREFIX + v for v in speech.OMNI_PRESETS] + available["uk"]
    with lock:
        return {"dub_voices": dub_voices, "ok": True, "ready": speech.ready.is_set(), "speaker": speech.SPEAKER, "queue": len(pending),
                "langs": list(available), "en_voice": defaults.get("en"),
                "voices": available, "default_voices": defaults,
                "cached": sum(1 for j in jobs.values() if j.state == "done"), "sample_rate": speech.SR}


def prefetch(req: Prefetch):
    wait_ready()
    texts = [speech.clean(p) for p in req.paragraphs]
    langs = [speech.resolve(text, req.lang, req.hint) for text in texts]
    # Check every requested language before replacing a working reading session.
    selected = {lang: speech.effective(lang, req.voices.get(lang)) for lang in set(langs)}
    with lock:
        begin_session(req.session)
        jobs_ = []
        for text, lang in zip(texts, langs):
            lang, voice = selected[lang]
            jobs_.append(register(job_id(text, lang, voice), text, lang, voice))
        set_order(jobs_)
    return {"ids": [j.id for j in jobs_], "langs": [j.lang for j in jobs_], "voices": [j.voice for j in jobs_],
            "session": req.session}


def audio(jid: str, wait: float = 120):
    global playhead
    wait_ready()
    with lock:
        job = jobs.get(jid)
        if job is None:
            raise HTTPException(404, "unknown id; call /prefetch first")
        touch(job)
        if jid in session_index:
            playhead = session_index[jid]
    deadline = time.time() + wait
    while job.text is None and time.time() < deadline:     # a phrase still being translated
        time.sleep(0.1)
    if job.text is None:
        raise HTTPException(504, "translation not ready")
    if job.state == "error":
        job = register(jid, job.text, job.lang, job.voice)
    push(job, front=True)
    with lock:
        if jid in session_index:                 # the player moved on: keep the next AHEAD paragraphs coming
            want(session_index[jid])
    if not job.done.wait(timeout=max(1, deadline - time.time())):
        raise HTTPException(504, "synthesis timed out")
    if job.state == "error":
        raise HTTPException(500, job.error)
    return Response(job.wav, media_type="audio/wav",
                    headers={"Cache-Control": "no-store", "X-Audio-Seconds": f"{job.seconds:.2f}", "X-Lang": job.lang, "X-Voice": job.voice})


def synth(req: Synth):
    wait_ready()
    text = speech.clean(req.text)
    job = enqueue(text, speech.resolve(text, req.lang, req.hint), req.voice or None, front=True)
    job.done.wait(timeout=120)
    if job.state == "error":
        raise HTTPException(500, job.error)
    if job.state != "done":
        raise HTTPException(504, "synthesis timed out")
    return Response(job.wav, media_type="audio/wav", headers={"X-Audio-Seconds": f"{job.seconds:.2f}", "X-Lang": job.lang, "X-Voice": job.voice})
