"""The original timed-caption API and page reader must share the same playable audio IDs."""
from collections import OrderedDict, deque
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from threading import current_thread, Event, Thread

import numpy as np
import pytest

import server
import translate
from voiceon import captions, legacy_dub, reading, speech


@pytest.fixture
def api(monkeypatch):
    ready = Event()
    ready.set()
    monkeypatch.setattr(speech, "ready", ready)
    for name, value in {"jobs": OrderedDict(), "pending": deque(), "current_session": None,
                        "session_order": [], "session_index": {}, "playhead": 0}.items():
        monkeypatch.setattr(reading, name, value)

    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
        thread = Thread(target=httpd.serve_forever, kwargs={"poll_interval": .01})
        thread.start()

        def request(path, payload=None):
            conn = HTTPConnection("127.0.0.1", httpd.server_port, timeout=3)
            try:
                if payload is None:
                    conn.request("GET", path)
                else:
                    conn.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
                response = conn.getresponse()
                body = response.read()
                if response.getheader("Content-Type") == "application/json":
                    body = json.loads(body)
                return response.status, body
            finally:
                conn.close()

        try:
            yield request
        finally:
            httpd.shutdown()
            thread.join()


def test_caption_and_page_return_the_same_cached_waveform(api, monkeypatch):
    text = "Одна фраза."
    status, page = api("/prefetch", {"session": "article", "paragraphs": [text]})
    assert status == 200
    job = reading.jobs[page["ids"][0]]
    wav = reading.to_wav(np.array([0, .25, -.25], dtype=np.float32), speech.SR)
    job.wav, job.state = wav, "done"
    job.done.set()
    monkeypatch.setattr(captions, "tubebridge", lambda *_: {
        "language": "ru", "is_generated": False, "segments": [{"text": text, "start": 1, "duration": 2}],
    })

    status, result = api("/dub", {"video": "abcdefghijk", "session": "film"})
    assert status == 200
    assert result["phrases"] == [{"start": 1, "end": 3, "text": text, "id": job.id, "lang": "ru"}]
    assert api("/audio/" + job.id + "?wait=1") == (200, wav)


def test_missing_captions_leave_the_current_page_queued(api, monkeypatch):
    def missing(*_):
        raise RuntimeError("captions unavailable")

    monkeypatch.setattr(captions, "tubebridge", missing)
    status, page = api("/prefetch", {"session": "article", "paragraphs": ["Продолжаю читать."]})
    assert status == 200
    status, result = api("/dub", {"video": "abcdefghijk", "session": "film"})
    assert status == 502 and "captions unavailable" in result["detail"]
    assert reading.current_session == "article" and list(reading.pending) == page["ids"]
    assert api("/audio/unknown")[0] == 404


def test_late_caption_translation_keeps_the_new_reading_queue(api, monkeypatch, tmp_path):
    monkeypatch.setattr(legacy_dub, "FIRST_BATCH", 1)
    monkeypatch.setattr(captions, "TRANSLATIONS", tmp_path)
    monkeypatch.setattr(captions, "tubebridge", lambda *_: {
        "language": "en", "is_generated": False, "segments": [
            {"text": "First.", "start": 0, "duration": 1}, {"text": "Second.", "start": 5, "duration": 1},
        ],
    })
    entered, release = Event(), Event()
    workers = []

    def translate_lines(lines, target):
        if lines == ["First."]:
            return ["Первая."]
        workers.append(current_thread())
        entered.set()
        assert release.wait(5)
        return ["Вторая."]

    monkeypatch.setattr(translate, "translate_lines", translate_lines)
    try:
        status, film = api("/dub", {"video": "abcdefghijk", "session": "film", "lang": "ru"})
        assert status == 200 and entered.wait(5)
        late = reading.jobs[film["phrases"][1]["id"]]
        assert late.text is None
        status, page = api("/prefetch", {"session": "new-page", "paragraphs": ["Читаю страницу."]})
        assert status == 200
    finally:
        release.set()
        for thread in workers:
            thread.join(5)

    assert late.text == "Вторая." and list(reading.pending) == page["ids"]
    cached = json.loads((tmp_path / "abcdefghijk.en.ru.json").read_text())
    assert cached["lines"] == ["Первая.", "Вторая."]
