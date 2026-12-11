"""A new reader's first English paragraph through /prefetch and voice dispatch."""

from collections import OrderedDict, deque
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from voiceon import speech


@pytest.fixture
def reader(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VOICEON_CONFIG", str(tmp_path / "config.json"))
    from voiceon import reading

    ready = Event()
    ready.set()
    monkeypatch.setattr(speech, "ready", ready)
    monkeypatch.setattr(speech, "model", SimpleNamespace(speakers=["xenia"]))
    monkeypatch.setattr(speech, "WORKER_PY", tmp_path / ".venv-tts/bin/python")
    for name, value in {
        "jobs": OrderedDict(), "pending": deque(), "current_session": None,
        "session_order": [], "session_index": {},
    }.items():
        monkeypatch.setattr(reading, name, value)
    return reading


@pytest.mark.parametrize("english_silero", [True, False], ids=["silero-installed", "omnivoice-only"])
def test_an_english_article_uses_an_english_capable_voice(reader, monkeypatch, english_silero):
    model = SimpleNamespace(speakers=[speech.EN_VOICE]) if english_silero else None
    monkeypatch.setattr(speech, "en_model", model)
    monkeypatch.setattr(speech, "worker_up", lambda: True)
    spoken = []
    samples = np.zeros(8, dtype=np.float32)

    def english_voice(text, voice):
        assert model is not None, "A missing English Silero model cannot speak."
        spoken.append((text, "en"))
        return samples

    def multilingual_voice(text, lang, voice, duration):
        spoken.append((text, lang))
        return samples, speech.SR

    def russian_voice(text, voice):
        pytest.fail("The server routed an English article to a Russian voice.")

    monkeypatch.setattr(speech, "synthesize_en", english_voice)
    monkeypatch.setattr(speech, "worker_synth", multilingual_voice)
    monkeypatch.setattr(speech, "synthesize_ru", russian_voice)
    text = "The new voice reads this page aloud."
    body = reader.Prefetch({"paragraphs": [text], "session": "article", "lang": "auto", "hint": "en-US"})
    response = reader.prefetch(body)
    (job_id,) = response["ids"]
    job = reader.jobs[job_id]
    speech.synthesize(job.text, job.lang, job.voice)
    assert spoken == [(text, "en")]
    assert response["langs"] == ["en"]
    assert response["voices"] == [job.voice]
    assert job.voice in reader.health()["voices"]["en"]


def test_missing_english_voices_report_installation_step_without_queueing_russian(reader, monkeypatch):
    monkeypatch.setattr(speech, "en_model", None)
    monkeypatch.setattr(speech, "omnivoice_available", lambda: False)
    assert "en" not in reader.health()["langs"]
    body = reader.Prefetch({"paragraphs": ["Please read this sentence."], "lang": "auto", "session": "article"})
    with pytest.raises(reader.HTTPException) as error:
        reader.prefetch(body)
    assert error.value.status_code == 503
    assert error.value.code == "missingEnglish"
    assert "English" in error.value.detail and "install.sh" in error.value.detail
    assert not reader.jobs


def test_cpu_reader_can_read_both_languages_and_explains_gpu_dub_requirement(reader, monkeypatch):
    monkeypatch.setattr(speech, "en_model", SimpleNamespace(speakers=[speech.EN_VOICE]))
    monkeypatch.setattr(speech, "omnivoice_available", lambda: False)
    assert set(reader.health()["langs"]) == {"ru", "en"}
    body = reader.Prefetch({"paragraphs": ["Проверка связи.", "Checking the connection."], "session": "article",
                            "voices": {"en": speech.OMNI + speech.OMNI_PRESETS[0]}})
    response = reader.prefetch(body)
    assert response["langs"] == ["ru", "en"]
    assert response["voices"] == [speech.SPEAKER, speech.EN_VOICE]
    with pytest.raises(reader.HTTPException) as error:
        speech.require_dub_voice(speech.OMNI + speech.OMNI_PRESETS[0])
    assert error.value.status_code == 503
    assert "GPU" in error.value.detail


def test_unsupported_language_mid_article_keeps_the_previous_reading_session(reader, monkeypatch):
    monkeypatch.setattr(speech, "en_model", None)
    monkeypatch.setattr(speech, "omnivoice_available", lambda: False)
    original = reader.prefetch(reader.Prefetch({"paragraphs": ["Первая статья."], "session": "working"}))
    with pytest.raises(reader.HTTPException) as error:
        reader.prefetch(reader.Prefetch({"paragraphs": ["Другая статья.", "English."], "session": "new"}))
    assert error.value.status_code == 503
    assert reader.current_session == "working"
    assert list(reader.jobs) == list(reader.pending) == reader.session_order == original["ids"]
