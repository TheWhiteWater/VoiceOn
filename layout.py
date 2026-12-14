"""Timing of a pre-rendered dub (docs/spec/video-dub.md, version 2).

estimate:         how long a phrase takes at a natural pace, from its length and the language's speech rate
target_duration:  the duration to ask OmniVoice for, or None to let it speak at its own pace
place:            start times on the video timeline: on the caption when possible, never overlapping
"""

# characters per second of OmniVoice speech, measured on the bench paragraphs (bench/voices.py, 2026-12-06)
RATE = {"ru": 14.8, "en": 15.2, "zh": 5.6}
TAIL = 1.0          # the last phrase may run this far past its caption end
SLACK = 0.95        # an estimate up to 95% of the window counts as fitting (the estimate is rough)


DIGIT = {"ru": 7, "en": 5, "zh": 2}   # letters a digit takes when said ("1957": 4 characters, about 30 letters aloud)


def estimate(text, lang):
    """Seconds the text takes at the voice's own pace. 0.23: a digit counts as the letters it is said with (a zero
    as one): a phrase with numbers was estimated far too short and given too little time."""
    digits, zeros = sum(c.isdigit() for c in text), text.count("0")
    return (len(text) - digits + (digits - zeros) * DIGIT.get(lang, 6) + zeros) / RATE.get(lang, 14.0)


FASTEST = 1.7       # times the natural rate (about 25 characters a second): a clip shorter than its text at this
                    # pace was not really spoken; at 2.5 «Гоблины вымерли.» passed with 0.45 s of sound


def heard(text, seconds, lang):
    """Whether a clip of `seconds` can hold `text` (0.21). The voice now and then gives an empty or clipped sound
    for a short phrase (75 of 9276 phrases of the dubs kept by 2026-12-08, «Конечно, нет.» among them): the sentence
    was dropped without a word. Such a clip is voiced again."""
    letters = sum(c.isalnum() for c in text)
    return not letters or seconds >= max(0.15, letters / (RATE.get(lang, 14.0) * FASTEST))


def window(phrase, nxt):
    """Seconds from this phrase's start to the next one's (or to its own end plus TAIL for the last)."""
    end = nxt["start"] if nxt else phrase["end"] + TAIL
    return max(0.3, end - phrase["start"])


def target_duration(phrase, nxt, lang):
    w = window(phrase, nxt)
    return round(w, 2) if estimate(phrase["text"], lang) > w * SLACK else None


RUN_GAP = 0.3       # phrases closer than this are one run of speech: said one after another, without a pause


def runs(items):
    """[(first, last)] phrases said without a pause between them (0.21). Only a run's start and the pause after it
    are times the speaker really kept; where a sentence starts inside a run is an estimate (YouTube spreads the
    translated words evenly over a caption line)."""
    out, i, n = [], 0, len(items)
    while i < n:
        j = i
        while j + 1 < n and items[j + 1]["start"] - items[j]["end"] < RUN_GAP:
            j += 1
        out.append((i, j))
        i = j + 1
    return out


LATE = 2.0          # seconds the voice may trail the speaker inside a run of speech; the run itself ends on time
SQUEEZE = 1.5       # the most a phrase is sped up to keep time (about 22 characters a second); past that it runs late.
                    # 0.23: it is the finished recording that is sped up (segments.faster), once, from the voice's own
                    # pace. Before, the voice was asked to hurry, twice over (up to 1.69 under a limit of 1.3), and
                    # dropped words and numbers; at 2.0 «Это практически завершает картину.» came out at 33 a second


def targets(items, lengths, gap=0.1, slack=1.0, late=LATE):
    """The duration to ask the voice for, per phrase, or None for its own pace (0.21). lengths: seconds each phrase
    takes at its own pace (estimated, or measured once voiced). A run of speech has to end before the next one
    starts, and inside it the voice may be at most `late` behind the next phrase's time; a stretch that would break
    that (the phrases spoken back to back since the voice was last on time) is sped up by one share, to just fit,
    but never more than SQUEEZE times: then it runs late and the next stretch starts where it ends.
    Before, each phrase was pressed into the time to the next phrase's start: short sentences said in one breath
    were asked for 26-78 characters a second while the run as a whole fitted at a normal pace."""
    n, out = len(items), [None] * len(items)
    for i, j in runs(items):
        end = items[j + 1]["start"] if j + 1 < n else items[j]["end"] + TAIL
        a, begin, t = i, items[i]["start"], items[i]["start"]     # the stretch a.. spoken from `begin`; t: voice free
        for k in range(i, j + 1):
            if t <= items[k]["start"]:                # the voice is on time here: a new stretch
                a, begin, t = k, items[k]["start"], items[k]["start"]
            t += lengths[k] + gap
            limit = end if k == j else items[k + 1]["start"] + late
            room = max(0.3, limit - begin - gap * (k - a + 1))
            need = sum(lengths[a:k + 1])
            if need > room * slack:
                share = max(room / need, 1 / SQUEEZE)
                for x in range(a, k + 1):
                    out[x] = round(max(0.3, lengths[x] * share), 2)
                t = begin + sum(out[a:k + 1]) + gap * (k - a + 1)
                a, begin = k + 1, t
    return out


ON_TIME = 0.0       # 0.23: a recording is sped up as soon as it would run past the next phrase's start. While the
                    # voice was allowed LATE seconds first, fast speech was dubbed 2 s late throughout at the same
                    # speeds (ITKn1lpFsUk, real clips: mean delay 1.64 s against 0.03 s, 13 against 16 phrases at the limit)


def piece_speedups(items, lengths, a, b):
    """Only the runs touching [a,b) can affect this piece. Include the
    next start so the last run retains its actual time budget."""
    left, right = a, b
    while left and items[left]["start"] - items[left-1]["end"] < RUN_GAP:
        left -= 1
    while right < len(items) and items[right]["start"] - items[right-1]["end"] < RUN_GAP:
        right += 1
    return speedups(items[left:right+1], lengths[left:right+1])[a-left:b-left]


def speedups(items, lengths, gap=0.1):
    """How many times faster each phrase's recording is played to keep time (0.23); 1.0: as the voice said it.
    lengths: seconds each phrase takes at the voice's own pace."""
    fit = targets(items, lengths, gap=gap, late=ON_TIME)
    return [round(l / f, 3) if f and f < l else 1.0 for f, l in zip(fit, lengths)]


BEHIND = 1 / 3       # a translation with more than this share of its phrases late does not fit the speech (0.22.1)


def behind(items, lengths, gap=0.1):
    """The share of phrases that would start over LATE behind their time (0.22.1): the phrases laid out as the dub
    lays them out, each at its own pace (`lengths`, seconds) or sped up as far as `targets` allows. On fast speech
    without pauses a literal translation is longer than can be said: the delay grows from phrase to phrase and no
    pause takes it (ITKn1lpFsUk, YouTube's translation: 128 of 167 phrases over 2.2 s late, up to 12 s)."""
    if not items:
        return 0
    fit = targets(items, lengths, gap=gap, late=ON_TIME)
    starts = place([p["start"] for p in items], [f or l for f, l in zip(fit, lengths)], gap=gap)
    return sum(s - p["start"] > LATE * 1.1 for s, p in zip(starts, items)) / len(items)


def place(starts, durations, gap=0.0, after=None):
    # Step 5 of the dub (docs/how-dub-works.md): where each phrase's voice goes on the video timeline.
    """Each phrase at its caption start, or right after the previous one (plus gap) if that is still talking;
    never before its caption (0.19.6: the 0.18 rule that put parts of a sentence back to back, before their time,
    took a video of auto captions with no full stop for one sentence and ran up to 41 s ahead of it). A delay
    disappears at the first pause long enough to absorb it. after: where the voice placed before these phrases
    ends (0.19, one timeline for the whole video)."""
    out, free = [], float("-inf") if after is None else after
    for s, d in zip(starts, durations):
        t = max(s, free + gap if (out or after is not None) else s)
        out.append(round(t, 3))
        free = t + d
    return out


def batches(lengths, size, *, split=False):
    """Indices grouped for batch voicing: a batch costs as much as its longest phrase, so phrases of similar length
    go together (docs/spec/video-dub.md, v3). The caller puts the results back in their places."""
    order = sorted(range(len(lengths)), key=lambda i: lengths[i])
    groups = []
    for a in range(0, len(order), size):
        group = order[a:a + size]
        # One extra call only for very uneven batches. Keep at least three
        # phrases on both sides and save at least a quarter of padded work.
        if split and len(group) >= 6:
            longest = lengths[group[-1]]
            saving, cut = max((i * (longest - lengths[group[i - 1]]), i)
                              for i in range(3, len(group) - 2))
            if saving >= max(6.0, len(group) * longest * .25):
                groups.append(group[:cut])
                group = group[cut:]
        groups.append(group)
    return groups
