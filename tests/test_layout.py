"""Pre-rendered dubbing: length estimate, target duration and timeline layout (docs/spec/video-dub.md, v2)."""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import layout  # noqa: E402


def test_estimate_uses_speech_rate_per_language():
    assert round(layout.estimate("а" * 148, "ru"), 1) == 10.0         # 14.8 chars/s
    assert round(layout.estimate("x" * 152, "en"), 1) == 10.0         # 15.2 chars/s
    assert round(layout.estimate("字" * 56, "zh"), 1) == 10.0         # 5.6 chars/s


def test_target_duration_only_when_the_phrase_would_not_fit():
    short = {"start": 0.0, "end": 5.0, "text": "а" * 30}            # ~2 s in a 5 s window: own pace
    long_ = {"start": 5.0, "end": 9.0, "text": "а" * 120}           # ~8 s in a 4 s window: squeeze to 4 s
    nxt = {"start": 9.0, "end": 12.0, "text": "a"}
    assert layout.target_duration(short, nxt, "ru") is None
    assert layout.target_duration(long_, nxt, "ru") == 4.0
    # the last phrase may run a second past its caption end
    assert layout.target_duration({"start": 0.0, "end": 2.0, "text": "а" * 60}, None, "ru") == 3.0


def test_layout_starts_on_captions_and_never_overlaps():
    placed = layout.place([0.0, 3.0, 10.0], [2.5, 4.0, 1.0])
    assert placed == [0.0, 3.0, 10.0]                               # everything fits: on time
    placed = layout.place([0.0, 3.0, 5.0, 12.0], [4.0, 3.0, 2.0, 1.0])
    assert placed[1] == 4.0 and placed[2] == 7.0                    # pushed back, no overlap
    assert placed[3] == 12.0                                        # caught up in the pause before 12 s
    for (s, d), n in zip(zip(placed, [4.0, 3.0, 2.0, 1.0]), placed[1:]):
        assert s + d <= n + 1e-9


def test_layout_gap_between_pushed_phrases():
    placed = layout.place([0.0, 1.0], [2.0, 1.0], gap=0.15)
    assert placed == [0.0, 2.15]


def test_batches_group_phrases_of_similar_length_and_cover_every_phrase_once():
    lengths = [9.0, 1.0, 8.5, 1.2, 4.0, 4.2]
    got = layout.batches(lengths, 2)
    assert got == [[1, 3], [4, 5], [2, 0]]
    assert sorted(i for b in got for i in b) == list(range(6))


def test_a_phrase_never_starts_before_its_caption():
    # 0.19.6: the caption times are right; a short voice leaves silence, a long one delays the next phrase
    assert layout.place([0.0, 10.0, 20.0], [3.0, 2.0, 1.0], gap=0.1) == [0.0, 10.0, 20.0]
    assert layout.place([0.0, 2.0, 20.0], [3.0, 2.0, 1.0], gap=0.1) == [0.0, 3.1, 20.0]


def test_placing_goes_on_after_what_was_placed_before():
    assert layout.place([10.0, 20.0], [3.0, 1.0], gap=0.1, after=12.0) == [12.1, 20.0]


# 0.21: the voice is fitted to a run of speech, not to each phrase's distance from the next one
def test_short_sentences_said_in_one_breath_keep_their_own_pace_when_the_run_fits():
    # RGFtqhv4Hwg 0:51-0:58, YouTube's translation: four sentences back to back, then a pause to 58.64
    items = [{"text": "Кто вы?", "start": 50.96, "end": 51.68}, {"text": "Кажется, меня зовут Стронг Ландо.", "start": 51.70, "end": 53.32},
             {"text": "Нет, не совсем.", "start": 53.32, "end": 54.60}, {"text": "Вы хоть представляете?", "start": 54.60, "end": 57.56},
             {"text": "Вы парни?", "start": 58.64, "end": 59.44}]
    lengths = [layout.estimate(p["text"], "ru") for p in items]
    assert lengths[1] > 1.62                               # longer than the time to the next sentence's start
    assert layout.runs(items) == [(0, 3), (4, 4)]
    assert layout.targets(items, lengths) == [None] * 5


def test_a_run_too_long_for_its_time_is_sped_up_where_it_falls_behind():
    items = [{"text": "a", "start": 10.0, "end": 12.0}, {"text": "b", "start": 12.0, "end": 14.0},
             {"text": "c", "start": 20.0, "end": 21.0}]
    got = layout.targets(items, [6.0, 7.0, 0.5], gap=0.0)
    # "a" has 4 s until "b" may start (2 s behind its time): 1.5 times faster, the most; "b" follows it and is
    # sped up a little to end as the run does
    assert got == [4.0, 6.0, None]


def test_phrases_with_pauses_between_them_are_each_fitted_to_their_own_time():
    items = [{"text": "a", "start": 0.0, "end": 2.0}, {"text": "b", "start": 5.0, "end": 6.0}]
    assert layout.targets(items, [6.0, 1.0], gap=0.0) == [5.0, None]


def test_a_phrase_is_sped_up_1_5_times_at_most_and_then_runs_late():
    items = [{"text": "a", "start": 0.0, "end": 1.0}, {"text": "b", "start": 1.0, "end": 2.0}, {"text": "c", "start": 9.0, "end": 10.0}]
    got = layout.targets(items, [6.5, 1.0, 1.0], gap=0.0)
    assert got[0] == 4.33                                  # 3 s were there for it; 1.5 times faster is the most
    assert got[1] is None and got[2] is None               # "b" follows it late and still ends before the pause is over


def test_a_clip_too_short_to_hold_its_text_was_not_spoken():
    # real clips of RGFtqhv4Hwg, 2026-12-08: "Конечно, нет." 0.0 s, "Гоблины вымерли." 0.35 s; "Кто вы?" 0.7 s is fine
    assert not layout.heard("Конечно, нет.", 0.0, "ru")
    assert not layout.heard("Гоблины вымерли.", 0.35, "ru")
    assert not layout.heard("Гоблины вымерли.", 0.45, "ru")          # the same sentence on another run: still clipped
    assert layout.heard("Гоблины вымерли.", 0.9, "ru")
    assert layout.heard("Кто вы?", 0.7, "ru")
    assert layout.heard("Кажется, меня зовут Стронг Ландо.", 2.5, "ru")
    assert layout.heard("...", 0.0, "ru")                  # nothing to say


def test_inside_a_run_the_voice_is_never_more_than_two_seconds_behind():
    # BejKoeQVWxo, manual captions: long blocks back to back are one run of speech for 14 minutes; fitted only as a
    # whole, the voice fell 7.2 s behind the speaker in the middle (2026-12-08)
    items = [{"text": "a", "start": 0.0, "end": 10.0}, {"text": "b", "start": 10.0, "end": 20.0},
             {"text": "c", "start": 20.0, "end": 30.0}, {"text": "d", "start": 40.0, "end": 41.0}]
    assert layout.targets(items, [14.0, 6.0, 6.0, 1.0], gap=0.0) == [12.0, None, None, None]
    assert layout.targets(items, [11.5, 6.0, 6.0, 1.0], gap=0.0) == [None, None, None, None]   # 1.5 s behind: let be


# ---- 0.22.1: does a translation fit the time of the speech? (docs/spec/video-dub.md, «Перевод YouTube не помещается»)
def speech(n, seconds, pause=0.0):
    """n phrases said back to back, `seconds` each; after each one `pause` of silence."""
    return [{"start": k * (seconds + pause), "end": k * (seconds + pause) + seconds} for k in range(n)]


def test_a_translation_said_in_the_time_of_the_speech_is_not_behind():
    items = speech(40, 4.0)
    assert layout.behind(items, [4.0] * 40) == 0
    assert layout.behind(items, [5.0] * 40) == 0                 # 1.25 times too long: sped up, it keeps time


def test_a_translation_much_longer_than_fast_speech_without_pauses_is_behind():
    items = speech(40, 4.0)
    share = layout.behind(items, [7.0] * 40)                     # 1.75 times too long: 1.5 is the most it is sped up
    assert share > layout.BEHIND                                 # every phrase 0.7 s later than the one before
    assert layout.behind(speech(40, 4.0, pause=3.0), [7.0] * 40) == 0     # the pauses take the delay


# 0.23 («Ускоряется запись, а не голос; длинные числа словами»)
def test_digits_count_as_the_words_they_are_said_with():
    # "1957" is four characters and about thirty letters aloud; a phrase with numbers was given too little time
    assert layout.estimate("1957", "ru") == 28 / 14.8            # a digit said: 7 letters in Russian
    assert layout.estimate("1000", "ru") == 10 / 14.8            # a zero adds little: "тысяча"
    assert layout.estimate("В 1957 году", "ru") > layout.estimate("В году", "ru") + 1.5
    assert layout.estimate("in 1957", "en") == (3 + 20) / 15.2
    assert layout.estimate("字" * 5 + "25", "zh") == (5 + 4) / 5.6


def test_the_recording_is_sped_up_once_and_1_5_times_at_most():
    items = speech(40, 4.0)
    got = layout.speedups(items, [8.0] * 40)                     # twice too long for its time
    assert max(got) <= layout.SQUEEZE + 0.01 and min(got[5:]) >= layout.SQUEEZE - 0.01
    assert layout.speedups(items, [3.0] * 40) == [1.0] * 40      # it fits: the voice's own pace
    got = layout.speedups(items, [5.0] * 40)                     # 1.25 times too long: sped up as much as it takes
    assert all(1.0 < k <= 1.3 for k in got[5:-1])
    assert got[0] > 1.2                 # from the first phrase on: allowed 2 s first, the voice stayed 2 s late throughout


def test_split_uneven_gpu_batch_only_when_it_saves_padding():
    assert layout.batches([1, 6, 1, 6, 1, 6, 1, 6], 8, split=True) == [[0, 2, 4, 6], [1, 3, 5, 7]]
    assert layout.batches([1]*8, 8, split=True) == [list(range(8))]
    assert layout.batches([.2]*4 + [.9]*4, 8, split=True) == [list(range(8))]


def test_piece_retiming_is_identical_to_full_timeline():
    import random
    rng = random.Random(55)
    items = [{"start": i*2, "end": i*2 + rng.choice([1.0, 1.9, 2.05])} for i in range(110)]
    lengths = [rng.choice([0, 1, 2, 4, 10]) for _ in items]
    full = layout.speedups(items, lengths)
    for start in range(len(items)):
        for end in (start+1, min(start+9, len(items)), len(items)):
            assert layout.piece_speedups(items, lengths, start, end) == full[start:end]
