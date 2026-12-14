import numpy as np
import pytest
import layout, server, translate
from voiceon import duration, phrases_audio, render, speech

VOICE = "omnivoice:male, elderly"


def test_model_and_fallback(monkeypatch):
    assert set(duration.model()["languages"]) == {"en", "ru"}
    line = "Today we are travelling by train."
    assert 0 < duration.estimate(line, "en", VOICE) != layout.estimate(line, "en")
    assert duration.estimate(line, "uk", VOICE) == layout.estimate(line,"uk")
    assert duration.estimate(line, "en", "en_0") == layout.estimate(line,"en")
    monkeypatch.setattr(duration, "model", lambda: {})
    assert duration.estimate(line, "en", VOICE) == layout.estimate(line,"en")


def test_auto_mixes_levels_preserves_indices_and_retries_only_missing(monkeypatch):
    lines = ["Please wait by the station.", "Seven.", "Train 12345."]
    calls = []
    def synth(items, *, steps=32):
        calls.append((steps, items))
        return [(np.zeros(24000) if steps == 16 else np.ones(96000)*steps/100, 24000) for i in items]
    monkeypatch.setattr(speech,"worker_synth_batch",synth)
    accepted = []
    clips = phrases_audio.synthesize(lines,"en",VOICE,lambda:None,lambda i,c:accepted.append(i),steps="auto")
    assert [s for s,_ in calls] == [8,16,32,32]
    assert calls[1][1][0]["duration"] >= 1.1
    assert calls[-1][1][0]["text"] == "Seven."
    assert sorted(accepted) == [0,1,2]
    assert [max(c) for c in clips] == pytest.approx([.08,.32,.32])


def test_adaptive_cache_and_config(tmp_path, monkeypatch):
    monkeypatch.setattr(translate,"CONFIG",tmp_path/"settings.json")
    monkeypatch.setattr(render,"DUBS",tmp_path/"dubs")
    def job(lang):
        return render.DubJob("example123",lang,"",VOICE)
    uk, en = job("uk"), job("en")
    assert en.dub_steps == 32
    result = server.set_config(server.Config({"dub_steps":"auto"}))
    assert result["adaptive_supported"] and result["dub_steps"] == "auto"
    auto = job("en")
    assert auto.key != en.key and auto.dub_steps == "auto"
    assert job("uk").key == uk.key and job("uk").dub_steps == 32
    for fixed in (8,16,32):
        server.set_config(server.Config({"dub_steps":fixed}))
        assert job("en").key != auto.key and auto.dub_steps == "auto"
    assert job("en").key == en.key
