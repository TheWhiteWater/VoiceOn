"""Offline CatBoost regression for OmniVoice. The runtime needs only numeric splits."""
from functools import lru_cache
import json
import math
import struct
from pathlib import Path
import re

import layout

MODEL = Path(__file__).with_name("duration_v1.json")


def features(text, lang, voice):
    letters = [c for c in text if c.isalpha()]
    return [layout.estimate(text, lang), len(text), len(letters),
            sum(c.lower() in "aeiouyаеёиоуыэюя" for c in letters),
            len(text.split()), sum(c.isdigit() for c in text),
            len(re.findall("[,;:—.!?]", text)), len(re.findall(r"\b[A-ZА-ЯЁ]{2,}\b", text)),
            int(lang == "en"), int("female" in voice), int("elderly" in voice),
            int("young" in voice), max(map(len, text.split()), default=0)]


@lru_cache(maxsize=1)
def model():
    return json.loads(MODEL.read_text())


def infer(row, trees):
    # CatBoost compares float32 inputs with its stored thresholds.
    row = struct.unpack("13f", struct.pack("13f", *row))
    return sum(leaves[sum((row[i] > threshold) << bit for bit, (i, threshold) in enumerate(splits))]
               for splits, leaves in trees)


def estimate(text, lang, voice):
    base = layout.estimate(text, lang)
    if lang not in ("en", "ru") or not voice.startswith("omnivoice:") or not text.strip():
        return base
    try:
        data = model()
        if lang not in data["languages"] or base > data["limit"]:
            return base
        value = infer(features(text, lang, voice), data["trees"]) + data["bias"]
        if math.isfinite(value):
            return max(.25, base * .5, min(value, max(1.3, base * 1.8)))
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    return base
