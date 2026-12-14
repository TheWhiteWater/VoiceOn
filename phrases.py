"""Caption segments -> spoken phrases with their time in the video (docs/spec/video-dub.md, step 4).

Manual captions are mostly whole sentences cut across lines; auto captions (ASR) are 2-3 s overlapping
pieces with no punctuation. A phrase ends at a sentence end, at a pause in speech, or when it grows too long,
so each one is a natural unit to voice and has a time window to fit into.
"""
import re

NOISE = re.compile(r"\[[^\]]*\]|\([A-Za-zА-Яа-я ]{2,20}\)|♪+|>{2,}")       # [Music], [Applause], (laughs), ♪, >> (the speaker changes)
SENTENCE_END = re.compile(r"[.!?…][\"'»”)]*$")


def clean(text):
    return re.sub(r"\s+", " ", NOISE.sub(" ", text)).strip()


PAUSE = 0.6          # seconds between one word's end and the next one's start that count as the speaker stopping
STOP = 2.0           # in a text with punctuation a sentence is one phrase; inside it only a silence this long cuts
LONGEST_RUN = 15.0   # a run of speech without such a pause longer than this is cut at its longest gap between words
PUNCTUATED = 40      # a text with a sentence end at least every so many words has punctuation
SRC_RATE = 15.0      # characters a second of speech: a word's end is estimated from its start and length


def timed_words(segments):
    """[[time, word]] of caption lines in time order. A line without word times (YouTube gives none to a line of one
    word) is one word at the line's start."""
    ws = []
    for s in segments:
        for x in s.get("words") or [{"t": s["start"], "w": s.get("text", "")}]:
            w = clean(x["w"])
            if w:
                ws.append([float(x["t"]), w])
    ws.sort(key=lambda x: x[0])
    return ws


def by_words(segments):
    """Phrases from the time of every word (auto captions and YouTube's translation of them, json3): [{text, start,
    end}] in time order. A phrase ends at a full stop or where the speaker stops, never inside continuous speech:
    caption lines stay on screen far longer than their words, so their times cut sentences where nobody paused (0.20).

    Text with punctuation (YouTube's translation, 0.21 «Маршруты»): a sentence is one phrase, from the time of its
    first word to the end of its last. YouTube spreads the translated words evenly over the line, so a gap between
    two of them is not a pause; inside a sentence only a silence of STOP seconds cuts, else what follows it would be
    heard well before it is said. Text without any (auto captions): a pause of PAUSE between words ends the phrase."""
    ws = timed_words(segments)
    if not ws:
        return []
    for k, x in enumerate(ws):                        # [start, word, end]
        own = x[0] + len(x[1]) / SRC_RATE + 0.15
        x.append(min(own, ws[k + 1][0]) if k + 1 < len(ws) else own)
    # a text has punctuation if a sentence ends at least every PUNCTUATED words: one "mr." in an hour of auto
    # captions does not make it one (0.18 took a whole video for one sentence on a rule like that)
    pause = STOP if sum(bool(SENTENCE_END.search(x[1])) for x in ws) * PUNCTUATED >= len(ws) else PAUSE
    runs, cur = [], [ws[0]]
    for prev, x in zip(ws, ws[1:]):
        if x[0] - prev[2] >= pause or SENTENCE_END.search(prev[1]):
            runs.append(cur); cur = []
        cur.append(x)
    runs.append(cur)

    def cut(run):                                     # too long without a pause: at its longest gap, until it fits
        if run[-1][2] - run[0][0] <= LONGEST_RUN or len(run) < 2:
            return [run]
        k = max(range(1, len(run)), key=lambda i: run[i][0] - run[i - 1][2])
        return cut(run[:k]) + cut(run[k:])
    return [{"text": " ".join(x[1] for x in r), "start": r[0][0], "end": round(r[-1][2], 3)}
            for run in runs for r in cut(run)]


TURN = re.compile(r">{2,}")


def _parts(text):
    """Visible runs and their relative offsets, including a trailing empty marker."""
    parts = TURN.split(text)
    total = sum(len(p.strip()) for p in parts) or 1
    at = 0
    for i, part in enumerate(parts):
        size = len(part.strip())
        yield i > 0, clean(part), at / total, size / total
        at += size


def turn_lines(segments):
    """Keep explicit speaker changes before clean() removes the marker. No inferred identity."""
    pending = False
    for seg in segments:
        text = seg.get("text", "")
        if not TURN.search(text):
            if clean(text):
                yield dict(seg, turn=True) if pending else seg
                pending = False
            continue
        start, duration = float(seg["start"]), float(seg.get("duration", 0))
        words = seg.get("words") or []
        # Preserve the real word clock where the word stream also carries the separators.
        groups = [[]]
        for i, word in enumerate(words):
            t = float(word["t"])
            end = float(words[i+1]["t"]) if i+1 < len(words) else start + duration
            for boundary, part, offset, _ in _parts(word["w"]):
                if boundary:
                    groups.append([])
                if part:
                    groups[-1].append({"w": part, "t": t + max(0, end-t)*offset})
        parts = list(_parts(text))
        for i, (boundary, part, offset, share) in enumerate(parts):
            pending |= boundary
            if not part:
                continue
            line = {"text": part, "start": start + offset*duration, "duration": share*duration}
            if len(groups) == len(parts) and groups[i]:
                line["words"] = groups[i]
                line["start"] = groups[i][0]["t"]
            if pending:
                line["turn"] = True
            yield line
            pending = False


def group(segments, max_gap=1.2, max_seconds=14.0, max_chars=300):
    # Step 2 of the dub (docs/how-dub-works.md). A phrase here is a stretch of speech, not a sentence: auto captions
    # have no full stops, so these phrases are what the translator gets, often half a sentence.
    """[{text, start, duration, words?}] -> [{text, start, end}] in time order. With the time of every word: by_words."""
    said = list(turn_lines(sorted(segments, key=lambda s: float(s.get("start", 0)))))
    if any(s.get("turn") for s in said):
        # Keep word-based grouping within a turn, never across it.
        starts = [0] + [i for i, s in enumerate(said) if i and s.get("turn")] + [len(said)]
        out = []
        for a, b in zip(starts, starts[1:]):
            out.extend(_group(said[a:b], max_gap, max_seconds, max_chars))
        return out
    return _group(said, max_gap, max_seconds, max_chars)


def _group(said, max_gap, max_seconds, max_chars):
    if said and sum(bool(s.get("words")) for s in said) * 2 >= len(said):   # a track with word times: most lines
        return by_words(said)                                         # have them, its lines of one word do not
    phrases, cur = [], None
    for s in said:
        text = clean(s.get("text", ""))
        if not text:
            continue
        start, end = float(s["start"]), float(s["start"]) + float(s.get("duration", 0))
        if cur and (SENTENCE_END.search(cur["text"]) or start - cur["end"] > max_gap
                    or end - cur["start"] > max_seconds or len(cur["text"]) + 1 + len(text) > max_chars):
            phrases.append(cur); cur = None
        if cur is None:
            cur = {"text": text, "start": start, "end": end}
        else:
            cur["text"] += " " + text
            cur["end"] = max(cur["end"], end)
    if cur:
        phrases.append(cur)
    # a single segment can still be over the limits (a long caption line): cut it at spaces, time shared by length
    out = []
    for p in phrases:
        if len(p["text"]) <= max_chars:
            out.append(p); continue
        words, pieces, piece = p["text"].split(" "), [], ""
        for w in words:
            if piece and len(piece) + 1 + len(w) > max_chars:
                pieces.append(piece); piece = w
            else:
                piece = f"{piece} {w}".strip()
        pieces.append(piece)
        total, t = sum(map(len, pieces)), p["start"]
        for piece in pieces:
            dt = (p["end"] - p["start"]) * len(piece) / total
            out.append({"text": piece, "start": t, "end": t + dt}); t += dt
    return out


def spoken(segments, items):
    """What the original says while each phrase of `items` lasts (from its start to the next one's): one text per
    phrase, for the dub's manifest when the phrases are YouTube's translation and not the original's own."""
    out, ws, k = [], timed_words(segments), 0
    for i, p in enumerate(items):
        end = items[i + 1]["start"] if i + 1 < len(items) else float("inf")
        part = []
        while k < len(ws) and ws[k][0] < end:
            part.append(ws[k][1]); k += 1
        out.append(" ".join(part))
    return out


MAX_CHARS = 300      # the voice gives a clipped clip for a longer text (4 such phrases in the cache, all under 4 s)
UNIT_CHARS = 150     # a line for the translator is at most this long: its translation has to stay under MAX_CHARS
UNIT_CJK = 50        # ... and a line in Chinese characters this long: a character there is a word
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
CLAUSE_END = re.compile(r"[,;:，、；：][\"'»”)]*$")


def cut_line(text):
    """A caption line in pieces the translator can take, at most UNIT_CHARS each (UNIT_CJK in Chinese characters):
    cut after a sentence end, else after a comma, when that leaves at least a third of the limit, else between words."""
    cjk = len(CJK.findall(text)) * 2 >= len(text)
    limit, join = (UNIT_CJK, "") if cjk else (UNIT_CHARS, " ")
    if len(text) <= limit:
        return [text]
    tokens = list(text) if cjk else text.split(" ")
    end = (lambda t: bool(re.search(r"[。！？.!?…]$", t))) if cjk else (lambda t: bool(SENTENCE_END.search(t)))
    clause = lambda t: bool(CLAUSE_END.search(t))
    out, cur = [], []
    size = lambda ts: len(join.join(ts))
    for tok in tokens:
        if cur and size(cur + [tok]) > limit:
            k = next((i for test in (end, clause) for i in range(len(cur), 0, -1)
                      if test(cur[i - 1]) and size(cur[:i]) * 3 >= limit), len(cur))
            out.append(join.join(cur[:k])); cur = cur[k:]
        cur.append(tok)
    out.append(join.join(cur))
    return [p for p in out if p]


def units(segments):
    """Caption lines as the translator gets them on route 3 (0.22): [{text, start, end}], cleaned, without the empty
    ones, in time order. A line starts at its first word and ends where its last word does (without word times:
    where it leaves the screen), never after the next line starts: lines stay on screen far longer than they are
    said. In a track with word times a line of one word has none: it ends with its word, by its length. A long line
    is cut (cut_line), its time shared by length: a sentence is never smaller than a line."""
    said = list(turn_lines(segments))
    timed = sum(bool(s.get("words")) for s in said) * 2 >= len(said) > 0
    out = []
    for s in said:
        text = clean(s["text"])
        ws = [(float(x["t"]), clean(x["w"])) for x in s.get("words") or []]
        ws = [x for x in ws if x[1]]
        if ws:
            start, end = ws[0][0], ws[-1][0] + len(ws[-1][1]) / SRC_RATE + 0.15
        else:
            start = float(s["start"])
            end = start + (len(text) / SRC_RATE + 0.15 if timed else float(s.get("duration", 0)))
        out.append({"text": text, "start": start, "end": max(end, start),
                    **({"turn": True} if s.get("turn") else {})})
    out.sort(key=lambda u: u["start"])
    for u, nxt in zip(out, out[1:]):
        u["end"] = min(u["end"], nxt["start"])
    cut = []
    for u in out:
        pieces = cut_line(u["text"])
        total, t = sum(map(len, pieces)), u["start"]
        for i, piece in enumerate(pieces):
            dt = (u["end"] - u["start"]) * len(piece) / total
            cut.append({"text": piece, "start": t, "end": t + dt,
                        **({"turn": True} if not i and u.get("turn") else {})})
            t += dt
    return cut


def drafted(units, draft):
    """Per line of `units`: YouTube's translation (`draft`: [{text, start}]) that starts while the line is said, or "".
    Matched by time, not by number: a long line of the original is cut in several, and one line of the translation
    then stands on the first of them (0.24)."""
    out, k = [[] for _ in units], 0
    for s in sorted(draft or [], key=lambda s: float(s["start"])):
        text = clean(s.get("text", ""))
        if not text or not units:
            continue
        while k + 1 < len(units) and units[k + 1]["start"] <= float(s["start"]) + 0.05:
            k += 1
        out[k].append(text)
    return [" ".join(x) for x in out]


def silences(units, stop=STOP):
    """Per line: the seconds of silence before it if the speaker stopped for `stop` or longer, else 0. A sentence
    never runs across such a silence: what follows it would be heard well before it is said."""
    out = [0]
    for prev, u in zip(units, units[1:]):
        gap = round(u["start"] - prev["end"], 1)
        out.append(gap if gap >= stop else 0)
    return out[:len(units)]


# ---- captions taken in the YouTube page by the extension (docs/spec/video-dub.md, "Субтитры со страницы") -------
PAGE_MAX = 20000                   # caption lines taken from a page: a 10-hour stream has fewer


def _lines(raw):
    out = []
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, dict):
            continue
        try:
            start, dur = float(s.get("start")), float(s.get("duration") or 0)
        except (TypeError, ValueError):
            return None
        text = s.get("text")
        if not isinstance(text, str) or not text.strip() or start < 0 or dur < 0:
            continue
        line = {"text": text.strip(), "start": start, "duration": dur}
        ws = s.get("words")
        if isinstance(ws, list) and 0 < len(ws) <= 100 and all(
                isinstance(w, dict) and isinstance(w.get("w"), str) and isinstance(w.get("t"), (int, float))
                and not isinstance(w.get("t"), bool) and w["t"] >= 0 for w in ws):
            line["words"] = [{"t": float(w["t"]), "w": w["w"]} for w in ws]   # 0.20: the time of every word
        out.append(line)
        if len(out) >= PAGE_MAX:
            break
    return out


def from_page(captions):
    """The extension's {language, auto, segments, draft?} -> a transcript as the server makes it ({segments, language,
    is_generated}, plus `draft`: YouTube's translation), or None if it makes no sense."""
    if not isinstance(captions, dict):
        return None
    lang = captions.get("language")
    segments = _lines(captions.get("segments"))
    if not isinstance(lang, str) or not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?", lang) or not segments:
        return None
    got = {"segments": segments, "language": lang, "is_generated": bool(captions.get("auto"))}
    draft = _lines(captions.get("draft"))
    if draft:
        got["draft"] = draft
    return got


def align(items, events):
    # Used only when the translator is down. YouTube moves words between its lines, so tails land in the wrong phrase.
    """YouTube's translation (timed lines) -> one text per phrase: a line goes to the last phrase starting before its
    middle (YouTube keeps the original's timing, but moves words between lines of a sentence)."""
    out = [[] for _ in items]
    starts = [p["start"] for p in items]
    for e in events or []:
        mid = e["start"] + min(e.get("duration", 0), 3) / 2
        k = 0
        for i, st in enumerate(starts):
            if st <= mid + 0.05:
                k = i
            else:
                break
        if out:
            out[k].append(e["text"])
    return [" ".join(x).strip() for x in out]
