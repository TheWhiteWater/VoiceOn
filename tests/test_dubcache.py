"""The disk cache of dubs has a size limit set by the person; the dubs used longest ago are erased first, never one
in progress (docs/spec/video-dub.md, version 7, point 9)."""
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import dubcache  # noqa: E402


def dub(root, key, mb, used_at):
    d = root / key / "pieces"
    d.mkdir(parents=True)
    (d / "0.mp4").write_bytes(b"\0" * int(mb * 1024 * 1024))
    os.utime(root / key, (used_at, used_at))
    return root / key


def test_used_counts_every_file_of_every_dub(tmp_path):
    dub(tmp_path, "a", 1, 100)
    dub(tmp_path, "b", 2, 200)
    assert dubcache.used(tmp_path) == 3 * 1024 * 1024


def test_the_dubs_used_longest_ago_go_first_until_the_cache_fits(tmp_path):
    dub(tmp_path, "old", 2, 100)
    dub(tmp_path, "mid", 2, 200)
    dub(tmp_path, "new", 2, 300)
    gone = dubcache.trim(tmp_path, 4 * 1024 * 1024)
    assert gone == ["old"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mid", "new"]


def test_a_dub_in_progress_is_never_erased(tmp_path):
    dub(tmp_path, "old", 2, 100)
    dub(tmp_path, "new", 2, 300)
    gone = dubcache.trim(tmp_path, 1024 * 1024, keep={"old"})
    assert gone == ["new"]
    assert [p.name for p in tmp_path.iterdir()] == ["old"]


def test_an_undeletable_entry_does_not_count_as_freed_space(tmp_path, monkeypatch):
    old = dub(tmp_path, "old", 1, 100)
    new = dub(tmp_path, "new", 1, 200)
    remove = dubcache.shutil.rmtree
    def remove_writable(path, *args, **kwargs):
        if path == old:
            if kwargs.get("ignore_errors"):
                return
            raise PermissionError("cannot remove this test entry")
        remove(path, *args, **kwargs)
    monkeypatch.setattr(dubcache.shutil, "rmtree", remove_writable)
    assert dubcache.trim(tmp_path, 1024 * 1024) == ["new"]
    assert old.is_dir() and not new.exists()


def test_touch_makes_a_dub_the_most_recent(tmp_path):
    dub(tmp_path, "a", 2, 100)
    dub(tmp_path, "b", 2, 200)
    dubcache.touch(tmp_path / "a")
    assert dubcache.trim(tmp_path, 3 * 1024 * 1024) == ["b"]


def test_a_cache_that_fits_is_left_alone_and_a_missing_one_is_empty(tmp_path):
    dub(tmp_path, "a", 1, 100)
    assert dubcache.trim(tmp_path, 5 * 1024 * 1024) == []
    assert dubcache.used(tmp_path / "nothing") == 0
    assert dubcache.trim(tmp_path / "nothing", 0) == []


def test_the_limit_is_5_gb_by_default_and_kept_beside_the_translator(tmp_path):
    cfg = tmp_path / "config.json"
    assert dubcache.limit_gb(cfg) == 5
    cfg.write_text(json.dumps({"translator": {"kind": "local"}}))
    dubcache.save_limit(10, cfg)
    stored = json.loads(cfg.read_text())
    assert stored == {"translator": {"kind": "local"}, "dub_cache_gb": 10}
    assert dubcache.limit_gb(cfg) == 10
    assert oct(cfg.stat().st_mode & 0o777) == "0o600"


def test_a_limit_out_of_range_is_refused(tmp_path):
    cfg = tmp_path / "config.json"
    for bad in (0, -1, 1001, "x"):
        try:
            dubcache.save_limit(bad, cfg)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} was taken")
    assert dubcache.limit_gb(cfg) == 5


# 0.19.2: an extension put in again forgets the person's voice; a dub made before is not made again for that
def made(root, key, video, lang, voice, used_at, track=True):
    d = root / key
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"video": video, "lang": lang, "voice": voice, "edges": [0, 10],
                                                "phrases": [{"text": "Hello.", "start": 0, "duration": 1}]}))
    if track:
        (d / "track.webm").write_bytes(b"x")
    os.utime(d, (used_at, used_at))


def test_a_finished_dub_of_the_video_in_the_language_is_found_whatever_its_voice(tmp_path):
    made(tmp_path, "old", "vid", "ru", "omnivoice:male, young adult", 100)
    made(tmp_path, "new", "vid", "ru", "omnivoice:male, elderly", 200)
    made(tmp_path, "en", "vid", "en", "omnivoice:female, young adult", 300)
    made(tmp_path, "half", "vid", "ru", "omnivoice:female, elderly", 400, track=False)
    made(tmp_path, "other", "xyz", "ru", "omnivoice:male, low pitch", 500)
    assert dubcache.made_voice(tmp_path, "vid", "ru") == "omnivoice:male, elderly"   # the one used last, finished
    assert dubcache.made_voice(tmp_path, "vid", "zh") is None


# 0.21 («Маршруты», rule 5): a finished dub that breaks the rules is not played, it is made again
def manifest(phrases, lang="ru", captions="en"):
    return {"video": "v", "lang": lang, "voice": "x", "captions": {"language": captions, "auto": True}, "phrases": phrases}


def ph(text, original, start, caption_start):
    return {"text": text, "original": original, "start": start, "caption_start": caption_start, "duration": 1.0}


def test_a_dub_that_voiced_the_original_as_the_translation_is_broken():
    m = manifest([ph("where are the governors", "where are the governors", 12.5, 12.5),
                  ph("yeah maybe", "yeah maybe", 21.3, 21.3), ph("Вы их видели?", "you seen them", 31.3, 31.3)])
    assert "original" in dubcache.broken(m)
    same_language = manifest([ph("привет", "привет", 1.0, 1.0)], captions="ru")
    assert dubcache.broken(same_language) is None          # captions in the language to hear: the text is the original


def test_a_dub_with_phrases_before_their_time_is_broken():
    m = manifest([ph("Где губернаторы?", "where are the governors", 12.5, 12.5),
                  ph("Да, может", "yeah maybe", 14.0, 21.3)])
    assert "before" in dubcache.broken(m)


def test_an_old_track_missing_every_phrase_in_one_piece_is_rebuilt():
    m = manifest([ph("Первое", "First", 0, 0), ph("Третье", "Third", 60, 60)])
    m["edges"] = [0, 30, 60, 65]
    assert dubcache.broken(m)
    m["phrases"].insert(1, ph("Второе", "Second", 30.25, 30))
    assert dubcache.broken(m) is None


def test_a_malformed_sibling_manifest_never_hides_a_usable_dub(tmp_path):
    made(tmp_path, "good", "video", "en", "working voice", 100)
    made(tmp_path, "bad", "video", "en", "broken voice", 200)
    path = tmp_path / "bad" / "manifest.json"
    original = json.loads(path.read_text())
    for change in ({"captions": "en"}, {"captions": {"language": 42}}, {"edges": 123}, {"holds": "bad"},
                   {"phrases": [ph("Hello.", "Hello.", "broken", 0.0)]},
                   {"phrases": [ph("Hello.", "Hello.", 0.0, "broken")]}):
        path.write_text(json.dumps({**original, **change}))
        assert dubcache.made_voice(tmp_path, "video", "en") == "working voice"


def test_a_sound_dub_is_not_broken_and_made_voice_skips_a_broken_one(tmp_path):
    good = manifest([ph("Где губернаторы?", "where are the governors", 12.5, 12.5), ph("Да, может", "yeah maybe", 22.0, 21.3)])
    assert dubcache.broken(good) is None
    bad = manifest([ph("yeah maybe", "yeah maybe", 21.3, 21.3)])
    for name, m, voice, age in (("a", good, "old voice", 100), ("b", bad, "new voice", 0)):
        d = tmp_path / name
        d.mkdir()
        (d / "manifest.json").write_text(json.dumps({**m, "voice": voice, "edges": [0, 30]}))
        (d / "track.webm").write_bytes(b"x")
        t = d.stat().st_mtime - age
        os.utime(d, (t, t))
    assert dubcache.made_voice(tmp_path, "v", "ru") == "old voice"


def test_mislabeled_german_voice_is_not_replayed_as_english():
    m = {"lang":"en","captions":{"language":"en","route":"captions"},
         "phrases":[{"start":0,"duration":4,"text":"Wir fahren heute mit dem Zug nach Berlin und kommen am Abend an."}]}
    assert dubcache.broken(m) == "spoken text is de, expected en"
    m["phrases"][0]["text"] = "We are taking the train to Berlin today and will arrive this evening."
    assert dubcache.broken(m) is None
