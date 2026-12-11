"""Timed caption paragraphs for the original POST /dub interface; audio comes from the reader queue."""
import hashlib
import json
import logging
import re
import threading
import time

import phrases
import translate
from . import captions, reading, speech
from .http import BaseModel, HTTPException

log = logging.getLogger("voiceon")


class Dub(BaseModel):
    video: str                     # YouTube id
    lang: str = "ru"               # the language to hear: its captions if the video has them, else translated
    source: str = ""               # captions to take (default: those in `lang`, else the original ones)
    session: str = ""
    voices: dict[str, str] = {}

FIRST_BATCH = 25                   # phrases translated before the dubbing starts; the rest follow in the background


def cached_translation(video, captions_lang, target, src):
    path = captions.TRANSLATIONS / f"{video}.{captions_lang}.{target}.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("source") == src:
            return data["lines"]
    return None


def translate_rest(video, captions_lang, target, src, lines, jobs_, session):
    """Background: translate phrases FIRST_BATCH.. batch by batch, hand each text to its job as it arrives,
    then cache the whole video. Groq's free tier allows 8000 tokens a minute, so this runs at that pace."""
    t0 = time.time()
    try:
        for i in range(len(lines), len(src), translate.BATCH):
            got = translate.translate_lines(src[i:i + translate.BATCH], target)
            lines += got
            reading.fill_translations(jobs_[i:i + len(got)], got, session)
        captions.TRANSLATIONS.mkdir(parents=True, exist_ok=True)
        (captions.TRANSLATIONS / f"{video}.{captions_lang}.{target}.json").write_text(
            json.dumps({"source": src, "lines": lines, "model": translate.MODEL}, ensure_ascii=False), encoding="utf-8")
        log.info("translated %s %s->%s: %d phrases in %.1fs", video, captions_lang, target, len(src), time.time() - t0)
    except Exception:
        log.exception("translation of %s stopped at phrase %d; the rest is read untranslated", video, len(lines))
        reading.fill_translations(jobs_[len(lines):], src[len(lines):], session, fallback=True)


def dub(req: Dub):
    """Captions of a video as timed phrases, queued for synthesis like a page: [{start, end, text, id, lang}]."""
    reading.wait_ready()
    if not re.fullmatch(r"[\w-]{6,20}", req.video):
        raise HTTPException(400, "bad video id")
    target = req.lang if req.lang in ("ru", "en") else "ru"
    try:
        try:
            tb = captions.tubebridge(req.video, req.source or target)
        except RuntimeError:
            tb = captions.tubebridge(req.video, None)          # no captions in that language: the original ones
    except Exception as e:
        raise HTTPException(502, f"TubeBridge: {e}")
    items = phrases.group(tb["segments"])
    src = [p["text"] for p in items]
    lang, translation, lines = tb["language"].split("-")[0], None, None
    if lang != target:                                # translate the phrases into the language to hear
        lines = cached_translation(req.video, tb["language"], target, src)
        translation = {"from": tb["language"], "model": translate.MODEL, "cached": lines is not None}
        if lines is None:
            try:
                lines = translate.translate_lines(src[:FIRST_BATCH], target)
            except Exception as e:
                raise HTTPException(502, f"translation: {type(e).__name__}: {e}")
        lang = target
    reading.begin_session(req.session)
    if lines is None:
        jobs_ = [reading.enqueue(speech.clean(t), lang, req.voices.get(lang), queue=False) for t in src]
    else:                             # translated phrases: ids by video and position, text may still be coming
        v_lang, voice = speech.effective(lang, req.voices.get(lang))
        jobs_ = [reading.register(hashlib.sha1(f"dub\0{req.video}\0{tb['language']}\0{v_lang}\0{voice}\0{i}\0{t}".encode()).hexdigest()[:20],
                          speech.clean(lines[i]) if i < len(lines) else None, v_lang, voice) for i, t in enumerate(src)]
        if len(lines) < len(src):
            threading.Thread(target=translate_rest, daemon=True, name="translate",
                             args=(req.video, tb["language"], target, src, list(lines), jobs_, req.session)).start()
    reading.set_order(jobs_)
    log.info("dub %s: %d segments -> %d phrases, %s%s", req.video, len(tb["segments"]), len(items),
             tb["language"], " (auto)" if tb["is_generated"] else "")
    return {"video": req.video, "language": tb["language"], "is_generated": tb["is_generated"], "translation": translation,
            "phrases": [{"start": round(p["start"], 3), "end": round(p["end"], 3), "text": j.text or p["text"], "id": j.id,
                         "lang": j.lang} for p, j in zip(items, jobs_)]}
