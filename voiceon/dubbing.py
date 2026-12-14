"""The video job queue, cache retention and the /dub/* endpoints."""
import collections
import json
import logging
import re
import threading
import time

import configfile
import dubcache
import phrases
import translate
from . import chatgpt, render, speech
from .http import BaseModel, HTTPException, Response

log = logging.getLogger("voiceon")


dub_jobs = {}                      # key -> DubJob (also the finished ones, until the server restarts)
dub_queue = collections.deque()
dub_wake = threading.Condition()


class PrepareDub(BaseModel):
    retry: bool = False              # explicitly repair a playable, partly voiced dub
    video: str
    lang: str = "ru"               # language to hear
    source: str = ""               # caption track to take (default: `lang` if the video has it, else the original)
    voice: str = ""                # "" = the person chose none: a dub made before in any voice, else the first preset
    translator: str = ""           # "" = the setting; api (translate.py) | chrome (browser) | agent (an MCP client, /dub/lines + /dub/translate)
    captions: dict = {}            # taken in the YouTube page by the extension: {language, auto, segments, draft?}
    check: bool = False            # only say whether this dub is made or being made ("new": the captions are wanted)
    pos: float = 0.0               # where the viewer is (seconds): voiced from there first (version 6)


class DubPosition(BaseModel):
    job: str
    t: float = 0.0


class AgentTranslation(BaseModel):
    job: str
    lines: list = []               # [{"i": 0, "t": "..."}], i as given by /dub/lines


class DubCancel(BaseModel):
    job: str


def dub_runner():
    while True:
        with dub_wake:
            while not dub_queue:
                dub_wake.wait()
            job = dub_queue.popleft()
        job.run()


def dub_prepare(req: PrepareDub):
    if not re.fullmatch(r"[\w-]{6,20}", req.video):
        raise HTTPException(400, "bad video id")
    kind = req.translator or translate.settings()["kind"]
    mode = kind if kind in ("agent", "chrome") else "api"
    lang = req.lang if req.lang in speech.OMNI_LANGS else "ru"
    # 0.19.2: an extension put in again forgot the person's voice; the dub made before is taken, not made again
    previous = dubcache.made_voice(render.DUBS, req.video, lang) if not req.voice and lang != "uk" else None
    voice = speech.dub_voice(lang, req.voice, previous)
    flags = configfile.youtube(translate.CONFIG)
    store = chatgpt.store_origin(getattr(req, "_origin", ""))
    source = req.source if store or flags["youtube_captions"] else "whisper"
    if store and source == "whisper":
        raise HTTPException(422, "YouTube captions required")
    draft = flags["youtube_translate"] and source != "whisper" and mode != "chrome"
    page = phrases.from_page(req.captions) if source != "whisper" and req.captions else None
    if store and not req.check and not page:
        raise HTTPException(422, "YouTube captions required")
    if page and not draft:
        page.pop("draft", None)
    job = render.DubJob(req.video, lang, source, voice, mode, page, retry=req.retry, youtube_translate=draft)
    job.personal = chatgpt.trusted(getattr(req, "_origin", ""))
    if not job.personal and mode == "api" and translate.settings()["kind"] == "chatgpt":
        raise HTTPException(403, "Open the registered VoiceOn extension to use ChatGPT")
    job.pos = max(0.0, req.pos)
    with dub_wake:
        known = dub_jobs.get(job.key)
        if known and known.state != "error" and not (known.state == "partial" and req.retry):
            known.seen, known.cancelled = time.time(), False      # 0.28: wanted again
            dubcache.touch(known.dir)
            if known.state == "stopped":
                speech.require_dub_voice(voice)
                known.personal = job.personal
                prepare_again(known)
            return known.status()
        if job.state not in ("ready", "partial"):
            speech.require_dub_voice(voice)
            if req.check:                         # not made yet: the extension takes the captions first
                return {"job": job.key, "state": "new",
                        **({"youtube_captions": False} if source == "whisper" else {}),
                        **({"youtube_translate": False} if not draft else {}),
                        **({"translator": mode} if mode == "chrome" else {})}
        dub_jobs[job.key] = job
        if job.state not in ("ready", "partial"):
            dub_queue.append(job); dub_wake.notify()
        keep_cache(job.key)
    return job.status()


def keep_cache(key=None):
    """Mark the dub `key` as just used and erase the dubs used longest ago while the cache is over the person's
    limit (version 7, point 9). Dubs being made are never erased; erased ones are forgotten here too."""
    with dub_wake:
        if key:
            dubcache.touch(render.DUBS / key)
        recent = time.time() - render.IDLE
        busy = {k for k, j in dub_jobs.items() if j.state not in ("ready", "error", "partial", "stopped")
                or (j.state in ("ready", "partial") and not j.cancelled and j.seen >= recent)}
        if key:
            busy.add(key)
        for k in dubcache.trim(render.DUBS, dubcache.limit_gb(translate.CONFIG) * dubcache.GB, keep=busy):
            dub_jobs.pop(k, None)
            log.info("dub cache: erased %s", k)


def prepare_again(j):
    """0.28: a stopped dub is queued again; it goes on from where it stopped."""
    with dub_wake:
        j.seen, j.cancelled, j.state = time.time(), False, "queued"
        if j not in dub_queue:
            dub_queue.append(j)
        dub_wake.notify()


def asked(j):
    """0.28: someone still watches this dub. One stopped because nobody asked goes on; one the extension cancelled
    is started again only by /dub/prepare."""
    j.seen = time.time()
    if j.state == "stopped" and not j.cancelled:
        prepare_again(j)


def cancel(key):
    """0.28: the extension does not want this dub any more. Taken out of the queue, or stopped between pieces."""
    with dub_wake:
        j = dub_jobs.get(key)
        if not j:
            return False
        j.cancelled = True
        if j.state in ("ready", "partial", "error"):
            return False  # nothing to stop rendering, but the viewer has released the cached audio
        if j in dub_queue:
            dub_queue.remove(j)
            j.state = "stopped"
    return True


def dub_cancel(req: DubCancel):
    """0.28: the dub was switched off, its tab closed, another tab took it: its work stops (spec «Работа
    останавливается»)."""
    return {"ok": True, "stopped": cancel(req.job)}


def dub_position(req: DubPosition):
    """Where the viewer is: the segment there is voiced next (version 6)."""
    j = dub_jobs.get(req.job)
    if not j:
        raise HTTPException(404, "unknown job")
    asked(j)
    j.pos = max(0.0, req.t)
    return {"ok": True}


def dub_track(job: str = ""):
    """The whole dub track (0.19), once the whole video is voiced; a dub made before is put together from its pieces.
    A restarted server has forgotten its jobs, not their folders."""
    j = dub_jobs.get(job)
    if not re.fullmatch(r"[0-9a-f]{16}", job) or (j and j.state not in ("ready", "partial")):
        raise HTTPException(404, "not ready")
    folder = render.DUBS / job
    if not j:
        manifest = dubcache.read_manifest(folder)
        if not manifest or dubcache.broken(manifest):
            raise HTTPException(404, "not ready")
    if not (folder / render.TRACK).exists():
        if not (folder / "manifest.json").exists():
            raise HTTPException(404, "not ready")
        render.track_from_pieces(folder)
    return Response((folder / render.TRACK).read_bytes(), "audio/webm", {"Cache-Control": "no-store"})


def dub_status(job: str = ""):
    j = dub_jobs.get(job)
    if not j:
        raise HTTPException(404, "unknown job")
    asked(j)
    return j.status()


def dub_file(job, name, ctype):
    j = dub_jobs.get(job)
    if not j or j.state not in ("ready", "partial"):
        raise HTTPException(404, "not ready")
    return Response((j.dir / name).read_bytes(), ctype, {"Cache-Control": "no-store"})


def dub_lines(job: str = "", start: str = "0", count: str = "all"):
    """Lines waiting for the agent's translation: [{i, start, text, max}] (max: characters that fit on screen)."""
    j = dub_jobs.get(job)
    if not j:
        raise HTTPException(404, "unknown job")
    if j.state != "awaiting_translation":
        return {"job": job, "state": j.state, "lines": [], "total": len(j.lines)}
    a, n = max(0, int(start)), len(j.lines) if count == "all" else max(1, min(100, int(count)))
    return {"job": job, "state": j.state, "total": len(j.lines), "lines": j.lines[a:a + n],
            "received": sum(t is not None for t in j.agent)}


def dub_translate(req: AgentTranslation):
    j = dub_jobs.get(req.job)
    if not j or j.state != "awaiting_translation":
        raise HTTPException(409, "this job is not waiting for a translation")
    j.seen = time.time()                       # 0.28: the agent working on it is someone asking
    if j.translator == "chrome":
        # Chrome consumes contiguous batches. Reject an incomplete/misordered reply atomically.
        first = next((i for i, t in enumerate(j.agent) if t is None), len(j.agent))
        if (j.cancelled or not isinstance(req.lines, list) or not req.lines or first + len(req.lines) > len(j.agent)
                or any(not isinstance(x, dict) or x.get("i") != i or not isinstance(x.get("t"), str)
                       or not x["t"].strip() for i, x in enumerate(req.lines, first))):
            raise HTTPException(409, "invalid or stale Chrome translation batch")
    bad, over = [], []
    for x in req.lines:
        try:
            i, t = int(x["i"]), str(x["t"]).strip()
        except (KeyError, TypeError, ValueError):
            bad.append(x); continue
        if not 0 <= i < len(j.agent) or not t:
            bad.append(x); continue
        j.agent[i] = t
        if len(t) > j.lines[i]["max"] * 1.15:
            over.append({"i": i, "chars": len(t), "max": j.lines[i]["max"]})
    missing = [i for i, t in enumerate(j.agent) if t is None]
    if not missing:
        j.agent_done.set()
    return {"accepted": len(req.lines) - len(bad), "rejected": bad[:5], "over_budget": over,
            "remaining": len(missing), "next": missing[:1]}


def dub_transcript(job: str = "", video: str = ""):
    """Original and spoken text of a ready dub with phrase times, for discussing the video afterwards."""
    j = dub_jobs.get(job) or next((x for x in dub_jobs.values() if x.video == video and x.state in ("ready", "partial")), None)
    if not j and video:
        for d in render.DUBS.glob("*/manifest.json"):
            m = dubcache.read_manifest(d.parent)
            if m and m.get("video") == video and not dubcache.broken(m):
                return m
    if not j or j.state not in ("ready", "partial"):
        raise HTTPException(404, "no ready dub for this video")
    return json.loads((j.dir / "manifest.json").read_text(encoding="utf-8"))


def dub_piece(job: str = "", i: str = "0", hold: str = ""):
    """Piece i of the dub track (FLAC in fragmented MP4), as soon as it is final. A restarted server has forgotten its
    jobs, but not their pieces: a dub being watched goes on (the job id is the name of its folder)."""
    j = dub_jobs.get(job)
    k = int(i) if i.isdigit() else -1
    if hold and k >= 0 and re.fullmatch(r"[0-9a-f]{16}", job):      # 0.17: the voice the video waits for at its end
        tail = render.DUBS / job / "pieces" / f"{k}.hold.wav"
        if tail.exists() and (not j or k in j.ready):
            return Response(tail.read_bytes(), "audio/wav", {"Cache-Control": "no-store"})
        raise HTTPException(404, "no hold")
    if j and k in j.ready and (k not in j.skipped or j.state == "partial"):
        piece = j.dir / "pieces" / f"{k}.mp4"
        if piece.is_file():
            return Response(piece.read_bytes(), "audio/mp4", {"Cache-Control": "no-store"})
    if not j and re.fullmatch(r"[0-9a-f]{16}", job) and k >= 0:
        piece = render.DUBS / job / "pieces" / f"{k}.mp4"       # written whole (renamed into place) and final once there
        if (render.DUBS / job / "manifest.json").exists():
            manifest = dubcache.read_manifest(render.DUBS / job)
            if not manifest or dubcache.broken(manifest) or k >= len(manifest.get("edges", [])) - 1:
                raise HTTPException(404, "invalid cached piece")
        if piece.exists():
            return Response(piece.read_bytes(), "audio/mp4", {"Cache-Control": "no-store"})
    raise HTTPException(404, "not ready")


def dub_manifest(job: str = ""):
    """The dub's phrases: all of them when it is ready, else those placed so far."""
    j = dub_jobs.get(job)
    if j and j.state not in ("ready", "partial") and j.builder:
        return {**j.manifest(), "edges": j.edges, "partial": True}
    return dub_file(job, "manifest.json", "application/json")
