"""Reading a private document must leave its text out of normal service logs."""
from collections import OrderedDict, deque
import logging
from pathlib import Path
import sys
from threading import Condition

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voiceon import reading, speech


@pytest.mark.parametrize("synthesis_succeeds", [True, False], ids=["success", "engine-error"])
def test_reading_logs_do_not_include_the_document(synthesis_succeeds, monkeypatch, caplog):
    class QueueDrained(Exception):
        pass

    lock = Condition()

    def end_worker():
        raise QueueDrained

    def synthesize(text, lang, voice):
        if not synthesis_succeeds:
            raise RuntimeError(f"voice unavailable for {text}")
        return np.ones(4800, dtype=np.float32) / 10, 48000

    text = "private-reading-marker"
    job = reading.Job("test-id", text, "en", "en_0")
    monkeypatch.setattr(lock, "wait", end_worker)
    monkeypatch.setattr(reading, "lock", lock)
    monkeypatch.setattr(reading, "jobs", OrderedDict([(job.id, job)]))
    monkeypatch.setattr(reading, "pending", deque([job.id]))
    monkeypatch.setattr(reading, "cache_bytes", 0)
    monkeypatch.setattr(speech, "synthesize", synthesize)
    import torch
    monkeypatch.setattr(torch, "set_num_threads", lambda _: None)

    with caplog.at_level(logging.INFO, logger=reading.log.name), pytest.raises(QueueDrained):
        reading.worker()
    assert job.done.is_set()
    if synthesis_succeeds:
        assert job.state == "done" and job.wav.startswith(b"RIFF")
    else:
        assert job.state == "error" and "voice unavailable" in job.error
    assert text not in caplog.text
