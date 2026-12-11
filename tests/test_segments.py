"""Version 6 (docs/spec/video-dub.md): the dub is voiced in independent segments, from the viewer's position.
A segment is the phrases starting in one 30 s span; its piece of track runs from its first phrase to the next
segment's first phrase, so a piece depends on its own phrases only and is final as soon as they are voiced."""
import shutil

import numpy as np
import pytest

import segments

SR = 100                          # samples per second: clips are easy to count


def clip(seconds, v=1.0):
    return np.full(int(round(seconds * SR)), v, dtype=np.float32)


def make(starts, ends, written):
    return segments.Track(starts, ends, SR, piece=30.0, gap=0.1, tail=1.0,
                          write=lambda k, a: written.__setitem__(k, a.copy()))


def test_segments_are_the_phrases_starting_in_each_span_and_pieces_run_from_phrase_to_phrase():
    t = make([1.0, 16.0, 31.0, 95.0], [5.0, 20.0, 35.0, 99.0], {})
    assert t.segs == [(0, 2), (2, 3), (3, 4)]           # 60-90 has no phrase: no segment
    assert t.edges == [0.0, 31.0, 95.0, 100.0]          # the first piece from 0, the last to the end + 1 s
    assert t.count == 3


def test_the_viewer_position_comes_first_then_ahead_then_what_was_skipped():
    t = make([1.0, 31.0, 61.0, 91.0, 121.0], [5.0, 35.0, 65.0, 95.0, 125.0], {})
    assert t.next(65.0) == 2
    t.voiced |= {2, 3, 4}
    assert t.next(65.0) == 0
    t.voiced |= {0, 1}
    assert t.next(65.0) is None
    t.voiced.clear()
    assert t.next(999.0) == 4 and t.next(0.0) == 0 and t.at(40.0) == 1


def test_voicing_out_of_order_gives_the_same_pieces():
    starts, ends = [1.0, 16.0, 31.0, 61.0], [5.0, 20.0, 35.0, 65.0]
    clips = {0: [clip(3), clip(3)], 1: [clip(4)], 2: [clip(2)]}
    a, b = {}, {}
    ta, tb = make(starts, ends, a), make(starts, ends, b)
    for s in (0, 1, 2):
        assert ta.put(s, clips[s]) == []
    for s in (2, 0, 1):
        assert tb.put(s, clips[s]) == []
    assert sorted(a) == sorted(b) == [0, 1, 2]
    for k in a:
        assert np.array_equal(a[k], b[k])
    assert len(a[0]) == 31 * SR and len(a[1]) == 30 * SR and len(a[2]) == 5 * SR


def test_a_piece_is_written_as_soon_as_its_own_segment_is_voiced():
    written = {}
    t = make([1.0, 31.0, 61.0], [5.0, 35.0, 65.0], written)
    t.put(1, [clip(3)])
    assert sorted(written) == [1] and t.ready == {1} and not t.complete()
    t.put(2, [clip(3)]); t.put(0, [clip(3)])
    assert sorted(written) == [0, 1, 2] and t.complete()
    assert written[0][int(1.5 * SR)] == 1.0 and written[0][int(0.5 * SR)] == 0.0


def test_a_segment_running_into_the_next_phrase_names_the_phrases_to_voice_again():
    t = make([20.0, 26.0, 31.0], [25.0, 30.0, 35.0], {})
    over = t.put(0, [clip(7), clip(8)])                 # 20-27, then pushed to 27.1-35.1: over 3 s past 31
    assert over == [0, 1]                               # the chain that pushed it: both are given their windows
    assert t.voiced == set()                            # nothing written yet
    assert t.put(0, [clip(5.9), clip(4.9)]) == []
    assert 0 in t.voiced


def test_a_segment_still_too_long_after_a_second_voicing_is_cut_3_s_past_the_next_phrase():
    written = {}
    t = make([20.0, 31.0], [25.0, 35.0], written)
    assert t.put(0, [clip(16)], force=True) == []
    assert len(written[0]) == 31 * SR and written[0][-1] == 1.0     # to the seam; the next 3 s wait in the hold
    assert t.cut == {0} and abs(t.holds[0] - 3.1) < 0.02


def test_the_phrases_voiced_so_far_are_listed_with_their_times():
    t = make([1.0, 16.0, 31.0], [5.0, 20.0, 35.0], {})
    t.put(1, [clip(2)])
    assert t.placed_list() == [(2, 31.0, 2.0)]


def test_a_phrase_placed_a_hair_before_its_piece_starts_is_mixed_at_the_start():
    # 0.15.1: placed times are rounded to 1 ms; one came out before its piece began and broke the job
    written = {}
    t = segments.Track([1.0, 31.0004], [5.0, 35.0], 24000, piece=30.0, gap=0.1, tail=1.0,
                       write=lambda k, a: written.__setitem__(k, a.copy()))
    t.put(1, [np.full(48000, 0.5, dtype=np.float32)])
    assert written[1][0] == 0.5 and written[1][47000] == 0.5


def test_a_segment_given_up_is_written_silent_and_counts_as_ready():
    # 0.15.1: the extension waits for ready pieces only; a piece never written would hold the video forever
    written = {}
    t = make([1.0, 31.0], [5.0, 35.0], written)
    t.skip(0)
    assert t.ready == {0} and 0 in t.voiced and len(written[0]) == 31 * SR and not written[0].any()


# ---- seams (docs/spec/video-dub.md, «Стыки», 0.17) -----------------------------------------------------------------
def test_a_piece_ends_at_the_longest_pause_near_the_30_s_mark():
    # phrase starts 1, 10, 24, 28, 33: before 24 a 4 s silence (ends 20), before 28 and 33 only 0.5 s
    t = make([1.0, 10.0, 24.0, 28.0, 33.0], [8.0, 20.0, 27.5, 32.5, 40.0], {})
    assert t.segs == [(0, 2), (2, 5)]
    assert t.edges[1] == 24.0


def test_with_no_phrase_near_the_mark_the_piece_ends_at_the_first_phrase_after_it():
    t = make([1.0, 16.0, 40.0], [5.0, 20.0, 45.0], {})
    assert t.segs == [(0, 2), (2, 3)] and t.edges[1] == 40.0


def test_a_phrase_voiced_again_is_given_95_percent_of_its_window():
    t = make([20.0, 31.0], [25.0, 35.0], {})
    assert abs(t.window(0) - (31.0 - 20.0 - 0.1) * 0.95) < 1e-9


def test_a_phrase_still_too_long_is_cut_in_the_pause_between_words_not_in_a_word():
    written = {}
    t = make([20.0, 31.0], [25.0, 35.0], written)
    holds = {}
    t.write_hold = lambda k, a: holds.__setitem__(k, a.copy())
    words = np.concatenate([clip(12.8), clip(0.3, 0.0), clip(2.4)])   # last word 33.1-35.5, past the 34 s limit
    assert t.put(0, [words], force=True) == []
    hold = holds[0]                                      # from the seam at 31 s
    assert hold[int(1.7 * SR)] == 1.0                    # what is before the pause is there
    assert not hold[int(2.15 * SR):].any()               # the last word is not begun: silent after the pause


def test_without_a_pause_near_the_end_it_is_cut_at_the_limit():
    holds = {}
    t = make([20.0, 31.0], [25.0, 35.0], {})
    t.write_hold = lambda k, a: holds.__setitem__(k, a.copy())
    assert t.put(0, [clip(16)], force=True) == []
    assert holds[0][int(2.9 * SR)] == 1.0 and not holds[0][int(3.0 * SR):].any()


def test_the_phrases_cut_short_are_named():
    t = make([20.0, 31.0], [25.0, 35.0], {})
    t.put(0, [clip(16)], force=True)
    assert t.cut == {0}


# a segment running over the next piece by up to 3 s keeps its words: the video waits for the tail at the seam
def held(starts, ends, written, holds):
    return segments.Track(starts, ends, SR, piece=30.0, gap=0.1, tail=1.0,
                          write=lambda k, a: written.__setitem__(k, a.copy()),
                          write_hold=lambda k, a: holds.__setitem__(k, a.copy()))


def test_a_tail_of_up_to_3_s_past_the_seam_is_kept_whole_and_the_video_waits_for_it():
    written, holds = {}, {}
    t = held([20.0, 31.0], [25.0, 35.0], written, holds)
    assert t.put(0, [clip(13.0)]) == []                 # 20 - 33: 2 s past 31, no voicing again
    assert len(written[0]) == 31 * SR and written[0][-1] == 1.0          # to the seam, not cut
    assert len(holds[0]) == round(2.1 * SR) and holds[0][int(1.9 * SR)] == 1.0 and holds[0][-1] == 0.0   # + gap
    assert t.holds == {0: 2.1} and t.cut == set()


def test_a_tail_of_more_than_3_s_is_voiced_again_then_kept_up_to_3_s_and_the_rest_cut():
    written, holds = {}, {}
    t = held([20.0, 31.0], [25.0, 35.0], written, holds)
    assert t.put(0, [clip(16.0)]) == [0]                # 5 s past: voiced again into its window
    assert t.put(0, [clip(15.0)], force=True) == []     # still 4 s past: 3 s kept, the rest cut
    assert abs(len(holds[0]) - 3.1 * SR) <= 1 and abs(t.holds[0] - 3.1) < 0.02 and t.cut == {0}


def test_the_last_piece_has_no_seam_to_wait_at():
    written, holds = {}, {}
    t = held([20.0], [25.0], written, holds)
    t.put(0, [clip(10.0)], force=True)
    assert holds == {} and t.holds == {}


# 0.18 («Предложение целиком»): a piece ends where a sentence does, and the parts of one sentence are voiced one after
# another, not each at its own caption time (a long caption cut in two left up to 20 s of silence inside a sentence)
def sentences(starts, ends, ends_sentence, written=None):
    return segments.Track(starts, ends, SR, piece=30.0, gap=0.1, tail=1.0, sentence_ends=ends_sentence,
                          write=lambda k, a: (written or {}).__setitem__(k, a.copy()))


def test_a_piece_ends_after_a_sentence_even_where_a_longer_pause_falls_inside_one():
    t = sentences([1.0, 26.0, 31.5], [22.0, 27.0, 33.0], [True, False, True])
    assert t.segs == [(0, 1), (1, 3)]                   # 4 s before phrase 1 ends a sentence; 4.5 s before 2 does not


def test_with_no_sentence_end_near_the_mark_the_piece_ends_at_the_next_one_within_a_piece():
    t = sentences([1.0, 25.0, 35.0, 50.0], [24.0, 34.0, 49.0, 55.0], [False, False, True, True])
    assert t.segs == [(0, 3), (3, 4)]


def test_without_sentence_marks_every_phrase_ends_one_as_before():
    t = make([1.0, 26.0, 31.5], [22.0, 27.0, 33.0], {})
    assert t.segs == [(0, 2), (2, 3)]


def test_a_phrase_without_a_full_stop_still_waits_for_its_caption():
    # 0.19.6: auto captions have no punctuation; once every phrase went right after the one before, up to 41 s early
    t = sentences([1.0, 15.0, 25.0], [10.0, 20.0, 28.0], [False, False, False])
    t.put(0, [clip(4.0), clip(2.0), clip(1.0)])
    assert t.placed_list() == [(0, 1.0, 4.0), (1, 15.0, 2.0), (2, 25.0, 1.0)]


def test_a_mark_with_no_sentence_end_after_it_within_a_piece_is_passed_to_the_next_mark():
    # 480: nothing ends a sentence from 472.5 to 510; 513.5 goes on the sentence of 475; 520 starts one
    t = sentences([1.0, 475.0, 513.5, 520.0, 530.0], [474.0, 513.0, 517.0, 528.0, 531.0], [True, False, True, True, True])
    assert all(not (t.starts[a] == 513.5) for a, _ in t.segs)
    assert 3 in [a for a, _ in t.segs]


def test_a_piece_without_any_sentence_end_still_ends_by_75_s():
    t = sentences([1.0, 40.0, 80.0, 120.0, 160.0], [39.0, 79.0, 119.0, 159.0, 170.0], [False, False, False, False, True])
    assert len(t.segs) > 1 and all(t.edges[i + 1] - t.edges[i] <= 80 for i in range(t.count))


# 0.19 («Целая дорожка»): the whole video voiced in order, laid out on one timeline and written as one track
def whole(starts, ends, ends_sentence=None):
    return segments.WholeTrack(starts, ends, SR, piece=30.0, gap=0.1, tail=1.0, sentence_ends=ends_sentence)


def test_the_whole_track_is_voiced_in_order_whatever_the_position():
    t = whole([1.0, 31.0, 61.0], [5.0, 35.0, 65.0])
    assert t.next(61.0) == 0
    t.put(0, [clip(2.0)])
    assert t.next(61.0) == 1


def test_a_phrase_running_past_a_piece_edge_pushes_the_next_piece_instead_of_being_cut():
    t = whole([20.0, 31.0, 40.0], [30.0, 39.0, 45.0])
    assert t.put(0, [clip(12.0)]) == []                 # 20-32: 1 s into phrase 1, under 3 s: kept whole
    assert t.put(1, [clip(2.0), clip(1.0)]) == []
    assert [(k, s) for k, s, _ in t.placed_list()] == [(0, 20.0), (1, 32.1), (2, 40.0)]
    assert t.holds == {} and t.cut == set()


def test_a_phrase_more_than_3_s_into_the_next_is_named_to_voice_again():
    t = whole([20.0, 31.0], [30.0, 35.0])
    assert t.put(0, [clip(15.0)]) == [0]                # 20-35: 4 s past 31


def test_the_whole_track_renders_every_phrase_at_its_place_on_one_timeline():
    t = whole([1.0, 31.0], [5.0, 35.0])
    t.put(0, [clip(2.0)]); t.put(1, [clip(3.0, 0.5)])
    a = t.render()
    assert len(a) == round(36.0 * SR)                    # to the end of speech plus the tail
    assert a[int(1.5 * SR)] == 1.0 and a[int(32 * SR)] == 0.5 and a[int(10 * SR)] == 0.0


def test_no_phrase_of_the_whole_track_starts_before_its_caption():
    starts = [12.6, 21.3, 34.3, 42.4, 53.1, 67.0]   # RGFtqhv4Hwg: auto captions, no full stop anywhere
    t = whole(starts, [s + 5.0 for s in starts], [False] * len(starts))
    i = t.next(0.0)
    t.put(i, [clip(1.3), clip(5.9), clip(3.2), clip(5.3), clip(6.0), clip(0.7)][slice(*t.segs[i])])
    got = [(k, p[0]) for k, p in enumerate(t.placed) if p]
    assert got
    for k, st in got:
        assert st >= starts[k] - 1e-9, (k, st, starts[k])


def test_a_segment_given_up_is_silent_in_the_whole_track():
    t = whole([1.0, 31.0], [5.0, 35.0])
    t.skip(0); t.put(1, [clip(3.0)])
    a = t.render()
    assert a[int(2 * SR)] == 0.0 and a[int(32 * SR)] == 1.0 and t.complete()


def test_the_silence_at_the_ends_of_a_clip_is_cut_off():
    sr = 1000
    clip = np.concatenate([np.zeros(200), np.ones(500) * 0.5, np.zeros(110)]).astype(np.float32)
    got = segments.trim(clip, sr)
    assert len(got) == 30 + 500 + 30                       # 0.03 s kept on each side
    assert len(segments.trim(np.zeros(100, dtype=np.float32), sr)) == 100


# 0.23: the voice speaks at its own pace; to keep time the finished recording is sped up, not the voice
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


@needs_ffmpeg
def test_a_recording_is_sped_up_without_changing_its_pitch():
    sr = 24000
    tone = (0.3 * np.sin(2 * np.pi * 220 * np.arange(sr * 3) / sr)).astype(np.float32)
    got = segments.faster(tone, sr, 1.5)
    assert got.dtype == np.float32 and abs(len(got) / sr - 2.0) < 0.1
    spectrum = np.abs(np.fft.rfft(got))
    assert abs(np.fft.rfftfreq(len(got), 1 / sr)[spectrum.argmax()] - 220) < 5


def test_a_recording_that_keeps_time_comes_back_as_it_is():
    tone = np.ones(2400, dtype=np.float32)
    assert segments.faster(tone, 24000, 1.0) is tone
    assert segments.faster(tone, 24000, 1.004) is tone           # a difference nobody hears is not worth a pass


# ---- the dub plays while it is made (docs/spec/video-dub.md, «Озвучка играет, пока делается», 0.25) -----------
def test_a_piece_is_final_once_its_segment_is_voiced_and_is_cut_from_the_one_timeline():
    t = whole([1.0, 31.0, 61.0], [5.0, 35.0, 65.0])
    assert t.edges == [0.0, 31.0, 61.0, 66.0] and t.final() == []
    t.put(0, [clip(2.0)])
    assert t.final() == [0]
    t.put(1, [clip(2.0)])
    t.skip(2)                                           # a segment given up still gives its piece (silence)
    assert t.final() == [0, 1, 2]
    whole_track = t.render()
    parts = [t.render(t.edges[k], t.edges[k + 1] if k + 1 < t.count else None) for k in range(t.count)]
    assert np.array_equal(np.concatenate(parts), whole_track)  # the pieces end to end are the whole track, sample for sample


def test_a_phrase_running_past_an_edge_is_heard_in_the_next_piece_and_the_last_piece_runs_to_the_end_of_the_voice():
    t = whole([20.0, 31.0, 40.0], [30.0, 39.0, 45.0])
    t.put(0, [clip(12.0)])                              # 20-32: runs 1 s into the next piece
    assert t.final() == [0]
    first = t.render(t.edges[0], t.edges[1])
    assert len(first) == int(round(t.edges[1] * SR)) and np.abs(first[int(20.5 * SR):]).max() > 0
    t.put(1, [clip(14.0), clip(2.0)], force=True)       # the voice ends past the last edge (the server forces)
    nxt = t.render(t.edges[1], None)
    assert np.abs(nxt[:int(0.9 * SR)]).max() > 0        # the end of phrase 0, in piece 1
    assert np.array_equal(np.concatenate([first, nxt]), t.render())
    assert len(nxt) / SR + t.edges[1] >= t.free - 0.01 and t.free > t.edges[-1]


def test_rendering_a_range_does_not_need_the_whole_video():
    t = whole([3000.0], [3005.0])
    t.put(0, [clip(2.0)])
    assert len(t.render(3000.0, 3002.0)) == int(round(3002.0 * SR)) - int(round(3000.0 * SR))


def test_a_dub_voiced_now_reports_its_pieces_and_one_loaded_ready_reports_the_whole_track():
    edges = [0.0, 31.0, 61.0, 66.0]
    assert segments.played(edges, [0, 1], "voicing", growing=True) == {
        "whole": False, "edges": edges, "ready": [0, 1], "holds": {}}
    assert segments.played(edges, [0, 1, 2], "ready", growing=True)["ready"] == [0, 1, 2]   # the viewer stays on pieces
    assert segments.played(edges, [0, 1, 2], "ready", growing=False) == {
        "whole": True, "edges": [0.0, 66.0], "ready": [0], "holds": {}}                 # 0.19: one file
    assert segments.played(edges, [], "voicing", growing=False)["ready"] == []
    assert segments.played([], [], "translating", growing=True)["edges"] == []        # nothing to play yet
