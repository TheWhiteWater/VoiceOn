"""Grouping YouTube caption segments into spoken phrases (docs/spec/video-dub.md, step 4)."""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from phrases import group  # noqa: E402


def seg(text, start, duration):
    return {"text": text, "start": start, "duration": duration}


def test_manual_captions_split_at_sentence_ends():
    # the opening of 3Blue1Brown aircAruvnKk, English manual captions as TubeBridge returns them
    out = group([
        seg("This is a 3.", 4.22, 1.18),
        seg("It's sloppily written and rendered at an extremely low resolution of 28x28 pixels,", 6.06, 4.653),
        seg("but your brain has no trouble recognizing it as a 3.", 10.713, 3.007),
    ])
    assert [p["text"] for p in out] == [
        "This is a 3.",
        "It's sloppily written and rendered at an extremely low resolution of 28x28 pixels, "
        "but your brain has no trouble recognizing it as a 3.",
    ]
    assert out[0]["start"] == 4.22 and round(out[0]["end"], 2) == 5.4
    assert out[1]["start"] == 6.06 and round(out[1]["end"], 2) == 13.72


def test_auto_captions_without_punctuation_split_at_pauses_and_length():
    # ASR: short overlapping pieces, no punctuation; a 2 s silence before "so today"
    segs = [seg("we are going to look at", 0.0, 2.5), seg("how neural networks learn", 2.0, 2.4),
            seg("so today we start", 6.4, 2.0), seg("with the simplest one", 8.2, 2.0)]
    out = group(segs)
    assert [p["text"] for p in out] == ["we are going to look at how neural networks learn",
                                        "so today we start with the simplest one"]
    long_asr = [seg(f"word{i} word word word", i * 1.0, 1.2) for i in range(40)]   # 40 s without a pause
    out = group(long_asr)
    assert all(p["end"] - p["start"] <= 14.5 for p in out)
    assert len(out) >= 3


def test_noise_tags_and_line_breaks_are_dropped():
    out = group([seg("[Music]", 0.0, 3.0), seg("Hello\nthere.", 3.0, 1.0), seg("[Applause] Thanks.", 5.0, 1.0)])
    assert [p["text"] for p in out] == ["Hello there.", "Thanks."]


def test_long_sentence_is_capped_by_characters():
    words = " ".join(["longword"] * 60) + "."
    out = group([seg(words[:250], 0.0, 5.0), seg(words[250:], 5.0, 5.0)])
    assert all(len(p["text"]) <= 300 for p in out)


# ---- captions taken in the YouTube page (docs/spec/video-dub.md, "Субтитры со страницы") -----------------------
import pytest  # noqa: E402
import phrases  # noqa: E402


def test_page_captions_become_a_transcript_like_the_servers():
    got = phrases.from_page({"language": "en", "auto": True, "segments": [seg("hello there", 0.5, 2), seg("again", 3, 1.5)],
                             "draft": [seg("привет", 0.5, 2)]})
    assert got["language"] == "en" and got["is_generated"] is True
    assert [s["text"] for s in got["segments"]] == ["hello there", "again"]
    assert got["draft"] == [{"text": "привет", "start": 0.5, "duration": 2.0}]


@pytest.mark.parametrize("bad", [None, {}, {"language": "en", "segments": []}, {"language": "en", "segments": "x"},
                                 {"language": "", "segments": [seg("a", 0, 1)]},
                                 {"language": "en", "segments": [{"text": "a", "start": "soon", "duration": 1}]}])
def test_page_captions_that_make_no_sense_are_not_taken(bad):
    assert phrases.from_page(bad) is None


def test_page_captions_drop_empty_lines_and_keep_a_sane_size():
    got = phrases.from_page({"language": "en", "segments": [seg("  ", 0, 1), seg("ok", 1, 1)] + [seg("x", i, 1) for i in range(2, 30000)]})
    assert got["segments"][0]["text"] == "ok"
    assert len(got["segments"]) <= phrases.PAGE_MAX


def test_youtube_translation_is_laid_out_on_the_phrases_by_time():
    items = [{"text": "one two", "start": 0.0, "end": 4.0}, {"text": "three", "start": 5.0, "end": 8.0}]
    draft = [seg("раз", 0.0, 2), seg("два", 2.0, 2), seg("три", 5.1, 3)]
    assert phrases.align(items, draft) == ["раз два", "три"]
    assert phrases.align(items, []) == ["", ""]


# 0.20 («Фраза — по словам»): auto captions come with the time of every word; a phrase ends only where the speaker
# stops (a real pause between words) or at a full stop, never inside continuous speech
def words(line_start, text, step=0.25):
    return [{"t": round(line_start + k * step, 2), "w": w} for k, w in enumerate(text.split())]


def line(start, dur, text, step=0.25):
    return {"start": start, "duration": dur, "text": text, "words": words(start, text, step)}


def test_a_sentence_over_two_caption_lines_without_a_pause_is_one_phrase():
    # RGFtqhv4Hwg 1:40-1:51: auto caption lines stay on screen ~4 s, far longer than their words; by line times the
    # phrase from 1:40 "ran" past 14 s and was cut before "job center", which the voice then said after a silence
    segs = [line(100.2, 4.4, "out of course you haven't it's like a"),
            line(102.4, 4.6, "time warp in here"),
            line(105.0, 4.6, "this used to be the most feared pub in"),
            line(107.8, 4.4, "london now looks like a badly decorated"),
            line(109.4, 4.4, "job center"),
            line(112.6, 4.0, "do you send me")]
    got = phrases.group(segs)
    assert [p["text"] for p in got][-1] == "do you send me"
    assert got[-2]["text"].endswith("badly decorated job center")
    assert got[-2]["end"] < 110.6 and got[-1]["start"] == 112.6


def test_a_long_run_of_speech_is_cut_at_its_longest_pause_between_words():
    segs = [line(0.0 + 3 * k, 3.0, "one two three four five six seven eight", step=0.36) for k in range(12)]
    segs[5] = line(15.0, 3.0, "one two three four", step=0.36)       # the longest pause: after 16.1 s up to 18.0
    got = phrases.group(segs)
    assert len(got) > 1 and all(p["end"] - p["start"] <= phrases.LONGEST_RUN for p in got)
    assert any(p["start"] == 18.0 for p in got)


def test_lines_without_word_times_are_grouped_as_before():
    segs = [{"start": 0.0, "duration": 2.0, "text": "hello there"}, {"start": 5.0, "duration": 2.0, "text": "again"}]
    assert [p["text"] for p in phrases.group(segs)] == ["hello there", "again"]


def test_page_captions_keep_word_times_and_drop_bad_ones():
    got = phrases.from_page({"language": "en", "auto": True, "segments": [
        {"start": 1.0, "duration": 2.0, "text": "a b", "words": [{"t": 1.0, "w": "a"}, {"t": 1.4, "w": "b"}]},
        {"start": 3.0, "duration": 2.0, "text": "c", "words": [{"t": "x", "w": "c"}]}]})
    assert got["segments"][0]["words"] == [{"t": 1.0, "w": "a"}, {"t": 1.4, "w": "b"}]
    assert "words" not in got["segments"][1]


# 0.21 («Маршруты»): real lines of RGFtqhv4Hwg as the extension takes them, the English ones and YouTube's Russian
def yt(start, text, step):
    """A line of YouTube's translation: it spreads the words evenly; a line of one word has no word times."""
    ws = text.split()
    got = {"start": start, "duration": 4.0, "text": text}
    if len(ws) > 1:
        got["words"] = [{"t": round(start + k * step, 3), "w": w} for k, w in enumerate(ws)]
    return got


def test_a_line_of_one_word_has_no_word_times_and_phrases_are_still_cut_by_words():
    # 44 of this video's 274 lines are one word; before 0.21 one such line sent the whole video back to line times
    segs = [line(107.8, 4.4, "london now looks like a badly decorated"),
            {"start": 109.4, "duration": 4.4, "text": "job"},
            line(112.6, 4.0, "do you send me")]
    got = phrases.group(segs)
    assert [p["text"] for p in got] == ["london now looks like a badly decorated job", "do you send me"]
    assert got[0]["end"] < 110.0


def test_one_full_stop_in_auto_captions_does_not_make_them_a_text_with_punctuation():
    segs = [line(3.0 * k, 3.0, "one two three four five six seven eight", step=0.3) for k in range(8)]
    segs[2] = line(6.0, 3.0, "one two mr. four five six seven eight", step=0.3)
    segs[5] = line(16.0, 3.0, "one two three four", step=0.3)                 # a pause of 0.6 s and more before it
    got = phrases.group(segs)
    assert any(p["start"] == 16.0 for p in got), "a pause of the speaker still ends the phrase"


def test_one_line_with_word_times_does_not_make_manual_captions_a_track_by_words():
    segs = [{"start": 0.0, "duration": 4.0, "text": "This is a sentence."}, {"start": 4.0, "duration": 4.0, "text": "And one more."},
            {"start": 8.0, "duration": 4.0, "text": "Two words", "words": [{"t": 8.0, "w": "Two"}, {"t": 8.4, "w": "words"}]},
            {"start": 12.0, "duration": 4.0, "text": "go on here."}, {"start": 16.0, "duration": 4.0, "text": "The end."}]
    got = phrases.group(segs)
    assert [p["text"] for p in got] == ["This is a sentence.", "And one more.", "Two words go on here.", "The end."]
    assert got[0]["end"] == 4.0                            # by the lines' own times


def test_youtubes_translation_is_cut_into_sentences_at_its_punctuation():
    segs = [yt(50.96, "Кто вы? Кажется, меня зовут Стронг", 0.368), yt(53.12, "Ландо. Нет, не", 0.2),
            yt(54.48, "совсем. Вы хоть", 0.119), yt(56.48, "представляете?", 0)]
    got = phrases.group(segs)
    assert [p["text"] for p in got] == ["Кто вы?", "Кажется, меня зовут Стронг Ландо.", "Нет, не совсем.",
                                        "Вы хоть представляете?"]
    assert [p["start"] for p in got] == [50.96, 51.696, 53.32, 54.599]      # each at the time of its first word
    assert all(a["end"] <= b["start"] for a, b in zip(got, got[1:]))


def test_words_youtube_spread_over_a_line_do_not_split_its_sentence():
    got = phrases.group([yt(12.559, "Где губернаторы?", 1.04), yt(31.279, "Вы их видели?", 0.24)])
    assert [p["text"] for p in got] == ["Где губернаторы?", "Вы их видели?"]


def test_inside_a_sentence_only_a_stop_of_two_seconds_cuts():
    segs = [yt(21.279, "Да, может,", 0.241), yt(24.72, "ищем кучку старых хренов, которые", 0.42),
            yt(26.48, "любят называть себя губернаторами?", 0.346),
            yt(34.32, "Здесь нет губернаторов, сэр,", 0.293), yt(37.12, "только я.", 0.32)]
    got = phrases.group(segs)
    assert [p["text"] for p in got] == ["Да, может,", "ищем кучку старых хренов, которые любят называть себя губернаторами?",
                                        "Здесь нет губернаторов, сэр, только я."]
    assert got[1]["start"] == 24.72      # he stopped for 2.6 s after "yeah maybe": the rest when he goes on


def test_the_original_said_while_a_sentence_of_the_translation_lasts():
    en = [line(50.96, 3.5, "who are you i reckon my name's strong", step=0.25), line(53.12, 3.3, "lando no not really", step=0.3)]
    items = [{"text": "Кто вы?", "start": 50.96, "end": 51.6}, {"text": "Кажется, меня зовут Стронг Ландо.", "start": 51.7, "end": 53.3},
             {"text": "Нет, не совсем.", "start": 53.32, "end": 54.6}]
    assert phrases.spoken(en, items) == ["who are you", "i reckon my name's strong lando", "no not really"]


# ---- 0.22: the lines the translator gets on route 3 (docs/spec/video-dub.md, «Маршрут 3: перевод по предложениям») --
def test_units_are_cleaned_lines_addressed_by_their_first_and_last_word():
    segs = [{"text": "where are the", "start": 1.0, "duration": 6.0,
             "words": [{"t": 1.2, "w": "where"}, {"t": 1.5, "w": " are"}, {"t": 1.7, "w": " the"}]},
            {"text": "[Music]", "start": 2.0, "duration": 3.0},
            {"text": "governors", "start": 2.1, "duration": 5.0}]            # one word: YouTube gives it no word times
    u = phrases.units(segs)
    assert [x["text"] for x in u] == ["where are the", "governors"]          # noise is not a line
    assert u[0]["start"] == 1.2 and 1.9 <= u[0]["end"] <= 2.1                # first word .. end of the last, not 7.0
    assert u[1]["start"] == 2.1 and u[1]["end"] == pytest.approx(2.1 + 9 / 15 + 0.15)   # by its word, not 7.1


def test_a_unit_never_ends_after_the_next_one_starts():
    segs = [{"text": "one two", "start": 0.0, "duration": 5.0}, {"text": "three", "start": 2.0, "duration": 5.0}]
    u = phrases.units(segs)
    assert u[0]["end"] == 2.0 and u[1]["end"] == 7.0


def test_a_long_line_is_cut_so_that_its_translation_can_be_said_with_time_by_length():
    # a sentence is never smaller than a line, and the voice cannot say over 300 characters: a line of 264 (real
    # manual captions have them) would have no answer the server takes
    segs = [{"text": " ".join(["word"] * 100), "start": 10.0, "duration": 20.0}]      # 499 characters
    u = phrases.units(segs)
    assert len(u) == 4 and all(len(x["text"]) <= 150 for x in u)
    assert u[0]["start"] == 10.0 and u[0]["end"] == pytest.approx(u[1]["start"]) and u[-1]["end"] == pytest.approx(30.0)
    assert " ".join(x["text"] for x in u) == segs[0]["text"]


def test_a_long_line_is_cut_after_a_sentence_end_else_after_a_comma():
    a, b = "First sentence of about seventy characters, going on and on to the end.", "Second one " + "x" * 80 + "."
    u = phrases.units([{"text": f"{a} {b}", "start": 0.0, "duration": 10.0}])
    assert [x["text"] for x in u] == [a, b]
    c = "no full stop here but a comma after enough words to pass a third of the limit, " + "then more words " * 6
    u = phrases.units([{"text": c.strip(), "start": 0.0, "duration": 10.0}])
    assert u[0]["text"].endswith("limit,") and all(len(x["text"]) <= 150 for x in u)


def test_a_long_line_of_chinese_is_cut_shorter_and_without_spaces():
    text = "这是一个很长的句子，" * 12                                    # 120 characters, no spaces
    u = phrases.units([{"text": text, "start": 0.0, "duration": 30.0}])
    assert all(len(x["text"]) <= 50 for x in u) and "".join(x["text"] for x in u) == text
    assert all(x["text"].endswith("，") for x in u)


def test_in_a_track_with_word_times_a_line_of_one_word_ends_with_its_word():
    # YouTube gives no word times to a line of one word; its time on screen would hide the silence after it
    segs = [{"text": "so what now", "start": 0.0, "duration": 6.0,
             "words": [{"t": 0.0, "w": "so"}, {"t": 0.3, "w": " what"}, {"t": 0.6, "w": " now"}]},
            {"text": "okay", "start": 1.0, "duration": 9.0},
            {"text": "let us go", "start": 8.0, "duration": 4.0,
             "words": [{"t": 8.0, "w": "let"}, {"t": 8.2, "w": " us"}, {"t": 8.4, "w": " go"}]}]
    u = phrases.units(segs)
    assert u[1]["text"] == "okay" and u[1]["end"] < 2.0
    assert phrases.silences(u)[2] >= 6.0


def test_silences_mark_the_lines_said_after_the_speaker_stopped():
    u = [{"text": "a", "start": 0.0, "end": 1.0}, {"text": "b", "start": 1.5, "end": 2.0},
         {"text": "c", "start": 4.0, "end": 5.0}]
    assert phrases.silences(u) == [0, 0, 2.0]


# ---- YouTube's translation as a draft for our translator (docs/spec/video-dub.md, 0.24) -------------------------
def test_a_line_of_youtubes_translation_goes_to_the_line_of_the_original_said_at_its_start():
    units = [{"text": "a", "start": 0.3, "end": 4.0}, {"text": "b", "start": 4.0, "end": 9.0},
             {"text": "c", "start": 9.0, "end": 12.0}, {"text": "d", "start": 12.0, "end": 15.0}]
    draft = [{"start": 0.3, "duration": 8.7, "text": "А и Б."},          # one line of the draft over two of ours
             {"start": 9.02, "duration": 2.0, "text": "В,"}, {"start": 10.5, "duration": 1.0, "text": "ещё В."},
             {"start": 12.0, "duration": 3.0, "text": "  "}]
    assert phrases.drafted(units, draft) == ["А и Б.", "", "В, ещё В.", ""]
    assert phrases.drafted(units, [{"start": 0.0, "duration": 1.0, "text": "Раньше первой."}])[0] == "Раньше первой."
    assert phrases.drafted(units, None) == ["", "", "", ""]


def test_the_speaker_change_mark_of_automatic_captions_is_not_said():
    assert phrases.clean(">> What's going on?") == "What's going on?"
    assert phrases.clean("Yes. >> We are trying. >>> Fine") == "Yes. We are trying. Fine"
    assert phrases.clean("5 > 3 and a -> b") == "5 > 3 and a -> b"                  # one sign alone is left as it is
    out = group([seg(">> Hello there.", 0.0, 1.0), seg(">>", 2.0, 1.0)])
    assert [p["text"] for p in out] == ["Hello there."]
