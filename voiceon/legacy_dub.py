"""Timed caption paragraphs for the original POST /dub interface; audio comes from the reader queue."""
import hashlib
import json
import logging
import re

import caption_language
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


def cached_translation(video, captions_lang, target, src):
    path = captions.TRANSLATIONS / f"{video}.{captions_lang}.{target}.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("source") == src and len(data.get("lines") or []) == len(src) and all(data["lines"]) and not caption_language.mismatch(data["lines"], target):
            return data["lines"]
    return None


def dub(req: Dub):
    """Captions of a video as timed phrases, queued for synthesis like a page: [{start, end, text, id, lang}]."""
    reading.wait_ready()
    if not re.fullmatch(r"[\w-]{6,20}", req.video):
        raise HTTPException(400, "bad video id")
    original_session = reading.current_session
    target = req.lang if req.lang in ("ru", "en") else "ru"
    try:
        try:
            tb = captions.tubebridge(req.video, req.source or target)
        except RuntimeError:
            tb = captions.tubebridge(req.video, None)          # no captions in that language: the original ones
    except Exception as e:
        raise HTTPException(502, f"TubeBridge: {e}")
    tb = {**tb, "language": caption_language.identify(tb)[0]}
    items = phrases.group(tb["segments"])
    src = [p["text"] for p in items]
    lang, translation, lines = tb["language"].split("-")[0], None, None
    if lang != target:                                # translate the phrases into the language to hear
        lines = cached_translation(req.video, tb["language"], target, src)
        translation = {"from": tb["language"], "model": translate.MODEL, "cached": lines is not None}
        if lines is None:
            try:
                lines = translate.whole_batch(translate.chat, src, target, tries=1)
                if caption_language.mismatch(lines, target):
                    raise translate.Untranslated("wrong_language")
                captions.TRANSLATIONS.mkdir(parents=True, exist_ok=True)
                path = captions.TRANSLATIONS / f"{req.video}.{tb['language']}.{target}.json"
                path.write_text(json.dumps({"source":src, "lines":lines}, ensure_ascii=False), encoding="utf-8")
            except Exception as e:
                raise HTTPException(502, f"translation: {type(e).__name__}: {e}")
        lang = target
    if original_session != reading.current_session:
        raise HTTPException(409, "Reading session changed during translation")
    reading.begin_session(req.session)
    if lines is None:
        jobs_ = [reading.enqueue(speech.clean(t), lang, req.voices.get(lang), queue=False) for t in src]
    else:
        v_lang, voice = speech.effective(lang, req.voices.get(lang))
        jobs_ = [reading.register(hashlib.sha1(f"dub\0{req.video}\0{tb['language']}\0{v_lang}\0{voice}\0{i}\0{t}".encode()).hexdigest()[:20],
                          speech.clean(lines[i]), v_lang, voice) for i, t in enumerate(src)]
    reading.set_order(jobs_)
    log.info("dub %s: %d segments -> %d phrases, %s%s", req.video, len(tb["segments"]), len(items),
             tb["language"], " (auto)" if tb["is_generated"] else "")
    return {"video": req.video, "language": tb["language"], "is_generated": tb["is_generated"], "translation": translation,
            "phrases": [{"start": round(p["start"], 3), "end": round(p["end"], 3), "text": j.text or p["text"], "id": j.id,
                         "lang": j.lang} for p, j in zip(items, jobs_)]}
