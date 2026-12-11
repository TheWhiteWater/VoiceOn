"""Render one video dub, resume partial work and encode or recover its audio track."""
import hashlib
import json
import logging
import pathlib
import shutil
import subprocess
import threading
import time

import numpy as np
import soundfile as sf

import asr
import dubcache
import dubroute
import layout
import phrases
import saynum
import segments
import translate
from . import ROOT, captions, speech
from .diagnostics import log_error

log = logging.getLogger("voiceon")


DUBS = ROOT / "cache" / "dubs"
PIECE = 30.0                       # seconds per piece of the dub track (version 5)
WHOLE = True                       # 0.19 («Целая дорожка»): voiced whole, then played as one track (no pieces, seams)
GROWING = True                     # 0.25: played while it is made, in pieces cut from the one timeline (False: as 0.19)
TRACK = "track.webm"               # the whole track in the dub's folder: Opus, mono

AGENT_WAIT = 4 * 3600              # an agent may take its time; the job waits this long for the translation


IDLE = 30.0                        # 0.28: a dub nobody asked about this long stops (spec «Работа останавливается»)


class Stopped(Exception):
    """The dub is not wanted any more (0.28): it stops between pieces; what is done stays in the job."""


class DubJob:
    def __init__(self, video, lang, source, voice, translator="api", page=None, retry=False):
        self.video, self.lang, self.source, self.voice, self.translator = video, lang, source, voice, translator
        self.page = page                   # captions from the YouTube page (phrases.from_page), or None
        self.lines, self.agent, self.agent_done = [], [], threading.Event()
        # "clone": every phrase cloned from one reference (before, the speaker changed); "segments": the track in
        # independent pieces voiced from the viewer's position (version 6). Dubs made before are made again.
        self.key = hashlib.sha1(f"{video}\0{lang}\0{source}\0{voice}\0clone\0segments".encode()).hexdigest()[:16]
        self.dir = DUBS / self.key
        self.state, self.done, self.total, self.error, self.started = "queued", 0, 0, "", time.time()
        self.captions, self.builder, self.texts, self.items, self.originals = None, None, [], [], []
        self.route = None                  # where the text came from: captions, youtube, translator (dubroute.choose)
        self.out_lang, self.out_voice = lang, voice
        self.edges, self.ready, self.pos = [], set(), 0.0   # version 6: pieces and which are ready
        self.skipped = []                  # segments given up after three tries (0.15.1)
        self.voice_failure = ""
        self.raw_clips = {}                # freed when the job finishes, including after partial success
        self.holds = {}                    # piece -> seconds the video waits at its end for the voice (0.17, «Стыки»)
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
                    self.error = m.get("error", "")

    def status(self):
        eta = None
        if self.state == "voicing" and self.done:
            eta = round((time.time() - self.voicing_t0) / self.done * (self.total - self.done))
        playable = self.ready if self.state == "partial" else self.ready.difference(self.skipped)
        st = {"job": self.key, "state": self.state, "done": self.done, "total": self.total, "eta_s": eta,
              "error": self.error, "captions": self.captions, "video": self.video, "lang": self.lang, "voice": self.voice,
              # version 6: piece k of the track runs from edges[k] to edges[k+1] (seconds of video); `ready` are the
              # pieces made so far, in any order (the viewer's position first)
              "edges": self.edges, "ready": sorted(playable),
              # 0.17: at the end of piece k the video waits holds[k] seconds while the voice finishes (piece?hold=1)
              "holds": {str(k): v for k, v in sorted(self.holds.items()) if k in self.ready}}
        if WHOLE:                          # 0.19: one track (GET /dub/track); 0.25: pieces while it is made (segments.played)
            playback_state = "ready" if self.state == "partial" else self.state
            st.update(segments.played(self.edges, playable, playback_state, self.growing))
        if self.voice_failure:
            st.update(voice_failure=self.voice_failure, skipped=list(self.skipped))
            if self.state == "partial" and st.get("whole"):
                st["voice_edges"] = self.edges  # the original video stays audible in the missing intervals
        if self.state == "awaiting_translation":
            st["translation"] = {"lines": len(self.lines), "received": sum(t is not None for t in self.agent)}
        return st

    def asked_language(self, label):
        """ask(texts) for dubroute.real_language: the chosen translator says which language the track is in; its
        answer is kept with the text it was given. None for an MCP agent, which only translates."""
        st = translate.settings()
        if dubroute.translator(self.translator, st["kind"]) == "agent":
            return None
        who = f"{st['kind']}:{st.get('model', '')}"
        path = pathlib.Path(captions.TRANSLATIONS) / f"{self.video}.{label}.language.json"     # cache/translations
        def ask(texts):
            try:
                kept = json.loads(path.read_text(encoding="utf-8"))
                if kept["source"] == texts and kept["by"] == who:
                    return kept["language"]
            except (OSError, ValueError, KeyError):
                pass
            said = translate.language_of(texts)
            if said:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"source": texts, "by": who, "language": said}, ensure_ascii=False),
                                encoding="utf-8")
            return said
        return ask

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
                    tb = asr.transcribe(self.video, progress=heard, gpu=speech.worker_asr if speech.asr_device() == "gpu" else None)
                    self.done = self.total = 0
                # 2. the route (docs/spec/video-dub.md, «Маршруты»): captions in the language to hear as they are; else
                # YouTube's own translation with its own times; else the original's phrases for our translator
                # 0.27: the track's language is checked against its text (script) and, when the route depends on it,
                # confirmed by the chosen translator; YouTube's label can be wrong (VoY1fI2IowY: Chinese labelled "en")
                label = tb["language"]
                real, by = dubroute.real_language(tb, self.lang, self.asked_language(label))
                if by:
                    log.info("dub %s %s: captions labelled %s are %s (by %s)", self.video, self.lang, label, real, by)
                    tb = {**tb, "language": real}
                plan = dubroute.choose(tb, self.lang)
                items, originals, self.route = plan["items"], plan["originals"], plan["route"]
                src_lang = tb["language"].split("-")[0]
                self.captions = {"language": tb["language"], "auto": tb["is_generated"], "route": self.route,
                                 **({"asr": tb["asr"]} if "asr" in tb else {}),
                                 **({"label": label, "language_by": by} if by else {})}
                lang, voice = speech.effective(self.lang, self.voice)
                self.out_lang, self.out_voice = lang, voice
                n, self.items, self.originals = len(items), items, originals
                self.texts, budgets = plan["texts"] or [None] * n, None
                log.info("dub %s %s: route %s, %d phrases", self.video, self.lang, self.route, n)
                def by_sentences(drafts=None):
                    # 0.22: the caption lines go to the translator, whole sentences come back, each with the lines it
                    # covers; a sentence is voiced at the time of its first line. Nothing is voiced before all of it is
                    # translated.
                    self.state = "translating"
                    units = plan["units"]
                    said = translate.sentences_cached(units, self.video, src_lang, self.lang, captions.TRANSLATIONS, drafts=drafts)
                    got = [{"text": " ".join(u["text"] for u in units[x["a"]:x["b"] + 1]),
                            "start": units[x["a"]]["start"], "end": units[x["b"]]["end"]} for x in said]
                    log.info("dub %s %s: %d lines translated as %d sentences by %s", self.video, self.lang, len(units),
                             len(got), translate.settings()["kind"])
                    return got, [x["text"] for x in said]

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
                    except Exception as e:                 # noqa: BLE001
                        log.warning("dub %s %s: our translator failed (%s), YouTube's translation is voiced",
                                    self.video, self.lang, str(e)[:200])
                        self.captions["translator_failed"] = f"{type(e).__name__}: {e}"[:200]
                elif dubroute.drafts(plan, dubroute.translator(self.translator, translate.settings()["kind"])):
                    # 0.24: YouTube translates line by line, a sentence over two lines is broken in it. Our translator
                    # gets the original's lines with that translation as a draft and gives whole sentences. If it
                    # fails, YouTube's translation is voiced as before.
                    try:
                        items, self.texts = by_sentences(dubroute.drafts(plan, translate.settings()["kind"]))
                        originals, self.route = [p["text"] for p in items], "translator"
                        self.captions["route"], self.captions["youtube_draft"] = self.route, True
                        n, self.items, self.originals = len(items), items, originals
                    except Exception as e:                 # noqa: BLE001
                        log.warning("dub %s %s: our translator failed (%s), YouTube's translation is voiced",
                                    self.video, self.lang, str(e)[:200])
                        self.captions["translator_failed"] = f"{type(e).__name__}: {e}"[:200]
                elif plan["texts"] is None and self.translator != "agent":   # 3. only now a translator is needed
                    items, self.texts = by_sentences()     # a translator that fails (Untranslated) fails the dub here
                    originals = [p["text"] for p in items]
                    n, self.items, self.originals = len(items), items, originals
                elif plan["texts"] is None:
                    # phrase i -> translation i, matched by number, not by meaning (docs/how-dub-works.md)
                    budgets = [max(8, int(layout.window(p, items[i + 1] if i + 1 < len(items) else None)
                                          * layout.RATE.get(self.lang, 14) * layout.SLACK)) for i, p in enumerate(items)]
                    # an MCP client translates, line by line, with its own model
                    self.lines = [{"i": i, "start": round(p["start"], 2), "text": p["text"], "max": b}
                                  for i, (p, b) in enumerate(zip(items, budgets))]
                    self.agent = [None] * len(items)
                    self.state = "awaiting_translation"
                    if not self.agent_done.wait(AGENT_WAIT):
                        raise TimeoutError("no translation from the agent")
                    self.texts = list(self.agent)      # all there: agent_done is set when no line is missing
                sr = 24000 if voice.startswith(speech.OMNI) else speech.SR
                (self.dir / "pieces").mkdir(parents=True, exist_ok=True)
                self.builder = (segments.WholeTrack if WHOLE else segments.Track)([p["start"] for p in items], [p["end"] for p in items], sr, piece=PIECE,
                                              gap=0.1, tail=0.5, write=self.write_piece, write_hold=self.write_hold,
                                              # 0.18: pieces end after a sentence, its parts voiced one after another
                                              sentence_ends=[bool(phrases.SENTENCE_END.search(p["text"].rstrip()))
                                                             for p in items])
                self.edges = [round(e, 3) for e in self.builder.edges]
                self.done, self.total, self.voicing_t0 = 0, n, time.time()
                self.growing = WHOLE and GROWING
                self.check_stop()          # translated: not voiced if nobody wants it any more
            lang, voice, n, sr = self.out_lang, self.out_voice, len(self.items), self.builder.sr
            self.state = "voicing"
            while (i := self.builder.next(self.pos)) is not None:
                self.check_stop()          # 0.28: between pieces, the dub can be stopped
                a, b = self.builder.segs[i]
                for attempt in range(3):           # a segment that fails is tried again; the job does not fail
                    try:
                        clips = self.voice_segment(a, b, lang, voice, sr)
                        # 0.23: the voice spoke at its own pace; to keep time (layout.targets, by the real length
                        # of the clips) the recording is sped up, once and SQUEEZE times at most. Before, the voice
                        # was asked to hurry and then to hurry again from the hurried clip: up to 1.69 times under
                        # a limit of 1.3, and it dropped the ends of phrases and numbers.
                        for k, c in enumerate(clips):
                            self.own[a + k] = len(c) / sr
                        speed = layout.speedups(self.items, [self.own.get(k) or self.natural(k, lang) for k in range(n)])
                        for k in range(a, b):
                            self.speed[k] = speed[k]
                        clips = [segments.faster(c, sr, speed[a + k]) for k, c in enumerate(clips)]
                        # 5. layout: each phrase's voice at its caption start, never before (segments.WholeTrack.put)
                        self.builder.put(i, clips, force=True)
                        self.done += b - a
                        break
                    except Exception as e:         # noqa: BLE001
                        log.exception("dub %s: segment %d failed (try %d)", self.video, i, attempt + 1)
                        log_error("server", f"segment {i}: {type(e).__name__}: {e}"[:300], video=self.video, lang=self.lang)
                else:                              # given up: the original is heard there, the rest is voiced
                    self.builder.skip(i)
                    self.skipped.append(i)
                if self.growing and self.done:     # don't publish a silent stream while every piece has failed
                    bt = self.builder
                    for k in bt.final():
                        if k not in self.ready:
                            self.write_piece(k, bt.render(bt.edges[k], bt.edges[k + 1] if k + 1 < bt.count else None))
            if not self.done:
                self.voice_failure = "error"
                raise RuntimeError("Не удалось озвучить ни одной фразы")
            self.state = "mixing"
            if self.skipped:
                self.save_recovery(sr)
                self.error = f"Озвучено фраз: {self.done} из {self.total}"
            if WHOLE:
                self.write_track(self.builder.render())
            final_state = "partial" if self.skipped else "ready"
            manifest = {**self.manifest(), "state": final_state, "total": self.total, "edges": self.edges,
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
            self.state, self.error = "error", f"{type(e).__name__}: {e}"[:300]
            log.exception("dub %s failed", self.video)
            log_error("server", self.error, video=self.video, lang=self.lang)
        finally:
            if self.state != "stopped":
                self.raw_clips.clear()
                self.builder = None                # ready and partial tracks are served from their encoded files

    def recovery_path(self, k, sr):
        # A retry may bring different captions or translation for the same video and voice.
        identity = [self.out_lang, self.out_voice, sr, self.items[k]["start"], self.texts[k]]
        digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        return self.dir / "recovery" / (digest + ".flac")

    def voice_segment(self, a, b, lang, voice, sr):
        missing = []
        recovering = (self.dir / "recovery").is_dir()
        for k in range(a, b):
            if recovering and k not in self.raw_clips:
                try:
                    clip, rate = sf.read(self.recovery_path(k, sr), dtype="float32")
                    if rate == sr and len(clip) and np.any(clip):
                        self.raw_clips[k] = clip
                except (OSError, RuntimeError):
                    pass
            if k not in self.raw_clips:
                missing.append(k)
        if missing:
            clips = self.speak(missing, lang, voice)
            if len(clips) != len(missing):
                raise RuntimeError("the voice worker did not return every phrase")
            for k, clip in zip(missing, clips):
                if not len(clip) or not np.isfinite(clip).all() or np.max(np.abs(clip)) < 1e-5:
                    raise RuntimeError("the voice worker returned no audible signal")
                self.raw_clips[k] = clip
        return [self.raw_clips[k] for k in range(a, b)]

    def save_recovery(self, sr):
        (self.dir / "recovery").mkdir(exist_ok=True)
        for k, clip in self.raw_clips.items():
            path = self.recovery_path(k, sr)
            tmp = path.with_suffix(".part.flac")
            sf.write(tmp, clip, sr, format="FLAC", subtype="PCM_24")
            tmp.replace(path)


    def natural(self, k, lang):
        """Seconds phrase k takes at the voice's own pace, estimated (a phrase not translated yet: by its original)."""
        return layout.estimate(self.texts[k] or self.items[k]["text"], lang)

    def speak(self, idx, lang, voice):
        # 4. voice: one clip per phrase, at the voice's own pace
        """Clips of phrases idx (in that order). OmniVoice in batches of phrases of similar length. 0.23: the voice
        is never told how long a phrase may last (it dropped words to fit); a number of five digits or more goes to
        it in words (saynum)."""
        items = [{**self.items[i], "text": self.texts[i]} for i in idx]
        if not voice.startswith(speech.OMNI):
            return [speech.synthesize(p["text"], lang, voice)[0] for p in items]
        lengths = [layout.estimate(p["text"], lang) for p in items]
        out, took = [None] * len(idx), [0.0] * len(idx)

        def voice_them(ks):
            for group in layout.batches([lengths[k] for k in ks], speech.BATCH_PHRASES):
                group = [ks[g] for g in group]
                part = [{"text": saynum.spell(items[k]["text"], lang), "lang": lang, "voice": voice[len(speech.OMNI):],
                         "duration": None} for k in group]
                for k, (audio, rate) in zip(group, speech.worker_synth_batch(part)):
                    out[k] = segments.trim(audio, rate)
                    took[k] = len(out[k]) / rate
        voice_them(list(range(len(idx))))
        for _ in range(3):                         # 0.21: the voice now and then gives nothing for a short phrase
            silent = [k for k in range(len(idx)) if not layout.heard(items[k]["text"], took[k], lang)]
            if not silent:
                return out
            log.warning("dub %s: no voice for %s, voiced again", self.video, [items[k]["text"][:30] for k in silent])
            voice_them(silent)
        silent = [items[k]["text"][:30] for k in range(len(idx)) if not layout.heard(items[k]["text"], took[k], lang)]
        if silent:
            raise RuntimeError(f"the voice gave no sound for: {silent}")
        return out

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
        self.ready.add(k)

    def manifest(self):
        """Phrases placed so far: times, spoken text and original (all of them once the dub is ready)."""
        b = self.builder
        return {"video": self.video, "lang": self.out_lang, "voice": self.out_voice, "captions": self.captions,
                "route": self.route,
                "translated_by": {"captions": None, "youtube": "youtube"}.get(self.route, self.translator),
                "phrases": [{"start": st, "duration": d, "caption_start": self.items[i]["start"],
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
