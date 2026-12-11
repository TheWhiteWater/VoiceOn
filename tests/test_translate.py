"""Subtitle translation in batches (docs/spec/video-dub.md, step 3): one output line per input line, in order."""
import json, pathlib, sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import translate  # noqa: E402


def fake_model(replies):
    """A chat() stand-in that returns the queued replies and records the batches it was asked for."""
    asked = []
    def chat(lines, target):
        asked.append(list(lines))
        r = replies.pop(0)
        return r(lines) if callable(r) else r
    return chat, asked


def test_batches_keep_order_and_count():
    chat, asked = fake_model([lambda ls: [f"ru:{x}" for x in ls]] * 3)
    out = translate.translate_lines([f"line {i}" for i in range(60)], "ru", chat=chat, batch=25)
    assert out == [f"ru:line {i}" for i in range(60)]
    assert [len(b) for b in asked] == [25, 25, 10]


def test_wrong_line_count_is_retried_then_the_translation_fails():
    # 0.21: lines the translator never translated are not read in the original language; the dub fails instead
    chat, asked = fake_model([["only one"], lambda ls: [f"ru:{x}" for x in ls]])        # bad, then good
    assert translate.translate_lines(["a", "b"], "ru", chat=chat, batch=2) == ["ru:a", "ru:b"]
    chat, asked = fake_model([["x"], ["y"], ["z"]])                                     # bad three times
    with pytest.raises(translate.Untranslated):
        translate.translate_lines(["c", "d"], "ru", chat=chat, batch=2)
    assert len(asked) == 3


def test_numbered_reply_is_placed_by_number_and_a_dropped_line_is_asked_for_again():
    reply = json.dumps({"lines": [{"i": 2, "t": "второй"}, {"i": 1, "t": "первый"}, {"i": 4, "t": "четвёртый"},
                                  {"i": 5, "t": "пятый"}, {"i": 6, "t": "шестой"}]})
    assert translate.parse_reply(reply, 6) == ["первый", "второй", None, "четвёртый", "пятый", "шестой"]
    chat, asked = fake_model([translate.parse_reply(reply, 6), ["третий"]])
    out = translate.translate_lines(["one", "two", "three", "four", "five", "six"], "ru", chat=chat, batch=6)
    assert out == ["первый", "второй", "третий", "четвёртый", "пятый", "шестой"]
    assert asked[1] == ["three"]                           # only the line that did not come back
    chat, _ = fake_model([translate.parse_reply(reply, 6), [None], [""]])
    with pytest.raises(translate.Untranslated):            # it never comes: nothing is read in its place
        translate.translate_lines(["one", "two", "three", "four", "five", "six"], "ru", chat=chat, batch=6)


def test_parse_reply_accepts_json_object_or_list():
    assert translate.parse_reply(json.dumps({"lines": ["а", "б"]})) == ["а", "б"]
    assert translate.parse_reply('```json\n["а", "б"]\n```') == ["а", "б"]
    assert translate.parse_reply("not json") is None


def test_reply_with_a_broken_wrapper_keeps_its_lines():
    # local Gemma sometimes drops the closing brace of {"lines": [...]} (2026-12-06, zh->en, 25 lines)
    text = '```json\n{"lines": [{"i": 1, "t": "One."}, {"i": 2, "t": "Two, \\"quoted\\"."}]\n```'
    assert translate.parse_reply(text, 2) == ["One.", 'Two, "quoted".']


def test_reply_cut_off_mid_line_keeps_the_whole_lines():
    text = '{"lines": [{"i": 1, "t": "One."}, {"i": 2, "t": "Tw'
    assert translate.parse_reply(text, 2) == ["One.", None]


def test_batches_run_in_parallel_and_keep_their_order():
    import threading, time
    seen, lock = [], threading.Lock()

    def chat(lines, target, budgets=None):
        with lock:
            seen.append(threading.get_ident())
        time.sleep(0.05)
        return [f"{x}!" for x in lines]

    lines = [str(i) for i in range(10)]
    t = time.time()
    assert translate.translate_lines(lines, "en", chat=chat, batch=2, parallel=5) == [f"{x}!" for x in lines]
    assert time.time() - t < 0.2                      # five batches at once, not one after another
    assert len(set(seen)) > 1


def test_a_finished_translation_is_kept_and_not_asked_again(tmp_path):
    calls = []
    def chat(lines, target, budgets=None):
        calls.append(len(lines)); return [f"{x}!" for x in lines]
    args = dict(video="vid", captions_lang="zh", target="ru", budgets=[10, 10, 10], cache=tmp_path, chat=chat)
    assert translate.translate_cached(["a", "b", "c"], **args) == ["a!", "b!", "c!"]
    assert translate.translate_cached(["a", "b", "c"], **args) == ["a!", "b!", "c!"]
    assert calls == [3]


def test_other_lines_or_budgets_are_translated_anew(tmp_path):
    calls = []
    def chat(lines, target, budgets=None):
        calls.append(len(lines)); return [f"{x}!" for x in lines]
    base = dict(video="vid", captions_lang="zh", target="ru", cache=tmp_path, chat=chat)
    translate.translate_cached(["a", "b"], budgets=[10, 10], **base)
    translate.translate_cached(["a", "c"], budgets=[10, 10], **base)
    translate.translate_cached(["a", "c"], budgets=[10, 20], **base)
    assert calls == [2, 2, 2]


def test_a_translation_that_failed_is_not_kept(tmp_path):
    calls = []
    def chat(lines, target, budgets=None):
        calls.append(len(lines)); return None                   # the model keeps failing
    args = dict(video="vid", captions_lang="zh", target="ru", budgets=[10], cache=tmp_path, chat=chat)
    for _ in range(2):
        with pytest.raises(translate.Untranslated):
            translate.translate_cached(["a"], **args)
    assert len(calls) == 6                                      # 3 tries, twice: nothing was kept
    assert not list(tmp_path.iterdir())


def test_batches_come_in_order_as_soon_as_ready(tmp_path):
    import threading, time
    gate = threading.Event()
    def chat(lines, target, budgets=None):
        if lines[0] == "c":                                     # the second batch is slow
            gate.wait(2)
        return [f"{x}!" for x in lines]
    got = translate.translate_batches(["a", "b", "c", "d"], "ru", chat=chat, batch=2, parallel=2)
    first = next(got)
    assert first == (0, ["a!", "b!"]) and not gate.is_set()     # the first batch did not wait for the slow one
    gate.set()
    assert list(got) == [(2, ["c!", "d!"])]


def test_on_demand_the_lines_under_the_viewer_are_translated_first_then_the_rest(tmp_path):
    # version 6: the viewer jumps ahead before the video is translated; that part comes first, the rest after it
    lines = [f"l{i}" for i in range(100)]
    asked = []
    def chat(ls, target, budgets=None):
        asked.append(ls[0])
        return [f"ru:{x}" for x in ls]
    t = translate.Lazy(lines, "vid", "en", "ru", [50] * 100, tmp_path, chat=chat, batch=25, parallel=1)
    t.focus(60)
    assert t.get(60, 70) == [f"ru:l{i}" for i in range(60, 70)]
    assert asked[0] == "l50"                                # the batch holding line 60 first
    assert t.get(0, 100) == [f"ru:l{i}" for i in range(100)]
    assert sorted(asked) == ["l0", "l25", "l50", "l75"]
    t.wait()
    kept = translate.Lazy(lines, "vid", "en", "ru", [50] * 100, tmp_path, chat=lambda *a, **k: 1 / 0, batch=25)
    assert kept.get(0, 100) == [f"ru:l{i}" for i in range(100)]      # kept whole: the second dub asks no one


def test_on_demand_a_batch_never_translated_fails_the_dub_and_nothing_is_kept(tmp_path):
    # 0.21: before, such a batch was voiced in the original language and the dub was kept as translated
    def chat(lines, target, budgets=None):
        if "c" in lines:
            raise ConnectionRefusedError("down")
        return [f"ru:{x}" for x in lines]
    t = translate.Lazy(["a", "b", "c", "d"], "vid", "en", "ru", [50] * 4, tmp_path, chat=chat, batch=2, parallel=1)
    assert t.get(0, 2) == ["ru:a", "ru:b"]
    with pytest.raises(translate.Untranslated, match="down"):
        t.get(2, 4)
    t.wait()
    assert not list(tmp_path.glob("*.json"))


def test_the_setting_made_under_the_old_name_is_carried_over_once(tmp_path):
    old, new = tmp_path / "pagereader" / "config.json", tmp_path / "voiceon" / "config.json"
    old.parent.mkdir(); old.write_text('{"translator": {"kind": "local"}}')
    translate._carry_over(new, old)
    assert new.read_text() == old.read_text() and (new.stat().st_mode & 0o777) == 0o600
    new.write_text('{"translator": {"kind": "groq"}}')
    translate._carry_over(new, old)                     # the new one is never overwritten
    assert "groq" in new.read_text()


# ---- seams (docs/spec/video-dub.md, «Стыки», 0.17): the translator knows each line's time ---------------------------
def test_each_line_is_sent_with_its_seconds_and_the_translation_is_asked_to_take_about_as_long(monkeypatch):
    sent = {}

    class Reply:
        def __init__(self, req):
            sent["body"] = json.loads(req.data)
        def read(self):
            return json.dumps({"choices": [{"message": {"content": json.dumps({"lines": [{"i": 1, "t": "привет"}]})}}]}).encode()
    monkeypatch.setattr(translate.urllib.request, "urlopen", lambda req, timeout=0: Reply(req))
    monkeypatch.setattr(translate.json, "load", lambda f: json.loads(f.read()))
    assert translate._ask("m", ["hello there"], "ru", [70], url="http://x", api_key="") == ["привет"]
    prompt = sent["body"]["messages"][0]["content"]
    line = json.loads(prompt.split("\n")[-1])[0]
    assert line == {"i": 1, "t": "hello there", "sec": 5.0, "max": 70}       # 70 / (14.8 * 0.95) = 4.98 s
    assert '"sec"' in prompt and "about as long" in prompt


# 0.20.1: the translator is checked before a dub: one short line must come back in the language asked for.
# It was down for two days and dubs were voiced in the original language and kept as Russian ones.
def test_a_translator_that_answers_in_the_language_asked_passes_the_check():
    assert translate.check("ru", chat=lambda lines, target: ["Доброе утро, как дела?"]) is None
    assert translate.check("zh", chat=lambda lines, target: ["早上好，你好吗？"]) is None
    assert translate.check("en", chat=lambda lines, target: ["Good morning, how are you?"], source="zh") is None


def test_a_translator_that_is_down_or_does_not_translate_fails_the_check():
    def down(lines, target):
        raise OSError("Connection refused")
    assert "Connection refused" in translate.check("ru", chat=down)
    assert translate.check("ru", chat=lambda lines, target: [lines[0]])            # the original back
    assert translate.check("ru", chat=lambda lines, target: [""])
    assert translate.check("ru", chat=lambda lines, target: None)


# ---- 0.22: route 3 by whole sentences (docs/spec/video-dub.md, «Маршрут 3: перевод по предложениям») -----------------
def lines_of(*texts, gap_before=()):
    """Caption lines one second each, back to back; a line in gap_before follows 3 s of silence."""
    out, t = [], 0.0
    for k, text in enumerate(texts):
        if k in gap_before:
            t += 3.0
        out.append({"text": text, "start": t, "end": t + 1.0})
        t += 1.0
    return out


def answer(*entries):
    return json.dumps({"sentences": [{"from": a, "to": b, "t": t} for a, b, t in entries]})


def test_lines_come_back_as_whole_sentences_with_the_lines_they_cover():
    units = lines_of("where are", "the governors", "yeah maybe")
    asked = []
    def complete(prompt):
        asked.append(prompt)
        return answer((1, 2, "Где губернаторы?"), (3, 3, "Да, возможно."))
    got = translate.sentences(units, "ru", complete=complete)
    assert got == [{"a": 0, "b": 1, "text": "Где губернаторы?"}, {"a": 2, "b": 2, "text": "Да, возможно."}]
    sent = json.loads(asked[0].split("\n")[-1])
    assert sent == [{"i": 1, "t": "where are", "s": 1.0}, {"i": 2, "t": "the governors", "s": 1.0},
                    {"i": 3, "t": "yeah maybe", "s": 1.0}]
    assert "Russian" in asked[0] and '"sentences"' in asked[0]


def test_a_line_after_a_silence_is_marked_and_a_sentence_across_it_is_asked_again():
    units = lines_of("and the winner is", "john", gap_before=(1,))
    replies = [answer((1, 2, "И победитель — Джон.")), answer((1, 1, "И победитель —"), (2, 2, "Джон."))]
    asked = []
    def complete(prompt):
        asked.append(prompt)
        return replies.pop(0)
    got = translate.sentences(units, "ru", complete=complete)
    assert [s["text"] for s in got] == ["И победитель —", "Джон."]
    assert json.loads(asked[0].split("\n")[-1])[1] == {"i": 2, "t": "john", "s": 1.0, "gap": 3.0}
    assert len(asked) == 2


@pytest.mark.parametrize("bad", [
    answer((1, 1, "Раз."), (3, 3, "Три.")),                       # line 2 is in no sentence
    answer((1, 2, "Раз."), (2, 3, "Два.")),                       # line 2 is in two
    answer((2, 3, "Два."), (1, 1, "Раз.")),                       # out of order
    answer((1, 2, "Раз."), (3, 3, "")),                           # an empty translation
    answer((1, 3, "я " * 160)),                                   # 320 characters: the voice cannot say that in one go
    answer((1, 1, "one"), (2, 2, "two"), (3, 3, "three")),        # the original again
    "I cannot help with that",                                    # not JSON
])
def test_an_answer_that_breaks_the_rules_is_asked_again_and_then_fails_the_dub(bad):
    units = lines_of("one", "two", "three")
    calls = []
    def complete(prompt):
        calls.append(1)
        return bad
    with pytest.raises(translate.Untranslated, match="not translated"):
        translate.sentences(units, "ru", complete=complete)
    assert len(calls) == 3


def test_a_translator_that_fails_counts_as_a_try_and_its_error_is_told():
    def complete(prompt):
        raise RuntimeError("claude exited 1: not signed in")
    with pytest.raises(translate.Untranslated, match="not signed in"):
        translate.sentences(lines_of("one"), "ru", complete=complete)


def test_a_name_or_a_number_alone_does_not_fail_the_language_check():
    units = lines_of("john", "that is all", "see you", "bye", "two thousand")
    ok = answer((1, 1, "John."), (2, 2, "Это всё."), (3, 3, "Увидимся."), (4, 4, "Пока."), (5, 5, "Две тысячи."))
    assert len(translate.sentences(units, "ru", complete=lambda p: ok)) == 5      # 4 of 5 are in Russian: enough
    half = answer((1, 1, "John."), (2, 2, "That is all."), (3, 3, "See you."), (4, 4, "Пока."), (5, 5, "Две тысячи."))
    with pytest.raises(translate.Untranslated):                                    # 2 of 5: not a translation
        translate.sentences(units, "ru", complete=lambda p: half)


def test_requests_hold_up_to_forty_lines_and_are_cut_at_the_longest_pause():
    units = lines_of(*[f"l{k}" for k in range(100)], gap_before=(35, 78))
    assert translate.sentence_batches(units) == [(0, 35), (35, 75), (75, 100)]
    asked = []
    def complete(prompt):
        ls = json.loads(prompt.split("\n")[-1])
        asked.append(len(ls))
        return answer(*[(x["i"], x["i"], "Строка.") for x in ls])
    got = translate.sentences(units, "ru", complete=complete, parallel=1)
    assert asked == [35, 40, 25]
    assert [(s["a"], s["b"]) for s in got] == [(k, k) for k in range(100)]        # numbered through the whole video


def test_a_finished_sentence_translation_is_kept_and_a_failed_one_is_not(tmp_path):
    units, calls = lines_of("where are", "the governors"), []
    def complete(prompt):
        calls.append(1)
        return answer((1, 2, "Где губернаторы?"))
    args = dict(video="vid", captions_lang="en", target="ru", cache=tmp_path, complete=complete)
    first = translate.sentences_cached(units, **args)
    assert translate.sentences_cached(units, **args) == first and len(calls) == 1
    with pytest.raises(translate.Untranslated):
        translate.sentences_cached(lines_of("other"), **{**args, "video": "bad", "complete": lambda p: "nope"})
    assert [p.name for p in tmp_path.iterdir()] == ["vid.en.ru.sentences.json"]


def test_claude_is_a_translator_with_a_default_model(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    cfg.write_text('{"translator": {"kind": "claude", "model": "", "base_url": "", "api_key": ""}}')
    monkeypatch.setattr(translate, "CONFIG", cfg)
    assert translate.settings()["kind"] == "claude" and translate.settings()["model"] == "haiku"


def test_claude_is_called_without_tools_or_settings_outside_the_project(monkeypatch):
    seen = {}
    class Done:
        returncode, stdout, stderr = 0, '{"sentences": []}', ""
    def run(argv, **kw):
        seen.update(argv=argv, **kw)
        return Done()
    monkeypatch.setattr(translate.subprocess, "run", run)
    assert translate.claude_cli("the prompt", "haiku") == '{"sentences": []}'
    argv = seen["argv"]
    assert argv[1] == "-p" and argv[argv.index("--model") + 1] == "haiku"
    assert argv[argv.index("--tools") + 1] == ""                      # captions are someone else's text: no tools
    assert argv[argv.index("--setting-sources") + 1] == "" and "--strict-mcp-config" in argv
    assert "--no-session-persistence" in argv
    assert seen["input"] == "the prompt" and seen["timeout"]
    here = pathlib.Path(__file__).resolve().parent.parent
    assert here not in pathlib.Path(seen["cwd"]).resolve().parents and pathlib.Path(seen["cwd"]).resolve() != here


def test_claude_failing_is_an_error_not_an_empty_translation(monkeypatch):
    class Failed:
        returncode, stdout, stderr = 1, "", "Not logged in"
    monkeypatch.setattr(translate.subprocess, "run", lambda argv, **kw: Failed())
    with pytest.raises(RuntimeError, match="Not logged in"):
        translate.claude_cli("p", "haiku")
    class Empty:
        returncode, stdout, stderr = 0, "  ", ""
    monkeypatch.setattr(translate.subprocess, "run", lambda argv, **kw: Empty())
    with pytest.raises(RuntimeError):
        translate.claude_cli("p", "haiku")


# ---- YouTube's translation as a draft (docs/spec/video-dub.md, 0.24) --------------------------------------------
def test_youtubes_translation_goes_with_its_line_as_a_draft_and_the_original_is_the_truth():
    units, asked = lines_of("where are", "the governors", "yeah maybe"), []
    def complete(prompt):
        asked.append(prompt)
        return answer((1, 2, "Где губернаторы?"), (3, 3, "Да, возможно."))
    got = translate.sentences(units, "ru", complete=complete, drafts=["Где", "", "Да может быть."])
    assert [x["text"] for x in got] == ["Где губернаторы?", "Да, возможно."]
    sent = json.loads(asked[0].split("\n")[-1])
    assert [x.get("y") for x in sent] == ["Где", None, "Да может быть."]
    assert '"y"' in asked[0].split("Rules:")[0] and "draft" in asked[0] and "truth" in asked[0]


def test_without_a_draft_the_request_is_what_it_was():
    units = lines_of("where are", "the governors")
    plain = translate.sentence_prompt(units, "ru", [0, 0])
    assert translate.sentence_prompt(units, "ru", [0, 0], None) == plain
    assert translate.sentence_prompt(units, "ru", [0, 0], ["", ""]) == plain and '"y"' not in plain


def test_a_rejected_answer_is_asked_again_with_the_draft_and_each_request_gets_its_own_lines():
    units, asked = lines_of(*[f"line {k}" for k in range(50)]), []
    def complete(prompt):
        asked.append(prompt)
        sent = json.loads(prompt.split("\n")[-1])
        assert all(x["y"] == "черновик " + x["t"].split()[-1] for x in sent)        # every line with its own draft
        if len(asked) == 1:
            return "nope"
        return answer(*[(x["i"], x["i"], "Строка сказана.") for x in sent])
    got = translate.sentences(units, "ru", complete=complete, parallel=1, drafts=[f"черновик {k}" for k in range(50)])
    assert len(got) == 50 and len(asked) == 3 and asked[1].startswith("Your previous answer was rejected")


def test_a_corrected_translation_and_one_from_scratch_are_kept_apart(tmp_path):
    units, calls = lines_of("where are", "the governors"), []
    def complete(prompt):
        calls.append(prompt)
        return answer((1, 2, "Где губернаторы?"))
    args = dict(video="vid", captions_lang="en", target="ru", cache=tmp_path, complete=complete)
    translate.sentences_cached(units, **args)
    translate.sentences_cached(units, **args, drafts=["Где", "губернаторы"])
    translate.sentences_cached(units, **args, drafts=["Где", "губернаторы"])
    assert len(calls) == 2 and '"y"' in calls[1]
    translate.sentences_cached(units, **args)
    assert len(calls) == 2                                   # the one from scratch is still there


def test_only_claude_corrects_youtubes_translation():
    assert translate.DRAFTS == ("claude",)


def test_claude_gets_twelve_requests_at_once():
    # 2026-12-09, a 37-minute video (25 requests of 40 lines, each 22-62 s): four at once took 292 s; twelve
    # requests took 133 s four at once and 54 s twelve at once, none rejected
    assert translate.PARALLEL["claude"] == 12


# 0.27: the translator is asked which language a caption track is in
def test_language_of_reads_the_code_from_the_reply():
    got = []
    def complete(prompt):
        got.append(prompt)
        return '{"language": "zh-Hans"}'
    assert translate.language_of(["大 家 好", "我 是 飞 行 员"], complete) == "zh"
    assert "大 家 好" in got[0] and "ISO 639-1" in got[0]


def test_language_of_gives_none_for_an_answer_that_is_not_a_code():
    assert translate.language_of(["hello"], lambda p: "I think it is English") is None
    assert translate.language_of(["hello"], lambda p: '{"language": "English"}') is None


def test_language_of_sends_at_most_the_start_of_the_track():
    got = []
    translate.language_of(["word " * 100] * 50, lambda p: got.append(p) or '{"language": "en"}')
    assert len(got[0]) < 2200
