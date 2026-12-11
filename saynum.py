"""Numbers the voice cannot read, written in words before voicing (docs/spec/video-dub.md, 0.23).

OmniVoice reads numbers of up to three digits, years and fractions right and puts them in the right case itself. A
longer number it reads wrong even at its own pace: 18650 came out as "8650" and "87650", 21700 as "2700" and "20700"
(0 of 5 right, read back by Whisper, 2026-12-09; in words, 4 of 5), 8192 as "80 192", "1 400" as "200-400". So a
number of four digits or more, "45 000" too, is written in words; a year (1900-2099) stays, the voice reads years
right and in the right case. The text shown and kept in the manifest stays in digits.
"""
import re

try:
    from num2words import num2words
except ImportError:                                # no words for numbers here: the text goes as it is
    num2words = None

LANGS = ("ru", "en")                               # num2words has no Chinese
# four digits or more, in a row or in groups of three ("45 000"), not part of a word (GB3000) or of a fraction (3.1415)
LONG = re.compile(r"(?<![\w.,$])(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d{4,9})(?![\w]|[.,]\d)")
YEAR = re.compile(r"(?:19|20)\d\d")


def spell(text, lang):
    if num2words is None or lang not in LANGS:
        return text
    def words(m):
        return m.group() if YEAR.fullmatch(m.group()) else num2words(int(re.sub(r"\D", "", m.group())), lang=lang)
    return LONG.sub(words, text)
