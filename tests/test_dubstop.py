"""Run real dub jobs through routing, mixing, encoding and caching with an offline voice."""
import json, os, pathlib, sys, time
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import dubcache
import phrases
import server
import translate
from voiceon import captions, diagnostics, dubbing, render, speech


@pytest.fixture
def srv(tmp_path, monkeypatch):
    # The offline renderer below supplies the English voice and the GPU worker.
    monkeypatch.setattr(speech, "en_model", SimpleNamespace(speakers=[speech.EN_VOICE]))
    monkeypatch.setattr(speech, "omnivoice_available", lambda: True)
    monkeypatch.setattr(render, "DUBS", tmp_path / "dubs")
    monkeypatch.setattr(captions, "TRANSLATIONS", tmp_path / "translations")
    monkeypatch.setattr(diagnostics, "ERRORS", tmp_path / "errors.log")
    monkeypatch.setattr(captions, "remember_video", lambda video: None)
    monkeypatch.setattr(translate, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(translate, "language_of", lambda texts, complete=None: "en")
    dubbing.dub_jobs.clear(); dubbing.dub_queue.clear()
    yield dubbing
    dubbing.dub_jobs.clear(); dubbing.dub_queue.clear()


def job(srv, calls, after=None):
    """A dub in English of English captions: 12 sentences over 6 minutes, so many segments."""
    page = phrases.from_page({"language": "en", "auto": False, "segments": [
        {"start": 30.0 * i, "duration": 3.0, "text": f"This is sentence number {i}."} for i in range(12)]})
    j = render.DubJob("abcdefghijk", "en", "", "en_0", "api", page)
    def speak(idx, lang, voice):
        calls.append(list(idx))
        if after:
            after(j, len(calls))
        tone = (0.2 * np.sin(2 * np.pi * 440 * np.arange(speech.SR) / speech.SR)).astype(np.float32)
        return [tone for _ in idx]
    j.speak = speak
    return j


def test_a_cancelled_dub_stops_after_the_piece_it_is_voicing(srv):
    calls = []
    j = job(srv, calls, after=lambda j, n: n == 2 and srv.cancel(j.key))
    srv.dub_jobs[j.key] = j
    j.run()
    assert j.state == "stopped"
    assert len(calls) == 2 and j.done < j.total


def test_a_stopped_dub_asked_for_again_voices_only_what_is_left(srv):
    calls, once = [], []
    def stop(j, n):
        if n == 2 and not once:
            once.append(1)
            srv.cancel(j.key)
    j = job(srv, calls, after=stop)
    srv.dub_jobs[j.key] = j
    j.run()
    voiced = [i for c in calls for i in c]
    srv.dub_queue.clear()
    srv.prepare_again(j)
    assert j.state == "queued" and j in srv.dub_queue
    calls.clear()
    j.run()
    assert j.state == "ready"
    again = [i for c in calls for i in c]
    assert not set(again) & set(voiced), "nothing voiced twice"
    assert sorted(voiced + again) == list(range(j.total))


def test_a_queued_dub_that_is_cancelled_leaves_the_queue(srv):
    j = job(srv, [])
    srv.dub_jobs[j.key] = j
    srv.dub_queue.append(j)
    srv.cancel(j.key)
    assert j not in srv.dub_queue and j.state == "stopped"


def test_a_dub_nobody_asks_about_stops_by_itself_and_goes_on_when_asked_again(srv):
    calls = []
    def leave(j, n):
        if n == 1:
            j.seen = time.time() - render.IDLE - 1
    j = job(srv, calls, after=leave)
    srv.dub_jobs[j.key] = j
    j.run()
    assert j.state == "stopped" and len(calls) == 1
    srv.dub_status(j.key)                    # the viewer is back
    assert j.state == "queued" and j in srv.dub_queue


def test_a_dub_cancelled_by_the_extension_is_not_started_again_by_a_late_status_request(srv):
    j = job(srv, [], after=lambda j, n: n == 1 and srv.cancel(j.key))
    srv.dub_jobs[j.key] = j
    j.run()
    srv.dub_status(j.key)
    assert j.state == "stopped" and j not in srv.dub_queue


def test_an_abandoned_dub_can_be_evicted_after_its_renderer_stops(srv):
    j = job(srv, [])
    srv.dub_jobs[j.key] = j
    j.dir.mkdir(parents=True, exist_ok=True)
    (j.dir / "unfinished.dat").write_bytes(b"temporary audio")
    server.set_config(server.Config({"dub_cache_gb": 1 / dubcache.GB}))
    assert j.dir.exists(), "The renderer is still using its directory"
    srv.dub_queue.append(j)
    srv.cancel(j.key)
    assert j.state == "stopped"
    srv.keep_cache()
    assert not j.dir.exists() and j.key not in srv.dub_jobs


@pytest.fixture
def short_video(srv, monkeypatch):
    # One caption per piece. Keeping the real encoder makes the result playable.
    monkeypatch.setattr(render, "PIECE", 3.0)
    return {
        "video": "abcdefghijk", "lang": "en", "voice": speech.OMNI + speech.OMNI_PRESETS[0],
        "captions": {"language": "en", "auto": False, "segments": [
            {"start": 0, "duration": 1, "text": "First voice."},
            {"start": 3, "duration": 1, "text": "Second voice."},
        ]},
    }


def run_short_dub(srv, request, monkeypatch, failed_texts=(), calls=None, amplitude=.25):
    rate = 24000
    tone = (amplitude * np.sin(2 * np.pi * 440 * np.arange(rate) / rate)).astype(np.float32)

    def voice(items):
        if calls is not None:
            calls.extend(item["text"] for item in items)
        if any(item["text"] in failed_texts for item in items):
            raise RuntimeError("voice worker unavailable")
        return [(tone.copy(), rate) for item in items]

    monkeypatch.setattr(speech, "worker_synth_batch", voice)
    key = srv.dub_prepare(srv.PrepareDub(request))["job"]
    srv.dub_queue.popleft().run()
    return key, srv.dub_status(key)


def test_a_voiced_dub_serves_audio_at_both_captions_and_survives_restart(srv, short_video, monkeypatch, tmp_path):
    key, status = run_short_dub(srv, short_video, monkeypatch)
    assert status["state"] == "ready"
    assert status["done"] == status["total"] == 2
    manifest = json.loads(srv.dub_manifest(key).body)
    assert [phrase["text"] for phrase in manifest["phrases"]] == ["First voice.", "Second voice."]
    track = tmp_path / "returned.webm"
    track.write_bytes(srv.dub_track(key).body)
    audio = render.decode(track, 8000)
    for start in [0, 3]:
        clip = audio[start * 8000:(start + 1) * 8000]
        assert np.sqrt(np.mean(clip ** 2)) > 0.05, f"missing voice at {start}s"
    srv.dub_jobs.clear()
    assert srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))["state"] == "ready"
    assert not srv.dub_queue
    assert srv.dub_jobs[key].builder is None and not srv.dub_jobs[key].raw_clips


@pytest.mark.parametrize("failed", [(), ("Second voice.",)], ids=["complete", "partial"])
@pytest.mark.parametrize("release", ["switched-off", "viewer-gone"])
def test_cache_cleanup_preserves_the_open_film_until_the_viewer_leaves(srv, short_video, monkeypatch, failed, release):
    key, _ = run_short_dub(srv, short_video, monkeypatch, failed_texts=failed)
    folder = render.DUBS / key
    os.utime(folder, (100, 100))
    srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))
    last_used = folder.stat().st_mtime
    server.set_config(server.Config({"dub_cache_gb": 1 / dubcache.GB}))
    assert folder.is_dir() and key in srv.dub_jobs, "The newly applied limit erased the playing film"
    assert last_used > 100, "Reopening a known dub should update its disk LRU"
    if release == "switched-off":
        srv.dub_cancel(srv.DubCancel({"job": key}))
        srv.dub_status(key)  # a final in-flight poll must not acquire the film again
    else:
        srv.dub_jobs[key].seen = time.time() - render.IDLE - 1
    srv.keep_cache()
    assert not folder.exists() and key not in srv.dub_jobs


def test_a_voice_that_failed_every_phrase_is_reported_and_can_be_retried(srv, short_video, monkeypatch):
    texts = [line["text"] for line in short_video["captions"]["segments"]]
    key, status = run_short_dub(srv, short_video, monkeypatch, failed_texts=texts)
    assert status["state"] != "ready", status
    assert status["error"], "the user needs an explanation when the entire voice track failed"
    with pytest.raises(srv.HTTPException):
        srv.dub_track(key)
    srv.dub_jobs.clear()
    _, recovered = run_short_dub(srv, short_video, monkeypatch)
    assert recovered["state"] == "ready" and recovered["done"] == 2


def test_a_partly_voiced_dub_keeps_the_good_audio_and_reports_the_loss(srv, short_video, monkeypatch, tmp_path):
    key, status = run_short_dub(srv, short_video, monkeypatch, failed_texts=["Second voice."])
    piece = tmp_path / "first.mp4"
    piece.write_bytes(srv.dub_piece(key, "0").body)
    assert np.max(np.abs(render.decode(piece, 8000))) > 0.1
    # Both a visible failure and a usable but explicitly incomplete result are valid outcomes.
    def reports_loss(result):
        return (result["state"] != "ready" or result["done"] < result["total"]
                or bool(result.get("error") or result.get("warning") or result.get("skipped")))
    assert reports_loss(status), status
    srv.dub_jobs.clear()
    cached = srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))
    assert reports_loss(cached), "a restart must not turn partial audio into an unqualified success"


def test_a_legacy_silent_track_is_not_reused_as_a_finished_dub(srv, short_video, monkeypatch):
    key = srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))["job"]
    folder = render.DUBS / key
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {"video": short_video["video"], "lang": "en", "voice": short_video["voice"],
                "captions": {"language": "en"}, "phrases": [], "edges": [0, 5], "holds": {}}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    render.write_opus(folder / render.TRACK, np.zeros(5 * 24000, dtype=np.float32), 24000)
    assert srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))["state"] != "ready"
    _, rebuilt = run_short_dub(srv, short_video, monkeypatch)
    assert rebuilt["done"] == rebuilt["total"] == 2 and rebuilt["state"] == "ready"


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("missing", ["First voice.", "Second voice."])
def test_retry_repairs_only_the_missing_phrase_and_rebuilds_both_audio_intervals(
        srv, short_video, monkeypatch, tmp_path, restart, missing):
    key, partial = run_short_dub(srv, short_video, monkeypatch, failed_texts=[missing])
    assert (partial["state"], partial["voice_failure"], partial["done"], partial["total"]) == ("partial", "partial", 1, 2)
    assert srv.dub_jobs[key].builder is None and not srv.dub_jobs[key].raw_clips
    if restart:
        srv.dub_jobs.clear()
    assert srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))["state"] == "partial"
    assert not srv.dub_queue
    repair = {**short_video, "retry": True}
    calls = []
    key, final = run_short_dub(srv, repair, monkeypatch, calls=calls)
    assert calls == [missing]
    assert final["state"] == "ready" and final["done"] == final["total"] == 2
    track = tmp_path / "repaired.webm"
    track.write_bytes(srv.dub_track(key).body)
    audio = render.decode(track, 8000)
    for start in [0, 3]:
        assert np.sqrt(np.mean(audio[start*8000:(start+1)*8000]**2)) > .05
    assert not (render.DUBS / key / "recovery").exists()


@pytest.mark.parametrize("amplitude,state", [(0.0, "error"), (.001, "ready")])
def test_digital_silence_fails_while_quiet_speech_levels_are_accepted(srv, short_video, monkeypatch, amplitude, state):
    key, final = run_short_dub(srv, short_video, monkeypatch, amplitude=amplitude)
    assert final["state"] == state
    if state == "error":
        assert final["voice_failure"] == "error" and final["done"] == 0 and not final["ready"]
        assert not list((render.DUBS / key / "pieces").glob("*.mp4"))
        srv.dub_jobs.clear()
        with pytest.raises(srv.HTTPException):
            srv.dub_track(key)
