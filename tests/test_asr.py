import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import asr  # noqa: E402


def test_windows_join_speech_up_to_the_limit_and_cut_only_in_silence():
    sr = 16000
    regions = [{"start": 0, "end": 10 * sr}, {"start": 12 * sr, "end": 25 * sr},     # 0-25 s fits one window
               {"start": 26 * sr, "end": 40 * sr},                                    # would make it 40 s: new window
               {"start": 100 * sr, "end": 110 * sr}]
    assert asr.windows(regions, sr=sr, limit=30) == [(0.0, 25.0), (26.0, 40.0), (100.0, 110.0)]


def test_no_speech_no_windows():
    assert asr.windows([], sr=16000) == []


def test_window_segments_are_moved_to_video_time():
    segs = asr.place([[{"text": " Hello", "start": 0.5, "end": 2.0}, {"text": "", "start": 2, "end": 3}],
                      [{"text": "World ", "start": 1.0, "end": 31.0}]], [(10.0, 20.0), (40.0, 50.0)])
    assert segs == [{"text": "Hello", "start": 10.5, "duration": 1.5},
                    {"text": "World", "start": 41.0, "duration": 9.0}]               # clamped to its window
