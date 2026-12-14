"""Isolate per-phrase voice failures and retry only the unresolved audio."""
import logging
import re
from dataclasses import replace

import numpy as np

import layout
import saynum
import segments
from . import duration, speech, utterance

log = logging.getLogger("voiceon")
ATTEMPTS = 4


def usable(clip):
    return (clip is not None and clip.ndim == 1 and len(clip) > 0
            and np.isfinite(clip).all() and np.max(np.abs(clip)) >= 1e-5)


def request(profile, lang, voice, attempt):
    return {"text": profile.prompt(attempt), "lang": lang, "voice": voice[len(speech.OMNI):],
            "duration": profile.duration(attempt),
            # Retry failed clips with different sampling. Page reading uses a separate endpoint.
            "position_temperature": 0.0 if not attempt else 2.5 if attempt == 1 else 5.0}


def checked_audio(audio, rate, text, lang, expected_rate=24000, *, profile=None):
    if rate != expected_rate:
        return None
    audio = np.asarray(audio, dtype=np.float32)
    if not usable(audio):
        return None
    clip = segments.trim(audio, rate)
    seconds = len(clip) / rate
    profile = profile or utterance.plan(text, lang)
    if seconds < profile.minimum:
        return None
    # A short spike with silence on both sides must not count as speech.
    width = rate // 100
    frames = len(clip) // width
    if not frames:
        return None
    env = np.max(np.abs(clip[:frames * width].reshape(frames, width)), axis=1)
    required = max(5, min(20, round(profile.minimum * 50))) if profile.short else 5
    if np.count_nonzero(env > env.max() * .02) < required:
        return None
    return clip


def effort(text, profile):
    """Reserve the full pass for dense numeric material and failed clips."""
    if sum(c.isdigit() for c in text) >= 5:
        return 32
    if (profile.short or profile.units < 17 or profile.estimate >= 5 or
            re.search(r"\d|\b[A-ZА-ЯЁ]{2,}\b|\w\s+[A-ZА-ЯЁ]", text)):
        return 16
    return 8


def synthesize(texts, lang, voice, check_stop, accept=None, *, steps=32, first_pass_only=False):
    """A result per input, in order. None denotes one unrecoverable phrase."""
    clips = [None] * len(texts)
    omni = voice.startswith(speech.OMNI)
    qwen = voice.startswith(speech.qwen_uk.PREFIX)
    profiles = [utterance.plan(saynum.spell(t, lang) if omni else t, lang) for t in texts]
    auto = omni and steps == "auto" and lang in ("en", "ru")
    if auto:
        profiles = [replace(profile, estimate=duration.estimate(text, lang, voice))
                    for profile, text in zip(profiles, texts)]
        levels = [effort(t, p) for t, p in zip(texts, profiles)]
    retry_short = set()

    def keep(k, clip):
        if clip is not None:
            clips[k] = clip
            if accept is not None:
                accept(k, clip)

    def generate(group, attempt):
        check_stop()
        if not omni and not qwen:
            k = group[0]
            try:
                clip, rate = speech.synthesize(texts[k], lang, voice)
                keep(k, checked_audio(clip, rate, texts[k], lang, speech.SR, profile=profiles[k]))
            except Exception as exc:
                log.warning("CPU voice failed for phrase %d: %s", k, type(exc).__name__)
            return
        try:
            if qwen:
                reply = speech.qwen_batch([texts[k] for k in group], voice, max(profiles[k].estimate for k in group))
            else:
                batch = [request(profiles[k], lang, voice, attempt) for k in group]
                level = levels[group[0]] if auto else steps
                if auto and attempt == 0:
                    # OmniVoice takes one temperature per batch. At zero, very short
                    # answers can consistently decode to silence, even with extra time.
                    micro = any(profiles[k].short and profiles[k].units <= 5 for k in group)
                    for k, item in zip(group, batch):
                        if micro:
                            item["position_temperature"] = 5.0
                        if profiles[k].short:
                            item["duration"] = round(max(1.1, profiles[k].estimate + .4), 2)
                if level in (8, 16) and attempt == 0 and lang in ("en", "ru"):
                    reply = speech.worker_synth_batch(batch, steps=level)
                else:
                    reply = speech.worker_synth_batch(batch)
            if len(reply) != len(group):
                # With no IDs a short reply cannot be safely zipped to its inputs.
                raise ValueError("voice batch length mismatch")
        except Exception as exc:
            log.warning("Voice batch of %d failed: %s", len(group), type(exc).__name__)
            data_failure = not isinstance(exc, OSError) or getattr(exc, "code", None) in (400, 422, 500)
            if len(group) > 1 and data_failure and not first_pass_only:
                # One malformed input may reject the whole request.
                mid = len(group) // 2
                generate(group[:mid], attempt)
                generate(group[mid:], attempt)
            return
        for k, item in zip(group, reply):
            try:
                audio, rate = item
                clip = checked_audio(audio, rate, texts[k], lang, profile=profiles[k])
            except (TypeError, ValueError, IndexError, OverflowError):
                continue
            if clip is None and profiles[k].extra_attempts:
                retry_short.add(k)
            keep(k, clip)

    # Extra attempts only for short Mandarin with an actual audio response.
    # A worker outage or a malformed response cannot trigger this budget.
    attempts = ATTEMPTS + 2 if omni else 3
    for attempt in range(1 if first_pass_only else attempts):
        pending = [k for k, clip in enumerate(clips)
                   if clip is None and (attempt < ATTEMPTS or k in retry_short)]
        retry_short.clear()
        if not pending:
            break
        buckets = {}
        for k in pending:
            level = levels[k] if auto and attempt == 0 else 32
            buckets.setdefault(level, []).append(k)
        for ids in buckets.values():
            lengths = [profiles[k].estimate for k in ids]
            for group in layout.batches(lengths, speech.BATCH_PHRASES if omni or qwen else 1,
                                        split=omni and not first_pass_only):
                generate([ids[i] for i in group], attempt)
    return clips
