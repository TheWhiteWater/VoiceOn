"""Speech recognition for videos without captions (docs/spec/video-dub.md, version 3). Returns the same shape as
TubeBridge: {"segments": [{text, start, duration}], "language", "is_generated"}.

  1. The audio track alone, with yt-dlp, into cache/audio/ (seconds; the video is never played or downloaded).
  2. A voice activity detector (Silero VAD from faster-whisper, CPU, seconds) finds speech; speech is joined into
     windows of up to 30 s that are cut only in silence, so no word is split.
  3. Whisper large-v3 recognises the windows in batches: on the graphics card through the voice worker (main mode),
     or with faster-whisper on the CPU, on every core the process may use (fallback for machines without a card).

Finished transcripts are kept in cache/asr/: recognition is done once per video.
"""
import bisect, json, logging, os, pathlib, subprocess, threading, time

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
AUDIO = HERE / "cache" / "audio"
DONE = HERE / "cache" / "asr"
MODEL = os.environ.get("VOICEON_ASR_MODEL", "large-v3")
SR = 16000
LIMIT = 30.0                       # seconds: Whisper's window
# windows per call to the card: with beam search of 5 (the worker's default) a batch of 4 peaks at 8.3 GB and takes
# 113 s for 13.5 min of Chinese; greedy decoding in batches of 16 takes 16 s, 98.4% the same text (2026-12-06)
GPU_BATCH = int(os.environ.get("VOICEON_ASR_BATCH", "4"))
CPU_BATCH = 8
log = logging.getLogger("asr")
_model, _lock = None, threading.Lock()


def threads():
    """Every core this process may run on (not a fixed half): recognition on the CPU is the slow part of a dub."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:
        return os.cpu_count() or 4


def audio_of(video):
    """The video's audio track as a local file (downloaded once)."""
    AUDIO.mkdir(parents=True, exist_ok=True)
    for f in AUDIO.glob(f"{video}.*"):
        if f.suffix not in (".part", ".f32"):
            return f
    import yt_dlp
    opts = {"format": "bestaudio/best", "outtmpl": str(AUDIO / f"{video}.%(ext)s"), "quiet": True,
            "no_warnings": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(f"https://www.youtube.com/watch?v={video}", download=True)
        return pathlib.Path(y.prepare_filename(info))


def pcm16k(path):
    """16 kHz mono float32 through ffmpeg (faster-whisper's own decoder breaks on newer PyAV)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def speech(pcm):
    """Speech regions in samples: [{"start", "end"}], none longer than LIMIT."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return get_speech_timestamps(pcm, VadOptions(max_speech_duration_s=LIMIT, min_silence_duration_ms=160))


def windows(regions, sr=SR, limit=LIMIT):
    """Speech regions joined into windows (start, end) in seconds of at most `limit`, each a continuous piece of the
    audio that begins and ends in silence. Silence between windows is left out."""
    out = []
    for r in regions:
        s, e = r["start"] / sr, r["end"] / sr
        if out and e - out[-1][0] <= limit:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return [(round(s, 3), round(e, 3)) for s, e in out]


def place(per_window, wins):
    """Segments recognised in each window ([{text, start, end}], seconds from the window's start) -> TubeBridge
    segments in video time, empty ones left out, ends kept inside their window."""
    out = []
    for segs, (ws, we) in zip(per_window, wins):
        for s in segs:
            text = s["text"].strip()
            if not text:
                continue
            start = min(ws + max(0.0, s["start"]), we)
            end = min(ws + max(s["end"], s["start"]), we)
            out.append({"text": text, "start": round(start, 3), "duration": round(max(0.0, end - start), 3)})
    return out


def model():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel(MODEL, device="cpu", compute_type="int8", cpu_threads=threads())
        return _model


def cpu_windows(pcm, wins, lang, progress=None):
    """([[{text, start, end}] per window], language): faster-whisper on the CPU, the same windows, in batches."""
    from faster_whisper import BatchedInferencePipeline
    per, starts = [[] for _ in wins], [s for s, _ in wins]
    segs, info = BatchedInferencePipeline(model()).transcribe(
        pcm, language=lang, batch_size=CPU_BATCH, beam_size=5, without_timestamps=False,
        clip_timestamps=[{"start": s, "end": e} for s, e in wins])
    for seg in segs:                                   # segments come in video time: back into their windows
        k = max(0, bisect.bisect_right(starts, seg.start + 1e-3) - 1)
        per[k].append({"text": seg.text, "start": seg.start - starts[k], "end": seg.end - starts[k]})
        if progress:
            progress(k + 1, len(wins))
    return per, info.language


def cached(video, lang=None):
    return (DONE / f"{video}.{lang or 'auto'}.{MODEL}.json").is_file()


def recognised(video):
    """True when this video was already recognised: it had no captions, YouTube need not be asked again."""
    return any(DONE.glob(f"{video}.*.json"))


def transcribe(video, lang=None, progress=None, gpu=None):
    """Captions made by Whisper. progress(windows_done, windows_total) is called as batches finish.
    gpu(path, wins, lang) -> ([[{text, start, end}] per window], language) recognises on the graphics card; without
    it, or if it fails, the CPU does the work."""
    saved = DONE / f"{video}.{lang or 'auto'}.{MODEL}.json"
    if saved.exists():
        return json.loads(saved.read_text())
    t0 = time.time()
    pcm = pcm16k(audio_of(video))
    wins = windows(speech(pcm))
    if not wins:
        raise RuntimeError("no speech found")
    log.info("%s: %.0f s of audio, %d windows of speech, %.1f s to fetch it and find speech", video, len(pcm) / SR,
             len(wins), time.time() - t0)
    device, per, language = "cpu", None, lang
    if gpu is not None:
        raw = AUDIO / f"{video}.16k.f32"
        try:
            pcm.tofile(raw)
            per = []
            for a in range(0, len(wins), GPU_BATCH):
                got, language = gpu(str(raw), wins[a:a + GPU_BATCH], language)
                per += got
                if progress:
                    progress(len(per), len(wins))
            device = "gpu"
        except Exception as e:                         # the card is missing, busy or out of memory: the CPU still works
            log.warning("recognition on the graphics card failed (%s): CPU", str(e)[:200])
            per, language = None, lang
        finally:
            raw.unlink(missing_ok=True)
    if per is None:
        per, language = cpu_windows(pcm, wins, lang, progress)
    res = {"segments": place(per, wins), "language": language or "und", "is_generated": True,
           "asr": f"whisper-{MODEL}-{device}", "asr_seconds": round(time.time() - t0, 1),
           "audio_seconds": round(len(pcm) / SR, 1)}
    log.info("%s: recognised on the %s in %.0f s", video, device, res["asr_seconds"])
    DONE.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(res, ensure_ascii=False))
    return res
