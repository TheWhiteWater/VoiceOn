"""Where a dub's text comes from (docs/spec/video-dub.md, «Маршруты», 0.21).

A dub needs the text in the language to hear and the time of every sentence. What is nearest to ready is taken;
each step down adds our own mistakes and waiting:
  captions    the video has captions in the language to hear: their text and times as they are
  youtube     it has none, but YouTube translates its captions itself: that translation and its times
  translator  only the original captions (or recognised speech): our translator, then the original's times
YouTube's translation that would not fit the time of the speech (falls_behind) also goes to our translator (0.22.1).
One that fits is corrected by our translator against the original, by whole sentences (drafts, 0.24).
"""
import layout, phrases, translate

COVERS = 0.8         # YouTube's translation must reach this share of the original's length, or it is not taken


def usable(draft, target, segments):
    """YouTube's translation is taken only if it is there, is in the language to hear, is not the original again
    and reaches the end of the video; anything else would be voiced as a translation that it is not."""
    lines = [(s["start"], phrases.clean(s["text"])) for s in draft or [] if phrases.clean(s.get("text", ""))]
    orig = [(s["start"], phrases.clean(s["text"])) for s in segments or [] if phrases.clean(s.get("text", ""))]
    if not lines or not orig:
        return False
    script = translate.SCRIPT.get(target)
    if script and sum(bool(script.search(t)) for _, t in lines) < 0.8 * len(lines):
        return False
    said = {t for _, t in orig}
    if sum(t in said for _, t in lines) * 2 >= len(lines):
        return False
    return max(t for t, _ in lines) >= COVERS * max(t for t, _ in orig)


def falls_behind(plan):
    """YouTube's translation does not fit the time of the speech: more than layout.BEHIND of its phrases would be
    late even sped up. Then the original goes to our translator, which is told the time of every line."""
    return plan["route"] == "youtube" and plan.get("behind", 0) > layout.BEHIND


def translator(mode, kind):
    """Who translates a job: an MCP agent (the job's mode "agent") or the configured translator (its kind)."""
    return "agent" if mode == "agent" else kind


def drafts(plan, translator):
    """YouTube's translation as a draft for our translator (0.24): per line of plan["units"], the translation that
    starts on it. None unless the route is YouTube's, its translation fits the time of the speech (one that does
    not is translated from scratch, falls_behind) and the translator is one that corrects (translate.DRAFTS)."""
    if plan["route"] != "youtube" or falls_behind(plan) or translator not in translate.DRAFTS:
        return None
    return phrases.drafted(plan["units"], plan.get("draft"))


def choose(tb, target):
    """A transcript ({segments, language, draft?}) -> {route, items: [{text, start, end}], texts, originals}.
    texts is None on the translator's route: they are still to be made (from `units`, by whole sentences)."""
    if tb["language"].split("-")[0] == target:
        items = phrases.group(tb["segments"])
        texts = [p["text"] for p in items]
        return {"route": "captions", "items": items, "texts": texts, "originals": list(texts)}
    if usable(tb.get("draft"), target, tb["segments"]):
        items = phrases.group(tb["draft"])
        texts = [p["text"] for p in items]
        # 0.22.1: how much of it would be late (layout.behind), and the original's lines for our translator if it
        # does not fit (falls_behind)
        return {"route": "youtube", "items": items, "texts": texts, "originals": phrases.spoken(tb["segments"], items),
                "behind": layout.behind(items, [layout.estimate(t, target) for t in texts]),
                "units": phrases.units(tb["segments"]), "draft": tb["draft"]}
    # 0.22: the translator joins `units` (the caption lines) into whole sentences; `items` are the pieces of speech
    # an MCP agent still translates one by one
    items = phrases.group(tb["segments"])
    return {"route": "translator", "items": items, "texts": None, "originals": [p["text"] for p in items],
            "units": phrases.units(tb["segments"])}


# 0.27 (spec «Язык субтитров проверяется по тексту»): YouTube's label of a caption track can be wrong (VoY1fI2IowY:
# Chinese labelled "en"); with the label equal to the language to hear the original was voiced as the translation.
SCRIPTS = {   # a script -> the language it stands for when the label's script is another
    "han": "zh", "kana": "ja", "hangul": "ko", "cyrillic": "ru", "arabic": "ar", "hebrew": "he",
    "devanagari": "hi", "thai": "th", "greek": "el", "latin": "und"}
RANGES = [("kana", "぀-ヿ"), ("han", "㐀-鿿豈-﫿"), ("hangul", "가-힯ᄀ-ᇿ"),
          ("cyrillic", "Ѐ-ӿ"), ("arabic", "؀-ۿݐ-ݿ"), ("hebrew", "֐-׿"),
          ("devanagari", "ऀ-ॿ"), ("thai", "฀-๿"), ("greek", "Ͱ-Ͽ"),
          ("latin", "A-Za-zÀ-ɏ")]
LABELS = {"zh": {"han"}, "ja": {"kana", "han"}, "ko": {"hangul"}, "ar": {"arabic"}, "fa": {"arabic"},
          "ur": {"arabic"}, "he": {"hebrew"}, "yi": {"hebrew"}, "hi": {"devanagari"}, "mr": {"devanagari"},
          "ne": {"devanagari"}, "th": {"thai"}, "el": {"greek"},
          **{c: {"cyrillic"} for c in ("ru", "uk", "be", "bg", "sr", "mk", "kk", "ky", "mn", "tg")},
          **{c: {"latin"} for c in ("en", "es", "fr", "de", "it", "pt", "nl", "pl", "cs", "sk", "sl", "hr", "bs",
                                    "ro", "hu", "fi", "sv", "no", "nb", "da", "is", "et", "lv", "lt", "tr", "az",
                                    "uz", "id", "ms", "vi", "tl", "fil", "sw", "ca", "eu", "gl", "ga", "cy", "sq",
                                    "af", "mt", "eo", "la", "und")}}
SHARE = 0.6          # the script of a text is the one of at least this share of its letters
SAMPLE = 1500        # how much of a track the translator is asked about


def script(texts):
    """The script most of the letters of `texts` are in (a key of SCRIPTS), or None if none has SHARE of them."""
    import re
    s = "".join(texts)
    counts = {name: len(re.findall(f"[{chars}]", s)) for name, chars in RANGES}
    if counts["kana"]:                       # Japanese writes with kana and han together
        counts["kana"], counts["han"] = counts["kana"] + counts["han"], 0
    total = sum(counts.values())
    name = max(counts, key=counts.get) if total else None
    return name if name and counts[name] >= SHARE * total else None


def real_language(tb, target, ask=None):
    """The language of a caption track -> (language, by): by None if YouTube's label stands, "script" if the text is
    written in another script than its label's, "translator" if the chosen translator (`ask(texts)` -> a code or
    None) says it is another language. The translator is asked only when the route depends on it: the language
    (after the script) is the language to hear, or is unknown."""
    label = tb["language"].split("-")[0]
    texts = [s.get("text", "") for s in tb.get("segments") or []]
    lang, by = label, None
    found = script(texts) if label in LABELS else None
    if found and found not in LABELS[label]:
        lang, by = SCRIPTS[found], "script"
    if ask and lang in (target, "und"):
        sample, size = [], 0
        for t in texts:
            if size >= SAMPLE:
                break
            sample.append(t[:SAMPLE - size])
            size += len(sample[-1])
        try:
            said = ask(sample)
        except Exception:                    # noqa: BLE001 — no answer leaves the language as it is
            said = None
        if said and said != lang:
            lang, by = said, "translator"
    return lang, by
