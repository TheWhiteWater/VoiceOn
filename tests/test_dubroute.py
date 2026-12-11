"""Where a dub's text comes from (docs/spec/video-dub.md, «Маршруты», 0.21): what is nearest to ready is taken."""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import dubroute as route  # noqa: E402


def line(start, text, step=0.3, dur=4.0):
    ws = text.split()
    got = {"start": start, "duration": dur, "text": text}
    if len(ws) > 1:
        got["words"] = [{"t": round(start + k * step, 3), "w": w} for k, w in enumerate(ws)]
    return got


EN = [line(12.56, "where are the governors"), line(21.28, "yeah maybe"), line(31.28, "you seen them"),
      line(34.32, "no governors in here sir"), line(37.12, "only me")]
RU = [line(12.56, "Где губернаторы?"), line(21.28, "Да, может,"), line(31.28, "Вы их видели?"),
      line(34.32, "Здесь нет губернаторов, сэр,"), line(37.12, "только я.")]


def captions(lang="en", segments=EN, **more):
    return {"segments": segments, "language": lang, "is_generated": True, **more}


def test_captions_in_the_language_to_hear_are_taken_as_they_are():
    got = route.choose(captions("ru", RU), "ru")
    assert got["route"] == "captions"
    assert got["texts"] == [p["text"] for p in got["items"]] and got["texts"][0] == "Где губернаторы?"


def test_youtubes_own_translation_is_taken_and_no_translator_is_needed():
    got = route.choose(captions(draft=RU), "ru")
    assert got["route"] == "youtube"
    assert got["texts"] == ["Где губернаторы?", "Да, может,", "Вы их видели?", "Здесь нет губернаторов, сэр, только я."]
    assert [p["start"] for p in got["items"]] == [12.56, 21.28, 31.28, 34.32]     # the translation's own times
    assert got["originals"] == ["where are the governors", "yeah maybe", "you seen them", "no governors in here sir only me"]


def test_without_youtubes_translation_the_translator_is_asked():
    got = route.choose(captions(), "ru")
    assert got["route"] == "translator" and got["texts"] is None
    assert got["originals"] == [p["text"] for p in got["items"]]


def test_a_translation_that_is_the_original_again_is_not_taken():
    assert route.choose(captions(draft=EN), "ru")["route"] == "translator"
    de = [line(1.0, "wo sind die gouverneure"), line(5.0, "ja vielleicht")]
    assert route.choose(captions("de", de, draft=de), "en")["route"] == "translator"   # same letters, same text


def test_a_translation_that_stops_before_the_video_does_is_not_taken():
    long = EN + [line(100.0, "and a lot more is said later"), line(200.0, "right to the end")]
    assert route.choose(captions(segments=long, draft=RU), "ru")["route"] == "translator"
    assert route.choose(captions(segments=long, draft=RU + [line(199.0, "до самого конца.")]), "ru")["route"] == "youtube"


def test_an_empty_translation_is_not_taken():
    assert route.choose(captions(draft=[]), "ru")["route"] == "translator"
    assert route.choose(captions(draft=[line(1.0, "[Музыка]")]), "ru")["route"] == "translator"


def test_the_translators_route_gives_the_lines_to_translate_by_sentences():
    # 0.22: the translator joins the lines into sentences itself; the server gives it cleaned lines with their times
    tb = {"language": "en", "segments": [{"text": "where are", "start": 0.0, "duration": 2.0},
                                         {"text": "[Music]", "start": 2.0, "duration": 2.0},
                                         {"text": "the governors", "start": 2.0, "duration": 2.0}]}
    plan = route.choose(tb, "ru")
    assert plan["route"] == "translator" and plan["texts"] is None
    assert [u["text"] for u in plan["units"]] == ["where are", "the governors"]


# ---- 0.22.1: YouTube's translation that does not fit the speech goes to our translator -----------------------------
def dense(texts_of, n=30, step=4.0):
    """Lines said back to back, one every `step` seconds, no word times."""
    return [{"start": k * step, "duration": step, "text": texts_of(k)} for k in range(n)]


def test_a_youtube_translation_far_too_long_for_fast_speech_is_marked_as_not_fitting():
    orig = dense(lambda k: f"fast english sentence number {k} said in four seconds.")
    long = dense(lambda k: f"Очень длинное русское предложение номер {k}, которое никак нельзя выговорить за четыре "
                           "секунды, даже если говорить заметно быстрее обычного.")
    plan = route.choose({"language": "en", "segments": orig, "draft": long}, "ru")
    assert plan["route"] == "youtube" and plan["behind"] > 1 / 3 and route.falls_behind(plan)
    assert [u["text"] for u in plan["units"]] == [s["text"] for s in orig]     # the original, for our translator


def test_a_youtube_translation_that_fits_stays():
    orig = dense(lambda k: f"fast english sentence number {k} said in four seconds.")
    fits = dense(lambda k: f"Русское предложение номер {k}, оно помещается.")
    plan = route.choose({"language": "en", "segments": orig, "draft": fits}, "ru")
    assert plan["route"] == "youtube" and plan["behind"] == 0 and not route.falls_behind(plan)
    same = route.choose({"language": "ru", "segments": fits}, "ru")
    assert not route.falls_behind(same)                          # captions in the language to hear are taken as is


# ---- YouTube's translation as a draft for our translator (docs/spec/video-dub.md, 0.24) -------------------------
def test_a_youtube_translation_that_fits_is_a_draft_for_claude_only():
    orig = dense(lambda k: f"fast english sentence number {k} said in four seconds.")
    fits = dense(lambda k: f"Русское предложение номер {k}, оно помещается.")
    plan = route.choose({"language": "en", "segments": orig, "draft": fits}, "ru")
    assert route.drafts(plan, "claude") == [s["text"] for s in fits] and len(plan["units"]) == len(fits)
    assert route.drafts(plan, "local") is None and route.drafts(plan, "agent") is None
    assert route.drafts(plan, "groq") is None


def test_a_translation_that_does_not_fit_or_is_not_youtubes_is_no_draft():
    orig = dense(lambda k: f"fast english sentence number {k} said in four seconds.")
    long = dense(lambda k: f"Очень длинное русское предложение номер {k}, которое никак нельзя выговорить за четыре "
                           "секунды, даже если говорить заметно быстрее обычного.")
    assert route.drafts(route.choose({"language": "en", "segments": orig, "draft": long}, "ru"), "claude") is None
    assert route.drafts(route.choose({"language": "en", "segments": orig}, "ru"), "claude") is None
    assert route.drafts(route.choose({"language": "ru", "segments": orig}, "ru"), "claude") is None


def test_the_draft_rule_is_asked_with_the_configured_translator_not_the_jobs_mode():
    # found by a real dub (2026-12-09): a job's translator is "api" or "agent", the kind is in the settings
    orig = dense(lambda k: f"fast english sentence number {k} said in four seconds.")
    fits = dense(lambda k: f"Русское предложение номер {k}, оно помещается.")
    plan = route.choose({"language": "en", "segments": orig, "draft": fits}, "ru")
    assert route.translator("api", "claude") == "claude" and route.drafts(plan, route.translator("api", "claude"))
    assert route.translator("agent", "claude") == "agent" and route.drafts(plan, route.translator("agent", "claude")) is None
    assert route.drafts(plan, route.translator("api", "local")) is None


# 0.27: the language of a caption track is checked against its text (spec «Язык субтитров проверяется по тексту»)
ZH = [line(0.2, "好 了 吗？ 好 了， 开 始 了。"), line(2.1, "大 家 好， 我 是 飞 行 员 王 晨。"),
      line(4.0, "大 家 好， 我 是 严 忠 岳。")]


def test_chinese_text_labelled_english_is_not_voiced_as_english():
    tb = captions("en", ZH)
    assert route.real_language(tb, "en") == ("zh", "script")
    assert route.choose({**tb, "language": "zh"}, "en")["route"] == "translator"


def test_text_in_the_script_of_its_label_keeps_the_label_without_a_translator():
    assert route.real_language(captions("en"), "en") == ("en", None)
    assert route.real_language(captions("ru", RU), "en") == ("ru", None)


def test_the_translator_confirms_a_label_that_matches_the_language_to_hear():
    asked = []
    def ask(texts):
        asked.append(texts)
        return "es"
    assert route.real_language(captions("en"), "en", ask) == ("es", "translator")
    assert asked and "where are the governors" in asked[0][0]


def test_the_translator_agrees_and_the_label_stays():
    assert route.real_language(captions("en"), "en", lambda texts: "en") == ("en", None)


def test_the_translator_is_not_asked_when_the_track_goes_to_it_anyway():
    def ask(texts):
        raise AssertionError("asked")
    assert route.real_language(captions("en"), "ru", ask) == ("en", None)
    assert route.real_language(captions("en", ZH), "en", ask) == ("zh", "script")


def test_a_translator_that_fails_leaves_the_language_found_by_script():
    def ask(texts):
        raise RuntimeError("down")
    assert route.real_language(captions("en"), "en", ask) == ("en", None)
    assert route.real_language(captions("en"), "en", lambda texts: None) == ("en", None)


def test_latin_text_labelled_chinese_is_unknown_and_the_translator_is_asked():
    assert route.real_language(captions("zh"), "zh") == ("und", "script")
    assert route.real_language(captions("zh"), "zh", lambda texts: "en") == ("en", "translator")


def test_a_label_of_an_unknown_script_is_not_checked_by_script():
    assert route.real_language(captions("ka", ZH), "en") == ("ka", None)
