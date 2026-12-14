"""Where a dub's text comes from (docs/spec/video-dub.md, «Маршруты», 0.21).

A dub needs the text in the language to hear and the time of every sentence. What is nearest to ready is taken;
each step down adds our own mistakes and waiting:
  captions    the video has captions in the language to hear: their text and times as they are
  youtube     it has none, but YouTube translates its captions itself: that translation and its times
  translator  only the original captions (or recognised speech): our translator, then the original's times
YouTube's translation that would not fit the time of the speech (falls_behind) also goes to our translator (0.22.1).
One that fits is corrected by our translator against the original, by whole sentences (drafts, 0.24).
"""
import caption_language, layout, phrases, translate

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
    if caption_language.mismatch([t for _, t in lines], target):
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
