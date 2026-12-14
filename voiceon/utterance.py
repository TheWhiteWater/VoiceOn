"""Language-independent short-line timing, shared by planning and audio validation."""

import re
import unicodedata
from dataclasses import dataclass

import layout


# Lighter than a phonemizer. Keep uncalibrated languages at natural speed on
# their first pass. A failed short clip gets a second, explicitly timed pass.
@dataclass(frozen=True)
class Plan:
    text: str
    language: str
    units: int
    estimate: float
    short: bool
    minimum: float

    @property
    def extra_attempts(self):
        return self.short and self.language == "zh"

    def duration(self, attempt):
        if not self.short:
            return None
        if self.language == "zh" and attempt:
            if attempt == 4:
                return None
            return max(
                {1: 1.0, 2: 0.9, 3: 1.2, 5: 1.1}[attempt],
                0.32 + self.units / layout.RATE["zh"],
            )
        reserve = round(max(1.1, self.estimate + 0.4), 2)
        if attempt == 0:
            return None
        if attempt == 1:
            return reserve
        if attempt == 2:
            return round(reserve + 0.24, 2)
        return None

    def prompt(self, attempt):
        if not self.short or self.language != "zh" or not attempt:
            return self.text
        # A different boundary for a failed one-syllable Mandarin response.
        inner = self.text.strip().rstrip("。.")
        if attempt == 1:
            return f"「{inner}」"
        if attempt == 2:
            return f"“{inner}”"
        if attempt == 3:
            return (
                f"「{inner}。」"
                if not inner.endswith(("！", "？", "!", "?"))
                else f"「{inner}」"
            )
        return f"「{self.text.strip()}」" if attempt == 4 else self.text


def plan(text, lang):
    base = lang.lower().replace("_", "-").split("-")[0]
    normalized = unicodedata.normalize("NFC", text).strip()
    letters = [c for c in normalized if c.isalnum()]
    n = len(letters)
    # Code points with a syllable or word each need more room than letters.
    # Combining marks stay with the base letter. No change to the spoken text.
    wide = sum(unicodedata.east_asian_width(c) in ("W", "F") for c in letters)
    rate = layout.RATE.get(base, 14.0)
    spoken = n / rate
    if base != "zh" and wide:
        spoken = (n - wide) / rate + wide / layout.RATE["zh"]
    estimate = max(spoken, layout.estimate(normalized, base))
    minimum = max(0.15, spoken / layout.FASTEST) if n else 0.0
    short = 0 < n <= 14 and estimate <= 1.25 and not any(c.isnumeric() for c in letters)
    if base == "zh":
        short = short and n <= 4 and len(normalized) <= 9
    if short and re.search(r"[^\W_][，,؟?!！。？.]+\s*[^\W_]", normalized):
        minimum = max(minimum, spoken / 1.4 + 0.08)
    return Plan(text, base, n, estimate, short, minimum)
