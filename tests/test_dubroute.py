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


# The same local check applies before translation and when the original might be voiced.
import caption_language as language

DE = "Wir fahren heute mit dem Zug nach Berlin und kommen am Abend an."
UK = "Сьогодні ми їдемо потягом до Києва і повертаємося додому ввечері."


def test_mislabeled_same_script_and_other_scripts():
    for label, text, expected in [
        ("en", DE, "de"), ("en", "Die Straße führt über die Brücke zurück in die Stadt.", "de"),
        ("en", "La estación se encuentra en el centro de la ciudad y abre cada mañana.", "es"),
        ("en", "Aujourd’hui nous allons prendre le train pour Paris et nous arriverons ce soir.", "fr"),
        ("en", "Hoje vamos viajar de trem para a cidade e vamos voltar amanhã de manhã.", "pt"),
        ("en", "Bugün İstanbul’a gidiyoruz ve yarın öğleden sonra eve döneceğiz.", "tr"),
        ("en", "Tänään matkustamme junalla Helsinkiin ja palaamme kotiin huomenna.", "fi"),
        ("en", "Vandaag gaan we met de trein naar Amsterdam en morgen komen we weer thuis.", "nl"),
        ("en", "Oggi prenderemo il treno per Roma e torneremo a casa domani mattina.", "it"),
        ("en", "Dzisiaj jedziemy pociągiem do Warszawy i wrócimy do domu jutro rano.", "pl"),
        ("en", "Hôm nay chúng tôi đi tàu đến Hà Nội và sẽ trở về nhà vào ngày mai.", "vi"),
        ("en", "Bugun biz Toshkentga poyezdda boramiz va ertaga uyga qaytamiz.", "uz"),
        ("ru", UK, "uk"), ("uk", "Сегодня мы едем на поезде в Москву и вернёмся домой вечером.", "ru"),
        ("en", "我们今天要去北京，明天早上回来。", "zh"),
        ("zh", "We are taking the train to London and will arrive late this evening.", "en")]:
        track = captions(label, [line(0, text)])
        detected, by = language.identify(track)
        assert detected == expected and by
        assert route.choose({**track,"language":detected}, label)["route"] == "translator"


def test_letter_evidence_and_proper_names():
    assert language.detect(["Die Straße führt über die Brücke."]) == "de"
    assert language.detect(["Її ім’я Єва"]) == "uk"
    assert language.detect(["Today we will speak with Mr Müller about his new book and the history of the city."]) == "en"
    assert language.detect(["OK"]) is None


def test_detect_across_track():
    assert language.detect(["Welcome to the show. " * 80, DE * 160]) == "de"


def test_wrong_language_draft_rejected():
    assert not route.usable([line(0, DE)], "en", [line(0, UK)])


def test_matching_language_kept():
    assert language.identify(captions("en")) == ("en", None)
    assert language.identify(captions("ru", RU)) == ("ru", None)
