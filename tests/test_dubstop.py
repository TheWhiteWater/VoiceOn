"""Run real dub jobs through routing, mixing, encoding and caching with an offline voice."""
import json, os, pathlib, sys, time
from types import SimpleNamespace

import threading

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
    assert status["voice_cost"] > 0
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


@pytest.mark.parametrize("fault", ["silence", "nan", "short", "exception", "wrong_count"])
def test_failure_inside_one_piece_retains_both_neighbors_and_only_retries_the_gap(
        srv, short_video, monkeypatch, tmp_path, fault):
    from voiceon import phrases_audio
    monkeypatch.setattr(render, "PIECE", 30.)
    short_video["captions"]["segments"].append({"start": 6, "duration": 1, "text": "Third voice."})
    calls = []
    good = (0.2 * np.sin(2 * np.pi * 440 * np.arange(24000) / 24000)).astype(np.float32)

    def worker(batch):
        words = [it["text"] for it in batch]
        calls.append(words)
        if "Second voice." in words:
            if fault == "exception":
                raise RuntimeError("one bad item")
            if fault == "wrong_count":
                return [(good, 24000)] * (len(batch) - 1)
        bad = {"silence": np.zeros_like(good), "nan": good * np.nan, "short": good[:100]}.get(fault)
        return [(bad if x == "Second voice." else good, 24000) for x in words]

    monkeypatch.setattr(speech, "worker_synth_batch", worker)
    key = srv.dub_prepare(srv.PrepareDub(short_video))["job"]
    srv.dub_queue.popleft().run()
    st = srv.dub_status(key)
    assert st["state"] == "partial" and st["done"] == 2 and st["total"] == 3
    assert st["skipped"] == [1] and st["missing_phrases"] == [1]
    assert st["edges"][:3] == [0, 3, 6] and st["ready"] == [0, 1, 2]
    if fault in ("silence", "nan", "short"):
        assert calls[1:] == [["Second voice."]] * (phrases_audio.ATTEMPTS - 1)
    m = json.loads(srv.dub_manifest(key).body)
    assert [p["text"] for p in m["phrases"]] == ["First voice.", "Third voice."]
    assert dubcache.broken(m) is None
    track = tmp_path / "mixed.webm"
    track.write_bytes(srv.dub_track(key).body)
    audio = render.decode(track, 8000)
    for i, t in enumerate((0, 3, 6)):
        level = np.max(np.abs(audio[t*8000:(t+1)*8000]))
        assert level < .001 if i == 1 else level > .1
        piece = tmp_path / f"{i}.mp4"
        piece.write_bytes(srv.dub_piece(key, str(i)).body)
        level = np.max(np.abs(render.decode(piece, 8000)))
        assert level < .001 if i == 1 else level > .1
    srv.dub_jobs.clear()
    cached = srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))
    assert cached["voice_edges"][:3] == [0, 3, 6] and cached["missing_phrases"] == [1]
    repaired = []
    _, ready = run_short_dub(srv, {**short_video, "retry": True}, monkeypatch, calls=repaired)
    assert repaired == ["Second voice."]
    assert ready["state"] == "ready" and ready["done"] == ready["total"] == 3
    assert not (render.DUBS / key / "recovery").exists()


def test_zh_retry_changes_prompt_only_for_the_bad_clip_and_preserves_voice(monkeypatch):
    from voiceon import phrases_audio
    calls = []
    def worker(items):
        calls.append(items)
        return [(np.zeros(24000) if i["text"] == "不。" else np.ones(24000) * .1, 24000) for i in items]
    monkeypatch.setattr(speech, "worker_synth_batch", worker)
    result = phrases_audio.synthesize(["你好。", "不。", "今天是星期五。"], "zh", "omnivoice:test", lambda: None)
    assert all(c is not None for c in result)
    assert len(calls) == 2 and len(calls[1]) == 1
    assert all(c["voice"] == "test" and c["lang"] == "zh" for call in calls for c in call)
    assert calls[1][0]["text"] == "「不」" and calls[1][0]["duration"] == 1.0


def test_cancel_during_batch_retains_accepted_clips_and_never_starts_next_retry(srv, short_video, monkeypatch):
    monkeypatch.setattr(render, "PIECE", 30.)
    key = srv.dub_prepare(srv.PrepareDub(short_video))["job"]
    calls = []
    def worker(items):
        calls.append(items)
        srv.cancel(key)
        return [(np.full(24000, 0 if it["text"] == "Second voice." else .1), 24000) for it in items]
    monkeypatch.setattr(speech, "worker_synth_batch", worker)
    j = srv.dub_queue.popleft()
    j.run()
    assert j.state == "stopped" and len(calls) == 1 and list(j.raw_clips) == [0]
    resumed = []
    _, ready = run_short_dub(srv, short_video, monkeypatch, calls=resumed)
    assert resumed == ["Second voice."] and ready["state"] == "ready"


def test_cpu_voice_failure_is_per_phrase(monkeypatch):
    from voiceon import phrases_audio
    calls = []
    def cpu(text, lang, voice):
        calls.append(text)
        if text == "Lost.":
            raise RuntimeError("bad phrase")
        return np.ones(speech.SR) * .1, speech.SR
    monkeypatch.setattr(speech, "synthesize", cpu)
    out = phrases_audio.synthesize(["One.", "Lost.", "Two."], "en", "en_0", lambda: None)
    assert [a is not None for a in out] == [True, False, True]
    assert calls.count("One.") == calls.count("Two.") == 1


def test_short_mandarin_replies_need_room_for_both_parts():
    from voiceon.phrases_audio import checked_audio
    tone = np.full(24000, .1)
    assert checked_audio(tone[:8400], 24000, "嗯？你先。", "zh") is None
    assert checked_audio(tone, 24000, "嗯？你先。", "zh") is not None
    assert checked_audio(tone[:8400], 24000, "你先。", "zh") is not None
    assert checked_audio(tone[:8400], 24000, "不，不。", "zh") is not None
    tone[:] = 0
    tone[100:200] = tone[-200:-100] = .1
    assert checked_audio(tone, 24000, "好", "zh") is None


def test_multiple_missing_runs_preserve_every_success_and_order(srv, short_video, monkeypatch):
    monkeypatch.setattr(render, "PIECE", 30.)
    words = ["Skip.", "Keep.", "Failed.", "Missing.", "Save.", "Last."]
    short_video["captions"]["segments"] = [
        {"start": k * 3, "duration": 1, "text": word} for k, word in enumerate(words)]
    key, st = run_short_dub(srv, short_video, monkeypatch, failed_texts=[words[i] for i in (0, 2, 3, 5)])
    assert st["state"] == "partial" and st["done"] == 2
    assert st["missing_phrases"] == [0, 2, 3, 5] and st["skipped"] == [0, 2, 4]
    assert st["edges"][:-1] == [0, 3, 6, 12, 15]
    assert [p["text"] for p in json.loads(srv.dub_manifest(key).body)["phrases"]] == ["Keep.", "Save."]


def test_final_mandarin_retries_require_short_audio_and_keep_the_same_voice(monkeypatch):
    from voiceon import phrases_audio
    calls = []
    def worker(items):
        calls.append(items)
        return [(np.full(24000, .1 if len(calls) == 6 else 0.), 24000) for _ in items]
    monkeypatch.setattr(speech, "worker_synth_batch", worker)
    clips = phrases_audio.synthesize(["不。", "今天是星期五。"], "zh", "omnivoice:test", lambda: None)
    assert clips[0] is not None and clips[1] is None
    assert [len(items) for items in calls] == [2, 2, 2, 2, 1, 1]
    assert calls[4][0]["duration"] is None and calls[5][0]["text"] == "不。"
    assert all(batch[0]["voice"] == "test" for batch in calls)
    calls.clear()
    def offline(items):
        calls.append(items)
        raise ConnectionRefusedError()
    monkeypatch.setattr(speech, "worker_synth_batch", offline)
    assert phrases_audio.synthesize(["不。"], "zh", "omnivoice:test", lambda: None) == [None]
    assert len(calls) == phrases_audio.ATTEMPTS


def chrome_job(srv, short_video, monkeypatch):
    server.set_config(server.Config({"translator": {"kind": "chrome"}}))
    assert translate.settings() == {"kind": "chrome"}
    monkeypatch.setattr(translate, "complete", lambda *_: pytest.fail("external translation"))
    short_video["lang"] = "ru"
    short_video["captions"]["draft"] = [
        {"start": 0, "duration": 1, "text": "Перевод YouTube."},
        {"start": 3, "duration": 1, "text": "Ещё один перевод."},
    ]
    checked = srv.dub_prepare(srv.PrepareDub({**short_video, "check": True}))
    assert checked["translator"] == "chrome"
    key = srv.dub_prepare(srv.PrepareDub(short_video))["job"]
    assert key == checked["job"]
    job = srv.dub_queue.popleft()
    assert key != render.DubJob(job.video, job.lang, job.source, job.voice, "api").key
    thread = threading.Thread(target=job.run, daemon=True)
    thread.start()
    for _ in range(200):
        if job.state == "awaiting_translation":
            break
        time.sleep(.01)
    assert job.status()["translation"] == dict(provider="chrome", source="en", target="ru", lines=2, received=0)
    return job, thread


def test_chrome_translates_originals_and_voices_complete_batches(srv, short_video, monkeypatch):
    heard = []
    def voice(items):
        heard.extend(x["text"] for x in items)
        return [(np.sin(np.arange(24000) / 9).astype(np.float32), 24000) for x in items]
    monkeypatch.setattr(speech, "worker_synth_batch", voice)
    job, thread = chrome_job(srv, short_video, monkeypatch)
    assert [l["text"] for l in srv.dub_lines(job.key)["lines"]] == ["First voice.", "Second voice."]
    def send(lines):
        return srv.dub_translate(srv.AgentTranslation({"job": job.key, "lines": lines}))
    with pytest.raises(server.HTTPException):
        send([{"i": 0, "t": "Первый голос."}, {"i": 1, "t": " "}])
    assert job.agent == [None, None]
    assert send([{"i": 0, "t": "Первый голос."}])["remaining"] == 1
    assert job.status()["translation"]["received"] == 1 and not heard
    with pytest.raises(server.HTTPException):
        send([{"i": 0, "t": "Устаревший ответ."}])
    assert send([{"i": 1, "t": "Второй голос."}])["remaining"] == 0
    thread.join(5)
    assert job.state == "ready", job.error
    assert heard == ["Первый голос.", "Второй голос."]
    assert json.loads(srv.dub_manifest(job.key).body)["translated_by"] == "chrome"


def test_chrome_abandoned_download_releases_worker(srv, short_video, monkeypatch):
    job, thread = chrome_job(srv, short_video, monkeypatch)
    srv.cancel(job.key)
    thread.join(2)
    assert job.state == "stopped"


def test_chrome_same_language_skips_translation(srv, short_video, monkeypatch):
    translate.save_settings({"kind": "chrome"})
    with pytest.raises(RuntimeError, match="Chrome Translator"):
        translate.complete("ignored")
    with pytest.raises(RuntimeError, match="Chrome Translator"):
        translate.chat(["ignored"], "ru")
    key, status = run_short_dub(srv, short_video, monkeypatch)
    assert status["state"] == "ready" and status["captions"]["route"] == "captions"


@pytest.mark.parametrize("steps", [8, 16])
def test_fast_dub_is_snapshotted_per_job_and_recovers_silence_at_full_steps(srv, short_video, monkeypatch, steps):
    def key_for(lang):
        return srv.dub_prepare(srv.PrepareDub({**short_video, "lang": lang, "check": True}))["job"]
    normal = {lang: key_for(lang) for lang in ("en", "zh", "ru")}
    assert server.set_config(server.Config({"fast_dub": True}))["dub_steps"] == 16
    old_fast = key_for("en")
    assert server.set_config(server.Config({"dub_steps": steps}))["fast_dub"] is True
    assert (key_for("en") == old_fast) == (steps == 16)
    assert normal["zh"] == key_for("zh")
    assert normal["ru"] != key_for("ru")
    key = srv.dub_prepare(srv.PrepareDub(short_video))["job"]
    assert normal["en"] != key
    assert server.set_config(server.Config({"fast_dub": False}))["fast_dub"] is False
    assert normal["en"] == key_for("en")
    calls = []
    def voice(items, *, steps=32):
        calls.append((steps, [x["text"] for x in items]))
        return [(np.zeros(24000, np.float32) if steps < 32 and x["text"].startswith("Second")
                 else np.sin(np.arange(24000) / 10).astype(np.float32), 24000) for x in items]
    monkeypatch.setattr(speech, "worker_synth_batch", voice)
    srv.dub_queue.popleft().run()
    assert srv.dub_status(key)["state"] == "ready"
    assert json.loads(srv.dub_manifest(key).body)["fast_dub"] is True
    assert json.loads(srv.dub_manifest(key).body)["dub_steps"] == steps
    assert calls == [(steps, ["First voice."]), (steps, ["Second voice."]), (32, ["Second voice."])]


def test_cached_voice_keeps_its_translation_source_without_credentials(srv, short_video, monkeypatch):
    translate.save_settings({"kind": "openai", "base_url": "https://private.invalid/v1",
                             "api_key": "test-only-token", "model": "fixture-model"})
    short_video["lang"] = "ru"

    def complete(prompt, *, provider):
        assert provider["model"] == "fixture-model"
        translate.save_settings({"kind": "local"})
        return json.dumps([{"from": 1, "to": 1, "t": "Первый голос."},
                           {"from": 2, "to": 2, "t": "Второй голос."}])

    monkeypatch.setattr(translate, "complete", complete)
    key, status = run_short_dub(srv, short_video, monkeypatch)
    assert status["state"] == "ready", status.get("error")
    srv.dub_jobs.clear()
    assert srv.dub_prepare(srv.PrepareDub(short_video))["state"] == "ready"
    manifest = json.loads(srv.dub_manifest(key).body)
    assert manifest["captions"]["provider"] == "openai"
    assert manifest["captions"]["model"] == "fixture-model"
    assert "private.invalid" not in str(manifest) and "test-only-token" not in str(manifest)


def test_ukrainian_dub_keeps_separate_replies_at_full_steps(srv, short_video, monkeypatch):
    short_video["lang"] = "uk"
    server.set_config(server.Config({"dub_steps": 8}))

    def complete(prompt, *, provider):
        assert "Ukrainian" in prompt
        return json.dumps([{"from": 1, "to": 1, "t": "З п’ятої?"},
                           {"from": 2, "to": 2, "t": "З сьомої."}])

    monkeypatch.setattr(translate, "complete", complete)
    calls = []
    key, status = run_short_dub(srv, short_video, monkeypatch, calls=calls)
    assert status["state"] == "ready", status
    assert srv.dub_jobs[key].lang == "uk" and srv.dub_jobs[key].dub_steps == 32
    assert calls == ["З п’ятої?", "З сьомої."]


@pytest.mark.parametrize("outcome", ["ready", "error", "stopped", "youtube"])
def test_complete_script_before_opening(srv, monkeypatch, outcome):
    draft = [{"start": 2.0*i, "duration": 1.0, "text": f"Резерв {i}."} for i in range(48)]
    page = phrases.from_page({"language": "en", "auto": False, "draft": draft if outcome == "youtube" else [], "segments": [
        {"start": 2.0*i, "duration": 1.0, "text": f"Line number {i}."} for i in range(48)]})
    j = render.DubJob("abcdefghijk", "uk", "", speech.OMNI + speech.OMNI_PRESETS[0], "api", page)
    monkeypatch.setattr(translate, "settings", lambda: {"kind":"claude","parallel":2})
    started = threading.Event()
    calls, requests, openings = [], [], []
    published = threading.Event()
    write = j.write_piece
    piece = j.dir / "pieces" / "0.mp4"

    def publish(k, audio):
        write(k, audio)
        if k == 0:
            openings.append(piece.read_bytes())
            published.set()

    monkeypatch.setattr(j, "write_piece", publish)

    def complete(prompt, *, provider):
        rows = json.loads(prompt.splitlines()[-1])
        requests.append(len(rows))
        assert not calls and not j.ready and j.state == "translating"
        if outcome == "error":
            return "bad"
        if outcome == "stopped":
            j.cancelled = True
        if outcome == "youtube":
            assert all("y" in row for row in rows)
        return json.dumps([{"from": x["i"], "to": x["i"], "t": "Так " + x["t"].split()[-1]} for x in rows])

    def voice(items):
        calls.extend(i["text"] for i in items)
        if not started.is_set():
            assert j.state == "voicing" and not j.ready and len(j.texts) == 48
            started.set()
        return [(np.sin(np.arange(24000)/12).astype(np.float32), 24000) for _ in items]

    monkeypatch.setattr(translate, "complete", complete)
    monkeypatch.setattr(speech, "worker_synth_batch", voice)
    j.run()
    assert requests == [48]
    assert j.state == ("ready" if outcome == "youtube" else outcome), j.error
    if outcome in ("ready", "youtube"):
        assert started.is_set() and published.is_set()
        assert openings == [piece.read_bytes()]
        assert j.texts[14:16] == ["Так 14.", "Так 15."]
        assert len(calls) == len(set(calls)) == j.done == 48
        assert list(captions.TRANSLATIONS.glob("*.sentences.json"))
    else:
        assert not calls and not j.ready and not j.raw_clips
        assert not list(captions.TRANSLATIONS.glob("*.sentences.json"))


def test_uk_engine_defaults_cache_and_retry(srv, short_video, monkeypatch):
    from voiceon import qwen_uk, phrases_audio
    monkeypatch.setattr(qwen_uk, "weights", lambda: True)
    request = {**short_video, "lang": "uk", "check": True}
    omni = request.pop("voice")
    qwen = "qwen-uk:female, middle-aged"

    def key(**overrides):
        return srv.dub_prepare(srv.PrepareDub({**request, **overrides}))["job"]

    assert key() == key(voice=qwen) != key(voice=omni)
    for lang in ("en", "ru"):
        assert key(lang=lang) == key(lang=lang, voice=omni)
        with pytest.raises(speech.HTTPException):
            key(lang=lang, voice=qwen)
    seen = []

    def batch(texts, preset, estimate):
        assert preset == qwen
        seen.append(texts)
        return [(np.zeros(24000) if t == "Так." and len(seen) == 1 else np.ones(24000), 24000) for t in texts]

    monkeypatch.setattr(speech, "qwen_batch", batch)
    clips = phrases_audio.synthesize(["Так.", "З сьомої."], "uk", qwen, lambda: None)
    assert all(c is not None for c in clips)
    assert seen == [["Так.", "З сьомої."], ["Так."]]
    monkeypatch.setattr(qwen_uk, "weights", lambda: None)
    monkeypatch.setattr(qwen_uk, "supported", lambda: True)
    assert key() == key(voice=qwen) != key(voice=omni)
    monkeypatch.setattr(qwen_uk, "supported", lambda: False)
    assert key() == key(voice=omni) == key(voice=qwen)


def test_youtube_preferences_gate_page_tubebridge_draft_and_cache(srv, short_video, monkeypatch):
    short_video["lang"] = "uk"
    short_video["captions"]["draft"] = [
        {"start": 0, "duration": 1, "text": "Перша."},
        {"start": 3, "duration": 1, "text": "Друга."}]
    def prepare(**extra):
        return srv.dub_prepare(srv.PrepareDub({**short_video, **extra}))
    assert server.get_config()["youtube_captions"] and server.get_config()["youtube_translate"]
    default = prepare()["job"]
    assert srv.dub_jobs[default].page["draft"]
    server.set_config(server.Config({"youtube_translate": False}))
    assert prepare(check=True)["youtube_translate"] is False
    no_draft = prepare()["job"]
    assert no_draft != default and "draft" not in srv.dub_jobs[no_draft].page
    server.set_config(server.Config({"youtube_captions": False, "youtube_translate": True}))
    assert prepare(check=True)["youtube_captions"] is False
    whisper = prepare(source="en")["job"]
    assert whisper not in (default, no_draft)
    job = srv.dub_jobs[whisper]
    assert job.page is None and job.source == "whisper"
    monkeypatch.setattr(captions, "tubebridge", lambda *_: pytest.fail("unexpected caption request"))
    monkeypatch.setattr(render.asr, "cached", lambda *_: True)
    heard = []
    def transcribe(video, **kw):
        heard.append(video)
        raise render.Stopped("checked")
    monkeypatch.setattr(render.asr, "transcribe", transcribe)
    job.run()
    assert heard == [short_video["video"]]
    server.set_config(server.Config({"youtube_captions": True}))
    assert prepare()["job"] == default


@pytest.mark.parametrize("kind", ["local", "openai", "claude", "chatgpt", "groq"])
@pytest.mark.parametrize("missing", [False, True])
def test_translate_whole_video_before_any_speech(srv, monkeypatch, kind, missing):
    page = phrases.from_page({"language":"ru", "auto":False, "segments":[
        {"start":i*2., "duration":1.5, "text":"С седьмой." if i == 42 else f"Номер {i}."}
        for i in range(188)]})
    dub = render.DubJob("abcdefghijk", "en", "", "en_0", "api", page)
    dub.personal = True
    calls = []
    monkeypatch.setattr(translate, "settings", lambda: {"kind":kind, "model":"demo"})

    def complete(prompt, *, provider):
        lines = json.loads(prompt.splitlines()[-1])
        calls.append(len(lines))
        assert provider["kind"] == kind
        assert lines[42]["t"] == "С седьмой."
        return json.dumps({"sentences":[[i,i,"From seven." if i == 43 else f"Number {i}."]
            for i in range(1,189) if not missing or i != 43]})

    def speak(indices, lang, voice):
        assert len(dub.texts) == 188 and dub.texts[42] == "From seven."
        calls.append("voice")
        dub.cancelled = True
        return [np.ones(speech.SR, dtype=np.float32) * .2 for i in indices]

    monkeypatch.setattr(translate, "complete", complete)
    dub.speak = speak
    dub.run()
    assert calls == ([188] if missing else [188, "voice"])
    assert dub.state == ("error" if missing else "stopped")
    assert dub.translation_error == missing
    assert bool(list(captions.TRANSLATIONS.glob("*.sentences.json"))) != missing


@pytest.mark.parametrize("kind", ["local", "openai", "claude", "chatgpt"])
def test_fake_english_label_needs_exactly_one_translation(srv, monkeypatch, kind):
    original = "Wir fahren heute mit dem Zug nach Berlin und kommen am Abend an."
    expected = "We are taking the train to Berlin today and will arrive this evening."
    page = phrases.from_page({"language":"en", "auto":True, "segments":[
        {"start":0., "duration":6., "text":original}]})
    j = render.DubJob("abcdefghijk", "en", "", "en_0", "api", page)
    j.personal = True
    calls = []
    monkeypatch.setattr(translate, "settings", lambda: {"kind":kind, "model":"demo"})

    def complete(prompt, *, provider):
        calls.append(provider["kind"])
        assert original in prompt
        return json.dumps({"sentences":[[1,1,expected]]})

    def voice():
        assert j.texts == [expected]
        calls.append("voice")
        raise render.Stopped("verified")

    monkeypatch.setattr(translate, "complete", complete)
    monkeypatch.setattr(j, "render_available", voice)
    j.run()
    assert calls == [kind, "voice"], j.error
    assert j.captions["language"] == "de" and j.captions["label"] == "en"
    assert j.route == "translator"
