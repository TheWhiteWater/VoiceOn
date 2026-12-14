import numpy as np
import pytest

from voiceon import phrases_audio, speech, utterance


@pytest.mark.parametrize(
    "lang,text",
    [
        ("uk-UA", "З сьомої."),
        ("ru", "С седьмой."),
        ("en_US", "Seventh."),
        ("fr", "Oui."),
        ("ko", "네."),
        ("ar", "نعم"),
        ("hi", "हाँ"),
        ("und", "A."),
    ],
)
def test_only_failed_short_line_gets_time_reserve(monkeypatch, lang, text):
    calls = []

    def voice(items, *, steps=32):
        calls.append((items, steps))
        return [
            (
                np.zeros(24000)
                if i["text"] == text and len(calls) == 1
                else np.ones(24000),
                24000,
            )
            for i in items
        ]

    monkeypatch.setattr(speech, "worker_synth_batch", voice)
    result = phrases_audio.synthesize(
        [text, "OK"], lang, "omnivoice:test", lambda: None, steps=16
    )
    assert all(x is not None for x in result)
    assert len(calls) == 2 and calls[1][1] == 32
    assert all(i["duration"] is None for i in calls[0][0])
    (item,) = calls[1][0]
    assert item["text"] == text and item["duration"] >= 1.1 and item["lang"] == lang


def test_script_and_duration():
    assert utterance.plan("é", "fr").units == utterance.plan("e\u0301", "fr").units
    assert utterance.plan("是。", "zh-Hans").duration(1) == 1
    assert utterance.plan("你好", "und").minimum > utterance.plan("Hi", "und").minimum
    assert not utterance.plan("16:35", "uk").short
    assert (
        utterance.plan("This line is too long for a brief retry.", "en").duration(1)
        is None
    )
    assert phrases_audio.checked_audio(np.ones(4000), 24000, "Так, ні.", "uk") is None
    assert (
        phrases_audio.checked_audio(np.ones(24000) * 0.001, 24000, "Так.", "uk")
        is not None
    )
