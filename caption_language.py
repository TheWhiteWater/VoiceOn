"""On-device language checks. No provider, network, credentials or target-language hints."""
from functools import lru_cache
import re
import unicodedata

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



def script(texts):
    """The script most of the letters of `texts` are in (a key of SCRIPTS), or None if none has SHARE of them."""
    s = "".join(texts)
    counts = {name: len(re.findall(f"[{chars}]", s)) for name, chars in RANGES}
    if counts["kana"]:                       # Japanese writes with kana and han together
        counts["kana"], counts["han"] = counts["kana"] + counts["han"], 0
    total = sum(counts.values())
    name = max(counts, key=counts.get) if total else None
    return name if name and counts[name] >= SHARE * total else None



@lru_cache(maxsize=1)
def _model():
    from py3langid.langid import LanguageIdentifier, MODEL_FILE
    return LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)


@lru_cache(maxsize=16)
def _rank(sample):
    return _model().rank(sample)


def detect(texts, declared=None):
    # Spread the sample over the track, even when the opening is in another language.
    text = unicodedata.normalize("NFC", " ".join(" ".join(texts).split()))
    if len(text) > 4500:
        mid = len(text) // 2
        text = " ".join((text[:1500], text[mid-750:mid+750], text[-1500:]))
    if sum(c.isalpha() for c in text) < 8:
        return None
    ranked = _rank(text)
    code, score = ranked[0]
    if code in {"und", "zxx"}:
        return None
    # Compare evidence for the claimed language with the best match.
    # A close call on a short name is insufficient to overrule the label.
    if declared and declared != code:
        claimed = dict(ranked).get(declared)
        if claimed is not None and score < 10 * claimed:
            return None
        if claimed is None and score < .90:
            return None
    return code


def mismatch(texts, target):
    actual = detect(texts, target)
    if actual and actual != target:
        return actual
    return None


def identify(track):
    label = track["language"].split("-")[0].lower()
    texts = [s.get("text", "") for s in track.get("segments", [])]
    actual = detect(texts, label)
    if actual:
        return (actual, "local") if actual != label else (label, None)
    found = script(texts)
    if found and label in LABELS and found not in LABELS[label]:
        return SCRIPTS[found], "script"
    return label, None
