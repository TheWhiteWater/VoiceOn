"""Render one video dub, resume partial work and encode or recover its audio track."""
import hashlib
import json
import logging
import caption_language
import shutil
import subprocess
import threading
import time

import numpy as np
import soundfile as sf

import asr
from . import models
import configfile
import dubcache
import dubroute
import layout
import phrases
import segments
import translate
from . import ROOT, captions, duration, phrases_audio, speech
from .diagnostics import log_error

log = logging.getLogger("voiceon")


DUBS = ROOT / "cache" / "dubs"
PIECE = 30.0                       # seconds per piece of the dub track (version 5)
WHOLE = True                       # 0.19 («Целая дорожка»): voiced whole, then played as one track (no pieces, seams)
GROWING = True                     # 0.25: played while it is made, in pieces cut from the one timeline (False: as 0.19)
TRACK = "track.webm"               # the whole track in the dub's folder: Opus, mono

AGENT_WAIT = 4 * 3600              # an agent may take its time; the job waits this long for the translation


IDLE = 30.0                        # 0.28: a dub nobody asked about this long stops (spec «Работа останавливается»)


def spoken_turns(units, said):
    """One clip per reply. A merged caption has no inner timecodes or source attribution."""
    items, texts = [], []
    for sentence in said:
        a, b = sentence["a"], sentence["b"]
        original = " ".join(u["text"] for u in units[a:b+1])
        replies = sentence.get("replies") or [sentence["text"]]
        start, end = units[a]["start"], units[b]["end"]
        total = sum(map(len, replies))
        offset = 0
        t = start
        for i, reply in enumerate(replies):
            offset += len(reply)
            until = end if offset == total else start + (end-start)*offset/total
            # Keep the original exactly once, without inventing word-level alignments.
            items.append({"text": original if not i else "", "start": t, "end": until})
            texts.append(reply)
            t = until
    return items, texts


class Stopped(Exception):
    """The dub is not wanted any more (0.28): it stops between pieces; what is done stays in the job."""


class DubJob:
    def __init__(self, video, lang, source, voice, translator="api", page=None, retry=False, youtube_translate=True):
        self.video, self.lang, self.source, self.voice, self.translator = video, lang, source, voice, translator
        self.personal = False
        self.translation_error = False
        self.translation_reason = ""
        self.chatgpt_error = False
        self.chatgpt_reason = ""
        self.youtube_translate = youtube_translate
        self.page = page                   # captions from the YouTube page (phrases.from_page), or None
        self.lines, self.agent, self.agent_done = [], [], threading.Event()
        # "clone": every phrase cloned from one reference (before, the speaker changed); "segments": the track in
        # independent pieces voiced from the viewer's position (version 6). Dubs made before are made again.
        identity = f"{video}\0{lang}\0{source}\0{voice}\0clone\0segments"
        if not youtube_translate and source != "whisper" and translator != "chrome":
            identity += "\0no-yt-translation"
        if translator == "chrome":
            identity += "\0chrome"  # keep legacy cache keys intact, never replay a cloud translation as local
        # Snapshot once. An in-flight dub and its recovery files must keep the same synthesis mode.
        self.dub_steps = (configfile.dub_steps(translate.CONFIG)
                          if lang in ("ru", "en") and voice.startswith(speech.OMNI) else 32)
        if self.dub_steps != 32:
            identity += "\0auto-v1" if self.dub_steps == "auto" else f"\0omni{self.dub_steps}"
        self.key = hashlib.sha1(identity.encode()).hexdigest()[:16]
        self.dir = DUBS / self.key
        self.state, self.done, self.total, self.error, self.started = "queued", 0, 0, "", time.time()
        self.captions, self.builder, self.texts, self.items, self.originals = None, None, [], [], []
        self.route = None                  # where the text came from: captions, youtube, translator (dubroute.choose)
        self.out_lang, self.out_voice = lang, voice
        self.edges, self.ready, self.pos = [], set(), 0.0   # version 6: pieces and which are ready
        self.missing = set()  # phrase indices, distinct from playback pieces
        self.skipped = []                  # playback intervals with no usable voice
        self.voice_failure = ""
        self.raw_clips = {}                # freed when the job finishes, including after partial success
        self.holds = {}                    # piece -> seconds the video waits at its end for the voice (0.17, «Стыки»)
        self.voice_cost = None  # wall seconds per second of published track
        self.waiting_model = None
        self.incomplete = False
        self.growing = False               # 0.25: voiced by this server run, played in pieces as they are made
        self.seen, self.cancelled = time.time(), False   # 0.28: last asked about; cancelled by the extension
        self.own, self.speed = {}, {}      # 0.23: phrase -> seconds at the voice's own pace; times its recording is sped up
        m = dubcache.read_manifest(self.dir)
        if m and not (retry and m.get("state") == "partial"):
            why = dubcache.broken(m)                   # 0.21: such a dub is not played, it is made again
            if why:
                log.info("dub %s of %s is made again: %s", self.key, video, why)
            if not why and m.get("edges") and ((self.dir / TRACK).exists() or
                                   all((self.dir / "pieces" / f"{k}.mp4").exists() for k in range(len(m["edges"]) - 1))):
                self.state, self.edges = ("partial" if m.get("state") == "partial" else "ready"), m["edges"]
                self.holds = {int(k): v for k, v in (m.get("holds") or {}).items()}
                self.ready = set(range(len(self.edges) - 1))
                self.done, self.total = len(m["phrases"]), m.get("total", len(m["phrases"]))
                self.captions = m.get("captions")
                if self.state == "partial":
                    self.voice_failure = "partial"
                    self.skipped = m["skipped"]
                    self.missing = set(m.get("missing_phrases", []))
                    self.error = m.get("error", "")

    def status(self):
        eta = None
        if self.state == "voicing" and self.done:
            eta = round((time.time() - self.voicing_t0) / self.done * (self.total - self.done))
        playable = self.ready if self.state == "partial" else self.ready.difference(self.skipped)
        st = {"job": self.key, "state": self.state, "done": self.done, "total": self.total, "eta_s": eta,
              "error": self.error, "translation_error": self.translation_error, "translation_reason": self.translation_reason, "chatgpt_error": self.chatgpt_error, "chatgpt_reason": self.chatgpt_reason, "captions": self.captions, "video": self.video, "lang": self.lang, "voice": self.voice,
              # version 6: piece k of the track runs from edges[k] to edges[k+1] (seconds of video); `ready` are the
              # pieces made so far, in any order (the viewer's position first)
              "edges": self.edges, "ready": sorted(playable),
              # 0.17: at the end of piece k the video waits holds[k] seconds while the voice finishes (piece?hold=1)
              "holds": {str(k): v for k, v in sorted(self.holds.items()) if k in self.ready}}
        if WHOLE:                          # 0.19: one track (GET /dub/track); 0.25: pieces while it is made (segments.played)
            playback_state = "ready" if self.state == "partial" else self.state
            st.update(segments.played(self.edges, playable, playback_state, self.growing))
        waiting = self.waiting_model
        if waiting and (percent := models.progress(waiting)) is not None:
            st["download"] = {"name": waiting, "percent": percent}
        if self.growing and self.voice_cost:
            st["voice_cost"] = self.voice_cost
        if self.voice_failure:
            st.update(voice_failure=self.voice_failure, skipped=list(self.skipped), missing_phrases=sorted(self.missing))
            if self.state == "partial" and st.get("whole"):
                st["voice_edges"] = self.edges  # the original video stays audible in the missing intervals
        if self.state == "awaiting_translation":
            st["translation"] = {"lines": len(self.lines), "received": sum(t is not None for t in self.agent)}
            if self.translator == "chrome":
                st["translation"].update(provider="chrome", source=self.captions["language"], target=self.lang)
        return st

    def wait_for_model(self, name):
        self.waiting_model = name
        try:
            models.ensure(name, self.check_stop)
        finally:
            self.waiting_model = None

    def check_stop(self):
        """0.28: raises Stopped when the dub is not wanted any more: the extension cancelled it, or nobody asked about
        it for IDLE seconds (a browser that crashed, a computer asleep)."""
        if self.cancelled:
            raise Stopped("cancelled")
        if time.time() - self.seen > IDLE:
            raise Stopped(f"nobody asked for {IDLE:.0f} s")

    def run(self):
        # The dub pipeline, step by step (docs/how-dub-works.md): 1 captions -> 2 route and phrases -> 3 translation
        # (route 3 only, by whole sentences) -> 4 voice -> 5 layout -> 6 one track.
        try:
            if self.builder is None:      # 0.28: a dub stopped after its translation goes on with its voice
                self.state = "captions"
                if self.voice.startswith(speech.qwen_uk.PREFIX) and not speech.qwen_uk.weights():
                    self.wait_for_model("qwen")
                tb = self.page if self.source != "whisper" else None   # YouTube gives captions to the page, not to us
                # a caption track the user picked is taken even if the video was recognised before; "auto" asks YouTube
                # only for videos not recognised yet (it had no captions then)
                if tb is None and self.source != "whisper" and (self.source or not asr.recognised(self.video)):
                    try:
                        try:
                            tb = captions.tubebridge(self.video, self.source or self.lang)
                        except RuntimeError as e:
                            if "Throttled" in str(e) or "Blocked" in str(e):   # asking again would wait another 90 s
                                raise
                            tb = captions.tubebridge(self.video, None)
                    except Exception as e:                 # no captions at all (common for Chinese videos)
                        log.info("no captions for %s (%s): speech recognition", self.video, str(e)[:120])
                if tb is None:
                    self.state = "listening"
                    def heard(done, total):
                        self.done, self.total = int(done), int(total)
                    gpu = None
                    if not asr.cached(self.video) and speech.asr_device(self.wait_for_model) == "gpu":
                        gpu = speech.worker_asr
                    tb = asr.transcribe(self.video, progress=heard, gpu=gpu)
                    self.done = self.total = 0
                # 2. the route (docs/spec/video-dub.md, «Маршруты»): captions in the language to hear as they are; else
                # YouTube's own translation with its own times; else the original's phrases for our translator
                label = tb["language"]
                real, by = caption_language.identify(tb)
                if by:
                    log.info("dub %s %s: captions labelled %s are %s (by %s)", self.video, self.lang, label, real, by)
                    tb = {**tb, "language": real}
                if self.translator == "chrome" or not self.youtube_translate:
                    tb = {**tb, "draft": None}
                plan = dubroute.choose(tb, self.lang)
                items, originals, self.route = plan["items"], plan["originals"], plan["route"]
                src_lang = tb["language"].split("-")[0]
                self.captions = {"language": tb["language"], "auto": tb["is_generated"], "route": self.route,
                                 **({"asr": tb["asr"]} if "asr" in tb else {}),
                                 **({"label": label, "language_by": by} if by else {})}
                if self.voice.startswith(speech.qwen_uk.PREFIX):
                    lang, voice = self.lang, self.voice
                else:
                    lang, voice = speech.effective(self.lang, self.voice)
                self.out_lang, self.out_voice = lang, voice
                n, self.items, self.originals = len(items), items, originals
                self.texts, budgets = plan["texts"] or [None] * n, None
                log.info("dub %s %s: route %s, %d phrases", self.video, self.lang, self.route, n)
                provider = translate.settings()
                if provider["kind"] == "chatgpt":
                    provider = dict(provider, _personal=self.personal and self.translator == "api")
                def by_sentences(drafts=None):
                    self.state = "translating"
                    units = plan["units"]
                    if provider.get("managed"):
                        self.wait_for_model("gemma")
                    said = translate.sentences_cached(
                        units, self.video, src_lang, self.lang, captions.TRANSLATIONS,
                        drafts=drafts, provider=provider, check_stop=self.check_stop)
                    # Retain the source for playback from cache without copying the endpoint or credentials.
                    self.captions["provider"] = provider["kind"]
                    if provider["kind"] in ("local", "openai", "claude", "chatgpt") and provider.get("model"):
                        self.captions["model"] = provider["model"][:80]
                    got, replies = spoken_turns(units, said)
                    log.info("dub %s %s: %d lines translated as %d sentences by %s", self.video, self.lang, len(units),
                             len(got), provider["kind"])
                    return got, replies

                if dubroute.falls_behind(plan) and self.translator != "agent":
                    # 0.22.1: YouTube's translation is too long for this speech: the voice would run late. Our
                    # translator is told the time of every line and says it shorter. If it fails, YouTube's
                    # translation is still a translation: it is voiced, late as it is.
                    log.info("dub %s %s: YouTube's translation would leave %d%% of the phrases late, our translator "
                             "is asked", self.video, self.lang, round(100 * plan["behind"]))
                    self.captions["youtube_behind"] = round(plan["behind"], 2)
                    try:
                        items, self.texts = by_sentences()
                        originals, self.route = [p["text"] for p in items], "translator"
                        self.captions["route"] = self.route
                        n, self.items, self.originals = len(items), items, originals
                    except Stopped:
                        raise
                    except Exception as e:                 # noqa: BLE001
                        if self.builder is not None or isinstance(e, translate.Untranslated):
                            raise
                        log.warning("dub %s %s: our translator failed (%s), YouTube's translation is voiced",
                                    self.video, self.lang, str(e)[:200])
                        self.captions["translator_failed"] = f"{type(e).__name__}: {e}"[:200]
                elif dubroute.drafts(plan, dubroute.translator(self.translator, provider["kind"])):
                    # 0.24: YouTube translates line by line, a sentence over two lines is broken in it. Our translator
                    # gets the original's lines with that translation as a draft and gives whole sentences. If it
                    # fails, YouTube's translation is voiced as before.
                    try:
                        items, self.texts = by_sentences(dubroute.drafts(plan, provider["kind"]))
                        originals, self.route = [p["text"] for p in items], "translator"
                        self.captions["route"], self.captions["youtube_draft"] = self.route, True
                        n, self.items, self.originals = len(items), items, originals
                    except Stopped:
                        raise
                    except Exception as e:                 # noqa: BLE001
                        if self.builder is not None or isinstance(e, translate.Untranslated):
                            raise
                        log.warning("dub %s %s: our translator failed (%s), YouTube's translation is voiced",
                                    self.video, self.lang, str(e)[:200])
                        self.captions["translator_failed"] = f"{type(e).__name__}: {e}"[:200]
                elif plan["texts"] is None and self.translator not in ("agent", "chrome"):   # 3. only now a translator is needed
                    items, self.texts = by_sentences()     # a translator that fails (Untranslated) fails the dub here
                    originals = [p["text"] for p in items]
                    n, self.items, self.originals = len(items), items, originals
                elif plan["texts"] is None:
                    # phrase i -> translation i, matched by number, not by meaning (docs/how-dub-works.md)
                    budgets = [max(8, int(layout.window(p, items[i + 1] if i + 1 < len(items) else None)
                                          * layout.RATE.get(self.lang, 14) * layout.SLACK)) for i, p in enumerate(items)]
                    # An MCP client or the browser returns these numbered phrases.
                    self.lines = [{"i": i, "start": round(p["start"], 2), "text": p["text"], "max": b}
                                  for i, (p, b) in enumerate(zip(items, budgets))]
                    self.agent = [None] * len(items)
                    if not self.lines:
                        raise RuntimeError("no caption text to translate")
                    self.agent_done.clear()
                    self.state = "awaiting_translation"
                    if self.translator == "chrome":
                        while not self.agent_done.wait(0.25):
                            self.check_stop()  # closing the tab must release the sole render worker
                        self.check_stop()
                    elif not self.agent_done.wait(AGENT_WAIT):
                        raise TimeoutError("no translation from the agent")
                    self.texts = list(self.agent)      # all there: agent_done is set when no line is missing
                if caption_language.mismatch(self.texts, self.lang):
                    raise translate.Untranslated("wrong_language")
                sr = 24000 if speech.video_voice(voice) else speech.SR
                if self.builder is None:
                    (self.dir / "pieces").mkdir(parents=True, exist_ok=True)
                    self.builder = (segments.WholeTrack if WHOLE else segments.Track)([p["start"] for p in items], [p["end"] for p in items], sr, piece=PIECE,
                                                  gap=0.1, tail=0.5, write=self.write_piece, write_hold=self.write_hold,
                                                  # 0.18: pieces end after a sentence, its parts voiced one after another
                                                  sentence_ends=[bool(phrases.SENTENCE_END.search(p["text"].rstrip()))
                                                                 for p in items])
                    self.edges = [round(e, 3) for e in self.builder.edges]
                    self.lengths = [duration.estimate(t, lang, voice) if self.dub_steps == "auto" else layout.estimate(t, lang)
                                    for t in self.texts]
                    self.done, self.total, self.voicing_t0 = 0, n, time.time()
                    self.growing = WHOLE and GROWING
                    self.last_piece_at = time.monotonic()
                self.check_stop()          # translated: not voiced if nobody wants it any more
            lang, voice, n, sr = self.out_lang, self.out_voice, len(self.items), self.builder.sr
            self.state = "voicing"
            self.render_available()
            if not self.done:
                self.voice_failure = "error"
                raise RuntimeError("Could not voice any of the phrases")
            self.state = "mixing"
            if self.skipped:
                self.save_recovery(sr)
                self.error = f"Voiced {self.done} of {self.total} phrases"
            if WHOLE:
                self.write_track(self.builder.render())
            final_state = "partial" if self.skipped else "ready"
            manifest = {**self.manifest(), "state": final_state, "total": self.total, "edges": self.edges,
                        "missing_phrases": sorted(self.missing),
                        "skipped": self.skipped, "error": self.error, "holds": {str(k): v for k, v in sorted(self.holds.items())},
                        **({"pieces": "timeline"} if self.growing else {})}
            tmp = self.dir / "manifest.part.json"
            tmp.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.dir / "manifest.json")
            if final_state == "ready":
                shutil.rmtree(self.dir / "recovery", ignore_errors=True)
            self.voice_failure = "partial" if self.skipped else ""
            self.state = final_state
            log.info("dub %s %s %s: %d/%d phrases voiced in %.0fs", final_state, self.video, lang,
                     self.done, self.total, time.time() - self.started)
            if self.state == "ready":
                threading.Thread(target=captions.remember_video, args=(self.video,), daemon=True).start()
        except Stopped as e:
            self.state = "stopped"
            log.info("dub %s %s stopped (%s): %d of %d phrases voiced", self.video, self.lang, e, self.done, self.total)
        except Exception as e:
            self.translation_error = isinstance(e, translate.Untranslated)
            self.chatgpt_error = (locals().get("provider") or {}).get("kind") == "chatgpt" and isinstance(e, translate.Untranslated)
            if self.translation_error and str(e) in {
                    "local_unreachable", "api_unreachable", "api_auth", "rate", "timeout", "api_http",
                    "invalid_script", "wrong_language"}:
                self.translation_reason = str(e)
            if self.chatgpt_error:
                self.chatgpt_reason = str(e)[:48]
            self.state, self.error = "error", f"{type(e).__name__}: {e}"[:300]
            log.exception("dub %s failed", self.video)
            log_error("server", self.error, video=self.video, lang=self.lang)
        finally:
            if self.incomplete:
                # A cancelled prefix cannot resume as if its last edge ended the film.
                self.builder = None
                self.raw_clips.clear()
                self.edges, self.ready, self.skipped, self.missing = [], set(), [], set()
                self.own, self.speed, self.voice_cost = {}, {}, None
                self.growing = self.incomplete = False
                self.done = self.total = 0
            if self.state != "stopped":
                self.raw_clips.clear()
                self.builder = None                # ready and partial tracks are served from their encoded files

    def render_available(self):
        lang, voice, sr = self.out_lang, self.out_voice, self.builder.sr
        while (i := self.builder.next(self.pos)) is not None:
            self.check_stop()          # 0.28: between pieces, the dub can be stopped
            a, b = self.builder.segs[i]
            clips = self.voice_segment(a, b, lang, voice, sr)
            # Split only unpublished audio. The existing player releases the
            # original volume on a skipped piece, so isolate each gap exactly.
            if any(c is None for c in clips) and any(c is not None for c in clips):
                self.builder.split_missing(i, self.missing)
                self.edges = [round(edge, 3) for edge in self.builder.edges]
                a, b = self.builder.segs[i]
                clips = clips[:b - a]
            if clips[0] is None:
                self.builder.skip(i)
                self.skipped.append(i)
            else:
                for k, clip in enumerate(clips, a):
                    self.own[k] = len(clip) / sr
                    self.lengths[k] = self.own[k]
                speed = layout.piece_speedups(self.items, self.lengths, a, b)
                self.speed.update(enumerate(speed, a))
                clips = [segments.faster(c, sr, factor) for c, factor in zip(clips, speed)]
                self.builder.put(i, clips, force=True)
                self.done += b - a
            if self.growing and self.done:     # don't publish a silent stream while every piece has failed
                bt = self.builder
                for k in bt.final():
                    if k not in self.ready:
                        self.write_piece(k, bt.render(bt.edges[k], bt.edges[k + 1] if k + 1 < bt.count else None))

    def recovery_path(self, k, sr):
        # A retry may bring different captions or translation for the same video and voice.
        identity = [self.out_lang, self.out_voice, sr, self.items[k]["start"], self.texts[k]]
        digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        return self.dir / "recovery" / (digest + ".flac")

    def voice_segment(self, a, b, lang, voice, sr):
        missing = []
        recovering = (self.dir / "recovery").is_dir()
        for k in range(a, b):
            if k in self.missing:
                continue
            if recovering and k not in self.raw_clips:
                try:
                    clip, rate = sf.read(self.recovery_path(k, sr), dtype="float32")
                    if rate == sr and phrases_audio.usable(clip):
                        self.raw_clips[k] = clip
                except (OSError, RuntimeError):
                    pass
            if k not in self.raw_clips:
                missing.append(k)
        if missing:
            clips = self.speak(missing, lang, voice)
            if len(clips) != len(missing):
                raise RuntimeError("internal phrase count mismatch")
            for k, clip in zip(missing, clips):
                if clip is None:
                    self.missing.add(k)
                    self.lengths[k] = 0.0
                else:
                    self.raw_clips[k] = clip
            lost = [k for k in missing if k in self.missing]
            if lost:
                log.warning("dub %s %s: missing phrase indices %s out of %d", self.video, lang, lost, len(missing))
        return [self.raw_clips.get(k) for k in range(a, b)]

    def save_recovery(self, sr):
        (self.dir / "recovery").mkdir(exist_ok=True)
        for k, clip in self.raw_clips.items():
            path = self.recovery_path(k, sr)
            tmp = path.with_suffix(".part.flac")
            sf.write(tmp, clip, sr, format="FLAC", subtype="PCM_24")
            tmp.replace(path)


    def speak(self, idx, lang, voice):
        def accept(local, clip):
            # Preserve successful audio even when a cancellation interrupts a retry.
            self.raw_clips[idx[local]] = clip
        return phrases_audio.synthesize([self.texts[k] for k in idx], lang, voice, self.check_stop, accept,
                                        steps=self.dub_steps)

    def write_hold(self, k, audio):
        """The voice past the end of piece k, played while the video waits there (0.17): a WAV for a plain <audio>.
        Written before the piece, so a piece ready always has its hold."""
        path = self.dir / "pieces" / f"{k}.hold.wav"
        tmp = path.with_suffix(".part.wav")
        sf.write(str(tmp), np.asarray(audio, dtype=np.float32), self.builder.sr, format="WAV", subtype="PCM_16")
        tmp.replace(path)
        self.holds[k] = round(len(audio) / self.builder.sr, 3)

    def write_track(self, audio):
        """The whole track (0.19): Opus in WebM, ~6 KB a second, played by a plain <audio> from a blob."""
        write_opus(self.dir / TRACK, audio, self.builder.sr)

    def write_piece(self, k, audio):
        """A finished piece of the track: FLAC in fragmented MP4, which the extension appends to one MediaSource."""
        path = self.dir / "pieces" / f"{k}.mp4"
        tmp = path.with_suffix(".part.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(self.builder.sr), "-ac", "1", "-i", "-",
                        "-c:a", "flac", "-f", "mp4", "-movflags", "+empty_moov+frag_keyframe+default_base_moof", str(tmp)],
                       input=np.ascontiguousarray(audio, dtype="<f4").tobytes(), check=True)
        tmp.replace(path)
        if self.growing:
            now = time.monotonic()
            seconds = self.edges[k + 1] - self.edges[k]
            if seconds > 0:
                sample = (now - self.last_piece_at) / seconds
                # Slowdowns take effect immediately. Forget isolated slow pieces gradually.
                self.voice_cost = max(sample, (self.voice_cost or 0) * .75)
            self.last_piece_at = now
        self.ready.add(k)

    def manifest(self):
        """Phrases placed so far: times, spoken text and original (all of them once the dub is ready)."""
        b = self.builder
        return {"video": self.video, "lang": self.out_lang, "voice": self.out_voice, "captions": self.captions,
                "route": self.route, "fast_dub": self.dub_steps != 32, "dub_steps": None if self.voice.startswith(speech.qwen_uk.PREFIX) else self.dub_steps,
                "translated_by": {"captions": None, "youtube": "youtube"}.get(self.route, self.translator),
                "phrases": [{"start": st, "duration": d, "caption_start": self.items[i]["start"],
                             "natural_duration": self.own[i],
                             "text": self.texts[i], "original": self.originals[i], **({"cut": True} if i in b.cut else {}),
                             **({"speed": self.speed[i]} if self.speed.get(i, 1.0) > 1.0 else {})}
                            for i, st, d in b.placed_list()] if b else []}


def write_opus(path, audio, sr):
    tmp = path.with_suffix(".part.webm")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                    "-c:a", "libopus", "-b:a", "48k", "-f", "webm", str(tmp)],
                   input=np.ascontiguousarray(audio, dtype="<f4").tobytes(), check=True)
    tmp.replace(path)


def decode(path, sr):
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype="<f4")


track_lock = threading.Lock()


def track_from_pieces(folder):
    """A dub made before 0.19 as one track: its pieces end to end, the hold of piece k mixed in from the start of
    piece k+1 (where the video used to wait for it). Made once, on the first request; nothing is voiced again."""
    with track_lock:
        path = folder / TRACK
        if path.exists():
            return path
        m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        edges, holds, sr = m["edges"], {int(k): v for k, v in (m.get("holds") or {}).items()}, 24000
        buf = np.zeros(int(round((edges[-1] + 3.0) * sr)), dtype=np.float32)
        for k in range(len(edges) - 1):
            at = int(round(edges[k] * sr))
            a = decode(folder / "pieces" / f"{k}.mp4", sr)[:max(0, len(buf) - at)]
            buf[at:at + len(a)] += a
            if k in holds and (folder / "pieces" / f"{k}.hold.wav").exists():
                at = int(round(edges[k + 1] * sr))
                h = decode(folder / "pieces" / f"{k}.hold.wav", sr)[:max(0, len(buf) - at)]
                buf[at:at + len(h)] += h
        nz = np.flatnonzero(buf)
        buf = buf[:max(int(round(edges[-1] * sr)), int(nz[-1]) + 1 if len(nz) else 0)]
        write_opus(path, np.clip(buf, -1, 1), sr)
        return path
