"""RUAccent compatibility. The regular tests use no model files or network.

To exercise the installed RUAccent and real weights (a directory containing dictionary/ and nn/):
  VOICEON_TEST_RUACCENT_WEIGHTS=/path/to/accentuator python -m pytest -q \
    tests/test_accent_compatibility.py -k installed
"""

import os
from pathlib import Path
import shutil
import socket
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ru import accent


WARMUP = "Проверка связи."
SENTENCE = "Сегодня мы слушаем нейросинтезатор."
WORD = "нейросинтезатор"


@pytest.fixture
def current_ruaccent(monkeypatch):
    """Dictionary hits bypass the per-word model. In 1.6 the model has no render_stress."""
    class AccentModel:
        def __init__(self):
            self.session = Mock()
            self.session.get_inputs.return_value = [SimpleNamespace(name="input_ids")]
            self.session.get_outputs.return_value = [SimpleNamespace(name="logits")]
            self.session.run.return_value = [np.zeros((1, len(WORD) + 2, 1))]
            self.id2label = {"0": "O"}

        def tokenizer(self, word, return_tensors):
            return {"input_ids": np.zeros((1, len(word) + 2), dtype=np.int64)}

        def put_accent(self, word):
            return word.replace("затор", "з+атор")

    class RUAccent:
        def load(self, **options):
            self.word_model = AccentModel()

        def process_all(self, text):
            text = text.replace("+", "")  # an existing user mark survives only if VoiceOn protects it
            if text == WARMUP:
                return "Пров+ерка св+язи."
            if WORD in text:
                return text.replace(WORD, self.word_model.put_accent(WORD))
            return text

    package = ModuleType("ruaccent")
    package.RUAccent = RUAccent
    package.accent_model = SimpleNamespace(AccentModel=AccentModel, softmax=lambda logits: np.ones_like(logits))
    monkeypatch.setitem(sys.modules, "ruaccent", package)
    monkeypatch.setattr(accent, "_acc", None)


def test_dictionary_warmup_and_premarked_stress(current_ruaccent):
    assert accent.accent(WARMUP) == "Пров+ерка св+язи."
    assert accent.accent("Слушаем нейросинтез+атор.") == "Слушаем нейросинтез+атор."


def test_unknown_word_after_successful_warmup(current_ruaccent):
    assert accent.accent(WARMUP) == "Пров+ерка св+язи."
    assert accent.accent(SENTENCE) == "Сегодня мы слушаем нейросинтез+атор."


def test_installed_ruaccent_warms_up_and_stresses_a_new_word(tmp_path, monkeypatch):
    weight_path = os.environ.get("VOICEON_TEST_RUACCENT_WEIGHTS")
    if not weight_path:
        pytest.skip("Set VOICEON_TEST_RUACCENT_WEIGHTS for the offline model integration test.")
    weights = Path(weight_path).resolve(strict=True)
    # A partial fixture must fail locally. Keep package caches and any model writes in the temp home.
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HF_HOME", str(home / "hf"))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")

    def refuse_network(*args, **kwargs):
        pytest.fail("The offline RUAccent integration test attempted a network connection.")

    monkeypatch.setattr(socket.socket, "connect", refuse_network)
    from ruaccent import RUAccent, accent_model

    # Isolate this test's patch to the library class from the rest of the suite.
    monkeypatch.setattr(accent_model.AccentModel, "put_accent", accent_model.AccentModel.put_accent)
    monkeypatch.setattr(accent, "_acc", None)
    load = RUAccent.load
    with TemporaryDirectory(dir=tmp_path) as model_dir:
        for subdirectory in ("nn", "dictionary"):
            shutil.copytree(weights / subdirectory, Path(model_dir) / subdirectory)

        def load_local(self, **options):
            return load(self, workdir=model_dir, **options)

        monkeypatch.setattr(RUAccent, "load", load_local)
        assert accent.accent(WARMUP).replace("+", "") == WARMUP
        speech = accent.accent(SENTENCE)
        assert speech.replace("+", "") == SENTENCE
        assert "нейросинтез+атор" in speech
