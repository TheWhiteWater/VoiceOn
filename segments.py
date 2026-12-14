"""The dub track in independent segments (docs/spec/video-dub.md, version 6; seams 0.17).

A segment is the phrases from one piece edge to the next; edges fall near every `piece` seconds, in the longest pause
there (0.17). Its piece of track runs from its first phrase (0 for the first) to the next segment's first phrase (the
end of the video's speech plus `tail` for the last). Voice that runs past that edge by up to HOLD seconds is kept
whole as the piece's hold, played while the video waits at the seam; more is voiced again into the phrases' windows
(put() names them), and a second time what is past HOLD is cut, in a pause between words if there is one. So a piece
depends on its own phrases only, the segments can be voiced in any order (the viewer's position first) and a piece
is final as soon as its segment is voiced.
"""
import subprocess

import numpy as np

import layout

FADE = 0.05                       # seconds of fade where a phrase too long is cut
BEFORE, AFTER = 0.25, 0.1         # a piece may end this share of `piece` before / after its mark, in a pause
FIT = 0.95                        # a phrase voiced again into its window gets this share of it (voices miss a little)
QUIET = 1.5                       # seconds before the limit where a phrase too long is cut in a pause between words
FRAME = 0.02                      # seconds per loudness frame when looking for that pause
HOLD = 3.0                        # seconds of voice past a seam kept whole: the video waits for them there
LONGEST = 75.0                    # seconds: a piece waits this long for a sentence to end before it ends anyway
                                  # (the player holds ~150 s ahead of pieces in ~12 MB: no 2-minute pieces)


def trim(clip, sr, keep=0.03, floor=0.02):
    """A voiced clip without the silence at its ends (0.21): the voice pads every clip with ~0.2 s before and ~0.1 s
    after (measured on RGFtqhv4Hwg), which between sentences said in one breath added up to dead air and lateness.
    `keep` seconds of it stay on each side; a clip with no sound comes back as it is."""
    clip = np.asarray(clip, dtype=np.float32)
    if not len(clip):
        return clip
    loud = np.nonzero(np.abs(clip) > floor * float(np.abs(clip).max()))[0]
    if not len(loud):
        return clip
    pad = int(keep * sr)
    return clip[max(0, loud[0] - pad):loud[-1] + 1 + pad]


def faster(clip, sr, k):
    """The recording `k` times faster at the same pitch (0.23). The voice speaks at its own pace and the recording
    is sped up to keep time: asked to speak 1.7 times faster, the voice dropped words and numbers (6 phrases read
    back by Whisper: 96% of the words, 79% in the worst; the recording sped up 1.7 times: all of them)."""
    if k <= 1.01 or not len(clip):
        return clip
    pcm = np.asarray(clip, dtype="<f4").tobytes()
    for flt in (f"rubberband=tempo={k:.4f}", f"atempo={k:.4f}"):      # rubberband is not in every ffmpeg build
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                            "-filter:a", flt, "-f", "f32le", "-"], input=pcm, capture_output=True)
        if r.returncode == 0 and r.stdout:
            return np.frombuffer(r.stdout, dtype="<f4").astype(np.float32)
    raise RuntimeError(f"ffmpeg could not speed the recording up: {r.stderr.decode(errors='replace')[-200:]}")


class Track:
    def __init__(self, starts, ends, sr, piece=30.0, gap=0.1, tail=1.0, write=None, write_hold=None,
                 sentence_ends=None):
        self.starts, self.ends = [float(s) for s in starts], [float(e) for e in ends]
        # 0.18: whether phrase k ends a sentence (a piece ends only after one if it can; the parts of one sentence
        # follow each other); none given: every phrase ends one
        self.sentence_ends = list(sentence_ends) if sentence_ends is not None else [True] * len(self.starts)
        self.sr, self.piece, self.gap, self.write = sr, piece, gap, write
        n = len(self.starts)
        firsts, k = [0] if n else [], 1        # the first phrase of each segment
        while n and k * piece <= self.starts[-1]:
            j = self.boundary(k * piece, firsts[-1])
            if j is not None and j > firsts[-1]:
                firsts.append(j)
            k += 1
        self.segs = list(zip(firsts, firsts[1:] + [n]))
        self.edges = [0.0] + [self.starts[a] for a, _ in self.segs[1:]] + [(self.ends[-1] if n else 0.0) + tail]
        self.count = len(self.segs)
        self.voiced, self.ready = set(), set()
        self.placed = [None] * n          # (start, duration) of each phrase voiced
        self.cut = set()                  # phrases cut short (0.17: in a pause if there was one)
        self.holds = {}                   # piece -> seconds the video waits at its end for the voice (0.17)
        self.write_hold = write_hold

    def split_missing(self, i, missing):
        """Give adjacent missing phrases their own interval for the original audio.

        Only the current, unpublished piece and the unrendered suffix may move.
        No earlier URL, boundary or audio changes during streaming.
        """
        a, b = self.segs[i]
        cuts = [k for k in range(a + 1, b) if (k in missing) != (k - 1 in missing)]
        if not cuts:
            return
        if any(k >= i for k in self.voiced):
            raise ValueError("cannot split published audio")
        # Keep millisecond boundaries strictly increasing even for equal caption times.
        lo, hi = round(self.edges[i] * 1000), round(self.edges[i + 1] * 1000)
        if hi - lo <= len(cuts):
            raise ValueError("caption times cannot be represented at millisecond precision")
        boundaries = []
        for j, k in enumerate(cuts):
            lo = max(lo + 1, min(round(self.starts[k] * 1000), hi - len(cuts) + j))
            boundaries.append(lo / 1000)
        self.segs[i:i + 1] = list(zip([a] + cuts, cuts + [b]))
        self.edges[i + 1:i + 1] = boundaries
        self.count = len(self.segs)

    def boundary(self, g, a):
        """The phrase a piece ends before, near the mark g (seconds): of those starting from BEFORE to AFTER around it
        after the end of a sentence, the one with the longest silence before it (ties: the nearest to g); none there:
        the first one after the end of a sentence up to a piece past g, the piece no longer than LONGEST (0.18); none
        of that either: no edge at this mark (the next one looks again) unless the piece would run past LONGEST: then
        the longest silence from BEFORE g to LONGEST; else as without sentences: the longest silence near g, else the
        first phrase after g."""
        n, ends = len(self.starts), self.sentence_ends
        near = [j for j in range(a + 1, n) if g - BEFORE * self.piece <= self.starts[j] <= g + AFTER * self.piece]
        whole = [j for j in near if ends[j - 1]]
        if whole:
            return max(whole, key=lambda j: (round(self.starts[j] - self.ends[j - 1], 3), -abs(self.starts[j] - g)))
        lim = self.starts[a] + LONGEST
        later = next((j for j in range(a + 1, n) if g <= self.starts[j] <= min(g + self.piece, lim) and ends[j - 1]), None)
        if later is not None:
            return later
        if g + self.piece <= lim:
            return None
        within = [j for j in range(a + 1, n) if g - BEFORE * self.piece <= self.starts[j] <= lim]
        if within:                                 # no sentence ends in time: the longest pause near g it can reach
            return max(within, key=lambda j: (round(self.starts[j] - self.ends[j - 1], 3), -abs(self.starts[j] - g)))
        if near:
            return max(near, key=lambda j: (round(self.starts[j] - self.ends[j - 1], 3), -abs(self.starts[j] - g)))
        return next((j for j in range(a + 1, len(self.starts)) if self.starts[j] >= g), None)

    def at(self, t):
        """The segment whose piece holds second t of the video."""
        for i in range(self.count):
            if t < self.edges[i + 1]:
                return i
        return max(0, self.count - 1)

    def next(self, pos):
        """The segment to voice next: the one under the viewer, then ahead, then what was skipped before it."""
        first = self.at(pos)
        for i in list(range(first, self.count)) + list(range(0, first)):
            if i not in self.voiced:
                return i
        return None

    def complete(self):
        return len(self.voiced) == self.count

    def put(self, i, clips, force=False):
        """Clips of segment i's phrases, in order. Returns the phrases (indices) to voice again into their windows if
        the segment would run more than HOLD seconds into the next piece, else [] once the piece is written. What
        runs past the seam by up to HOLD is kept whole: the piece goes to the seam and the rest, with a gap of silence,
        is the piece's hold, played while the video waits at the seam (0.17, «Стыки»). force: keep HOLD, cut the rest."""
        a, b = self.segs[i]
        clips = [np.asarray(c, dtype=np.float32) for c in clips]
        durs = [len(c) / self.sr for c in clips]
        placed = layout.place(self.starts[a:b], durs, gap=self.gap)   # 0.19.6: on the caption, never before it
        lo, hi = self.edges[i], self.edges[i + 1]
        last = i + 1 >= self.count
        reach = max(st + d for st, d in zip(placed, durs))
        if not last and reach - hi > HOLD and not force:
            nxt = lambda k: self.starts[a + k + 1] if a + k + 1 < b else hi
            over = [a + k for k in range(b - a) if placed[k] + durs[k] > nxt(k) or placed[k] > self.starts[a + k]]
            return over or [b - 1]
        sr, gap = self.sr, int(round(self.gap * self.sr))
        piece = int(round((hi - lo) * sr))
        end = piece if last else piece + int(round(HOLD * sr))   # the last piece has no seam to wait at
        buf = np.zeros(end, dtype=np.float32)
        fade = int(FADE * sr)
        for k, (st, c) in enumerate(zip(placed, clips)):
            p = max(0, int(round((st - lo) * sr)))              # a time rounded to 1 ms may fall a hair before lo
            c = c[:max(0, end - p)].copy()
            if p + len(clips[k]) > end and len(c) > 0:          # cut: in a pause between words if there is one
                c = c[:self.quiet_cut(c)]
                self.cut.add(a + k)
                f = min(fade, len(c))
                if f:
                    c[-f:] *= np.linspace(1, 0, f, dtype=np.float32)
            buf[p:p + len(c)] += c
            self.placed[a + k] = (round(st, 3), round(len(c) / sr, 3))
        body, hold = buf[:piece], None
        sound = np.flatnonzero(buf[piece:]) if not last else []
        if len(sound):                                      # the voice runs past the seam: kept, then a gap of silence
            hold = np.concatenate([buf[piece:piece + int(sound[-1]) + 1], np.zeros(gap, dtype=np.float32)])
        self.voiced.add(i)
        self.ready.add(i)
        if hold is not None:
            self.holds[i] = round(len(hold) / sr, 3)
            if self.write_hold:
                self.write_hold(i, np.clip(hold, -1, 1))
        if self.write:
            self.write(i, np.clip(body, -1, 1))
        return []

    def quiet_cut(self, c):
        """Where to cut clip c, already cut at its limit: the quietest frame of its last QUIET seconds if that is a
        pause (under a tenth of the clip's loudness), else at the limit."""
        fr = max(1, int(round(FRAME * self.sr)))
        lo = max(0, len(c) - int(QUIET * self.sr))
        frames = (len(c) - lo) // fr
        if frames < 2:
            return len(c)
        tail = c[len(c) - frames * fr:].reshape(frames, fr)
        rms = np.sqrt((tail ** 2).mean(axis=1))
        q = int(np.argmin(rms))
        if rms[q] >= 0.1 * float(np.sqrt((c ** 2).mean())):
            return len(c)
        return len(c) - frames * fr + q * fr + fr // 2

    def skip(self, i):
        """Segment i given up: its piece is written silent (the video is heard as is there) and counts as ready."""
        lo, hi = self.edges[i], self.edges[i + 1]
        self.voiced.add(i)
        self.ready.add(i)
        if self.write:
            self.write(i, np.zeros(int(round((hi - lo) * self.sr)), dtype=np.float32))

    def window(self, k):
        """Seconds phrase k may last: to the next phrase, or to the end of its segment's piece."""
        i = next(s for s, (a, b) in enumerate(self.segs) if a <= k < b)
        nxt = self.starts[k + 1] if k + 1 < self.segs[i][1] else self.edges[i + 1]
        return max(0.3, (nxt - self.starts[k] - self.gap) * FIT)

    def placed_list(self):
        """(phrase index, start, duration) of the phrases voiced so far, in time order."""
        return [(k, p[0], p[1]) for k, p in enumerate(self.placed) if p]


class WholeTrack(Track):
    """0.19 («Целая дорожка»): the segments are voiced in order and laid out on one timeline of the whole video, then
    rendered as one track: no pieces, no seams, no holds. A phrase that runs on pushes the next ones (a pause absorbs
    the delay); one that ends more than HOLD past the next phrase's start is voiced again into its window, once."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.clips = [None] * len(self.starts)
        self.free = None                  # where the voice placed so far ends

    def append_sentences(self, items, end):
        """Extend at a verified translation boundary. Published indices never move."""
        offset = len(self.starts)
        origin = self.edges[-1] if offset else 0.
        part = Track([x["start"] - origin for x in items], [x["end"] - origin for x in items],
                     self.sr, piece=self.piece)
        self.starts.extend(x["start"] for x in items)
        self.ends.extend(x["end"] for x in items)
        self.sentence_ends.extend([True] * len(items))
        self.placed.extend([None] * len(items))
        self.clips.extend([None] * len(items))
        self.segs.extend((a + offset, b + offset) for a, b in part.segs)
        self.edges = self.edges[:self.count + 1] + [origin + e for e in part.edges[1:-1]] + [end]
        self.count = len(self.segs)

    def next(self, pos):
        return next((i for i in range(self.count) if i not in self.voiced), None)

    def put(self, i, clips, force=False):
        a, b = self.segs[i]
        clips = [np.asarray(c, dtype=np.float32) for c in clips]
        durs = [len(c) / self.sr for c in clips]
        placed = layout.place(self.starts[a:b], durs, gap=self.gap, after=self.free)
        n = len(self.starts)
        nxt = lambda k: self.starts[a + k + 1] if a + k + 1 < n else self.edges[-1]
        if not force and any(placed[k] + durs[k] > nxt(k) + HOLD for k in range(b - a)):
            return [a + k for k in range(b - a) if placed[k] + durs[k] > nxt(k) or placed[k] > self.starts[a + k]]
        for k, (st, c) in enumerate(zip(placed, clips)):
            self.clips[a + k] = c
            self.placed[a + k] = (round(st, 3), round(durs[k], 3))
        self.free = max([self.free or 0.0] + [st + d for st, d in zip(placed, durs)])
        self.voiced.add(i)
        self.ready.add(i)
        return []

    def skip(self, i):
        self.voiced.add(i)
        self.ready.add(i)

    def final(self):
        """The pieces whose sound is final (0.25, «Озвучка играет, пока делается»): piece k is once segments 0..k are
        voiced (or given up): the phrases still to come start at edges[k+1] or later, and after the voice placed so far."""
        out = []
        for k in range(self.count):
            if k not in self.voiced:
                break
            out.append(k)
        return out

    def render(self, start=0.0, end=None):
        """The track from `start` to `end` seconds (None: to the end of speech plus the tail, or of the voice): every
        phrase voiced at its place. Pieces cut at the same edges are the whole track end to end, sample for sample."""
        full = max(self.edges[-1] if self.edges else 0.0, self.free or 0.0)
        a, b = int(round(start * self.sr)), int(round((full if end is None else end) * self.sr))
        buf = np.zeros(max(0, b - a), dtype=np.float32)
        for c, p in zip(self.clips, self.placed):
            if c is None or p is None:
                continue
            at = max(0, int(round(p[0] * self.sr))) - a
            lo, hi = max(0, at), min(len(buf), at + len(c))
            if lo < hi:
                buf[lo:hi] += c[lo - at:hi - at]
        return np.clip(buf, -1, 1)


def played(edges, ready, state, growing):
    """How the extension plays a dub (docs/spec/video-dub.md): its pieces, or one whole file. 0.25: a dub voiced by
    this server run is played in pieces cut from its one timeline as they are made, and stays so once ready (the
    player is not changed in the middle of watching); no holds. A ready dub loaded from disk: one file, as in 0.19."""
    if growing:
        return {"whole": False, "edges": list(edges), "ready": sorted(ready), "holds": {}}
    return {"whole": True, "edges": [0.0, edges[-1]] if edges else [], "ready": [0] if state == "ready" else [],
            "holds": {}}
