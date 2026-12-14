"""Offline acquisition and removal tests, with no changes to shared model files."""
import hashlib
import io
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
import translate
from voiceon import models, dubbing, speech
from voiceon.http import HTTPException


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "STORE", tmp_path / "private")
    monkeypatch.setattr(models, "external", lambda name: None)
    monkeypatch.setattr(models, "active", {})
    monkeypatch.setattr(models, "errors", {})
    monkeypatch.setattr(dubbing, "dub_jobs", {})
    fake = {"model.safetensors": [4, hashlib.sha256(b"test").hexdigest()]}
    monkeypatch.setitem(models.CATALOG, "whisper", dict(repo="x", revision="pin", files=fake))
    monkeypatch.setattr(models.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"test"))
    return models.STORE


def action(name, cmd):
    return models.change(models.Action({"id": name, "action": cmd}))


def test_one_transfer_and_atomic_publish(store, monkeypatch):
    gate, entered = threading.Event(), threading.Event()
    calls = []

    def response(url, **kwargs):
        calls.append(url)
        entered.set()
        assert gate.wait(4)
        return io.BytesIO(b"test")

    monkeypatch.setattr(models.urllib.request, "urlopen", response)
    action("whisper", "download")
    assert entered.wait(2)
    action("whisper", "download")
    assert len(calls) == 1 and not (store / "whisper").exists()
    with pytest.raises(HTTPException):
        action("whisper", "remove")
    gate.set()
    models.ensure("whisper", lambda: None)
    assert len(calls) == 1 and models.installed("whisper")
    action("whisper", "remove")
    assert not (store / "whisper").exists()


def test_bad_download_never_becomes_a_model(store, monkeypatch):
    monkeypatch.setattr(models.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"oops"))
    with pytest.raises(RuntimeError):
        models.ensure("whisper", lambda: None)
    assert not (store / "whisper").exists()
    assert models.errors["whisper"] == "download"
    monkeypatch.setattr(models.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"test"))
    action("whisper", "download")
    models.ensure("whisper", lambda: None)
    assert models.installed("whisper")


def test_shared_weights_omni_and_unowned_folders_are_protected(store, monkeypatch, tmp_path):
    (store / "qwen").mkdir(parents=True)
    marker = store / "qwen" / "mine"
    marker.write_text("keep")
    monkeypatch.setattr(models, "external", lambda name: tmp_path)
    for name in ("qwen", "whisper", "omni", "../outside", [], None):
        with pytest.raises(HTTPException):
            action(name, "remove")
    assert marker.read_text() == "keep"


def test_managed_local_is_opt_in(store, monkeypatch, tmp_path):
    monkeypatch.setattr(translate, "CONFIG", tmp_path / "config.json")
    calls = []
    monkeypatch.setattr(models, "request", lambda name, **kw: calls.append(name))
    def save(**options):
        server.set_config(server.Config({"translator": {"kind":"local", **options}}))
    save(base_url="http://localhost:9999/v1", model="custom")
    assert not calls
    save(managed=True)
    assert calls == ["gemma"] and server.get_config()["translator"]["managed"]
    save(base_url="http://localhost:9999/v1", model="custom")
    assert not translate.settings().get("managed")


def test_video_only_starts_without_reader(store, monkeypatch, tmp_path):
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv/voiceon-only").touch()
    monkeypatch.setattr(speech, "ROOT", tmp_path)
    monkeypatch.setattr(speech, "ready", threading.Event())
    monkeypatch.setattr(speech, "model", None)
    monkeypatch.setattr(speech, "en_model", None)
    monkeypatch.setattr(speech, "omnivoice_available", lambda: True)
    speech.load_models()
    assert speech.ready.is_set()
    assert all(v.startswith(speech.OMNI) for voices in speech.voices().values() for v in voices)


def test_whisper_uses_existing_model_and_never_downloads_for_cpu(store, monkeypatch, tmp_path):
    monkeypatch.setattr(speech, "WORKER_PY", Path(sys.executable))
    monkeypatch.setattr(translate, "CONFIG", tmp_path / "config.json")
    calls = []
    def prepare(name):
        calls.append(name)
        models.ensure(name, lambda: None)
    assert speech.asr_device(prepare) == "gpu"
    assert speech.asr_device(prepare) == "gpu"
    assert calls == ["whisper"]
    translate.CONFIG.write_text('{"asr_device":"cpu"}')
    action("whisper", "remove")
    assert speech.asr_device(prepare) == "cpu"
    assert calls == ["whisper"]
