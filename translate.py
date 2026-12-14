"""Subtitle lines -> another language (docs/spec/video-dub.md, step 3; docs/spec/product.md, translation).

The translator is a setting (~/.config/voiceon/config.json, "translator"):
  local   an OpenAI-compatible server on this machine (llama-server, Ollama, LM Studio): nothing leaves the machine
  openai  any OpenAI-compatible service with the user's own key (OpenAI, OpenRouter, DeepSeek, Gemini, Groq...)
  groq    Groq with the key from the Station vault (GROQ_API_KEY), the author's setup
  claude  Claude Code on this machine (`claude -p`), with the person's own sign-in, no key (0.22)
  chrome  on-device Translator API in the extension (the browser supplies the translations)
  agent   an MCP client translates with its own model (handled by the server, not here)
Each video translator receives one full transcript. The answer contains sentences and the caption lines each
covers (0.22, `sentences`): caption lines are cut mid-sentence, and a line translated on its own is half a thought.
An answer that keeps coming back wrong fails the dub (Untranslated): the original is never voiced in its place.
"""
import json, logging, os, pathlib, re, shutil, subprocess, tempfile, time, urllib.error, urllib.request

from urllib.parse import urlsplit

import caption_language, configfile, layout, phrases

MODEL = os.environ.get("VOICEON_TRANSLATE_MODEL", "openai/gpt-oss-120b")
# Groq's free tier: 8000 tokens a minute per model. When MODEL is at its limit, a batch goes to the next one.
FALLBACK = os.environ.get("VOICEON_TRANSLATE_FALLBACK", "openai/gpt-oss-20b")
BATCH = 25
URL = "https://api.groq.com/openai/v1/chat/completions"
VAULT = os.environ.get("VOICEON_VAULT", "http://127.0.0.1:3500/vault/GROQ_API_KEY")
NAMES = {"ru": "Russian", "en": "English", "zh": "Chinese", "uk": "Ukrainian"}
CONFIG = pathlib.Path(os.environ.get("VOICEON_CONFIG", pathlib.Path.home() / ".config" / "voiceon" / "config.json"))
DEFAULTS = {
    "local": {"base_url": "http://127.0.0.1:3620/v1", "model": "gemma"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4.1-mini"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": MODEL},
    "claude": {"model": "haiku"},
}
KINDS = ("local", "openai", "groq", "agent", "claude", "chrome")
# Claude Code's command-line program; a server started outside a shell may not have ~/.local/bin on its PATH
CLAUDE = os.environ.get("VOICEON_CLAUDE") or shutil.which("claude") or str(pathlib.Path.home() / ".local" / "bin" / "claude")
_key = None
OLD_CONFIG = pathlib.Path.home() / ".config" / "pagereader" / "config.json"   # before the rename to VoiceOn


def _carry_over(new=CONFIG, old=OLD_CONFIG):
    """The setting made under the old name is copied to the new place once (owner-only, like the original)."""
    if new.exists() or not old.exists():
        return
    new.parent.mkdir(parents=True, exist_ok=True)
    contents = old.read_bytes()
    try:
        fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "wb") as file:
        file.write(contents)


if "VOICEON_CONFIG" not in os.environ:
    _carry_over()


def settings():
    """The translator setting, with defaults filled in: {"kind", "base_url", "model", "api_key"}."""
    config = configfile.read(CONFIG)
    if config.get("chatgpt_model"):
        return {"kind":"chatgpt", "model":config["chatgpt_model"]}
    t = config.get("translator")
    if not isinstance(t, dict) or t.get("kind") not in KINDS:
        return {"kind": "local", **DEFAULTS["local"]}
    return {**DEFAULTS.get(t["kind"], {}), **{k: v for k, v in t.items() if v not in (None, "")}}


def provider_origin(url):
    """Credential scope includes the scheme, host and effective port."""
    if not isinstance(url, str):
        raise ValueError("The API address must be a URL.")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
        raise ValueError("Enter an HTTP(S) API address without embedded credentials.")
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    return parsed.scheme, parsed.hostname, port


def store_translator(cfg, values):
    kind = values.get("kind")
    if kind not in KINDS:
        raise ValueError("Unknown translator.")
    for name in ("base_url", "api_key", "model"):
        if name in values and not isinstance(values[name], str):
            raise ValueError(f"{name} must be a string.")
    saved = {"kind": kind, "base_url": "", "model": values.get("model", ""), "api_key": ""}
    if kind in ("local", "openai"):
        url = values.get("base_url", "").strip() or DEFAULTS[kind]["base_url"]
        origin = provider_origin(url)
        saved["base_url"] = url
        key_value = "" if values.get("clear_api_key") else values.get("api_key", "")
        old = cfg.get("translator")
        if (not key_value and not values.get("clear_api_key") and isinstance(old, dict)
                and old.get("kind") == kind and old.get("api_key")):
            try:
                old_origin = provider_origin(old.get("base_url") or DEFAULTS[kind]["base_url"])
            except ValueError:
                old_origin = None
            if origin == old_origin:
                key_value = old["api_key"]
        saved["api_key"] = key_value
    if kind == "local" and values.get("managed") is True:
        saved = dict(kind="local", managed=True, model="gemma-4-12b-it", base_url="", api_key="")
    cfg.pop("chatgpt_model", None)
    cfg["translator"] = saved


def save_settings(values):
    """Save a provider directly, using the same credential rules as the configuration API."""
    with configfile.edit(CONFIG) as cfg:
        store_translator(cfg, values)


def key():
    global _key
    if _key is None:
        _key = json.load(urllib.request.urlopen(VAULT, timeout=5))["value"]
    return _key


def salvage(text):
    """Numbered lines out of a reply whose wrapper is broken (a missing closing brace, a cut-off end): every
    complete {"i": .., "t": ..} object is kept."""
    dec, out, pos = json.JSONDecoder(), [], 0
    while (pos := text.find("{", pos)) >= 0:
        try:
            obj, end = dec.raw_decode(text, pos)
        except ValueError:
            pos += 1
            continue
        if isinstance(obj, dict) and "i" in obj and "t" in obj:
            out.append(obj)
            pos = end
        else:
            pos += 1
    return out


def parse_reply(text, n=None):
    """The model's answer -> list of lines, or None. Accepts {"lines": [...]} or a bare list, fenced or not.
    With n: numbered lines ({"i": 3, "t": "..."}) are put at their places, a line the model dropped is None."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(text)
    except ValueError:
        data = salvage(text)
        if not data:
            return None
    if isinstance(data, dict):
        data = data.get("lines")
    if not isinstance(data, list):
        return None
    if n and data and all(isinstance(x, dict) for x in data):
        out = [None] * n
        for x in data:
            try:
                i = int(x.get("i")) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= i < n and isinstance(x.get("t"), str):
                out[i] = x["t"]
        return out
    return [str(x) for x in data]


def chat(lines, target, budgets=None):
    """One batch through the configured translator."""
    st = settings()
    if st["kind"] == "chatgpt":
        raise RuntimeError("ChatGPT is restricted to the personal video player")
    if st.get("managed") and st["kind"] == "local":
        return parse_reply(complete(_line_prompt(lines, target, budgets), provider=st), len(lines))
    if st["kind"] == "groq":
        return groq_chat(lines, target, budgets)
    if st["kind"] == "chrome":
        raise RuntimeError("Chrome Translator requires the VoiceOn browser extension")
    if st["kind"] == "agent":
        raise RuntimeError("the agent translates over MCP, not here")
    if st["kind"] == "claude":
        return parse_reply(claude_cli(_line_prompt(lines, target, budgets), st.get("model")), len(lines))
    url = st["base_url"].rstrip("/") + "/chat/completions"
    return _ask(st["model"], lines, target, budgets, url=url, api_key=st.get("api_key") or None,
                json_mode=st["kind"] != "local")


def _groq(call):
    """call(model) on Groq's models in turn; when every one is at its limit, wait as Groq tells."""
    models = [MODEL] + ([FALLBACK] if FALLBACK and FALLBACK != MODEL else [])
    for attempt in range(4):
        for model in models:
            try:
                return call(model)
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
                wait = float(e.headers.get("retry-after") or 2 ** attempt)
        time.sleep(min(30, wait))                 # every model at its limit: wait as Groq tells
    raise RuntimeError("Groq rate limit")


def groq_chat(lines, target, budgets=None):
    return _ask(MODEL, lines, target, budgets, api_key=key())


def claude_cli(prompt, model=None, timeout=600):
    """One prompt through Claude Code on this machine, the answer as text (0.22). The captions are someone else's
    text, so the model gets no tools; no settings, hooks or MCP servers are loaded, nothing is kept of the session,
    and it runs outside the project (else the project's CLAUDE.md would be read). A failure is an error, never an
    empty translation. The timeout applies to the entire transcript."""
    argv = [CLAUDE, "-p", "--model", model or DEFAULTS["claude"]["model"], "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--setting-sources", "",
            "--system-prompt", "You translate video captions for dubbing. Answer with JSON only."]
    r = subprocess.run(argv, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=tempfile.gettempdir())
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"claude exited {r.returncode}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def complete(prompt, *, provider=None):
    """Use a consistent provider across a batch, even if preferences change mid-request."""
    st = provider if provider is not None else settings()
    if st["kind"] == "chatgpt":
        from voiceon import chatgpt
        if not st.get("_personal") or settings() != {"kind":"chatgpt","model":st["model"]}:
            raise chatgpt.Failure("disconnected")
        return chatgpt.complete(prompt, st["model"])
    if st["kind"] == "chrome":
        raise RuntimeError("Chrome Translator requires the VoiceOn browser extension")
    if st["kind"] == "agent":
        raise RuntimeError("the agent translates over MCP, not here")
    if st["kind"] == "claude":
        return claude_cli(prompt, st.get("model"))
    if st["kind"] == "groq":
        return _post(MODEL, prompt, api_key=key())
    if st.get("managed") and st["kind"] == "local":
        from voiceon import gemma
        return gemma.complete(prompt)
    return _post(st["model"], prompt, url=st["base_url"].rstrip("/") + "/chat/completions",
                 api_key=st.get("api_key") or None, json_mode=st["kind"] != "local")


def _line_prompt(lines, target, budgets=None):
    # Step 3 of the dub (docs/how-dub-works.md). The flaw is here: the model gets phrases that are often half a
    # sentence and must translate each one on its own; the result is matched back by number, not by meaning.
    # numbered, because the lines are cut mid-sentence and the model likes to merge them; "max" is the number of
    # characters that can be spoken in the line's time on screen (dubbing): stay under it, shorten if needed
    # 0.17 («Стыки»): with the seconds the speaker takes for the line, so the translation is made to take as long
    secs = lambda b: round(b / (layout.RATE.get(target, 14.0) * layout.SLACK), 1)
    numbered = [{"i": i + 1, "t": t, **({"sec": secs(budgets[i]), "max": budgets[i]} if budgets else {})}
                for i, t in enumerate(lines)]
    prompt = (f"Translate these numbered video subtitle lines into natural spoken {NAMES.get(target, target)}. They "
              "are consecutive pieces of speech, often cut mid-sentence: keep the meaning across lines, but translate "
              "each line on its own and never merge or split lines. Translate every word; keep names, product names, "
              f'code and numbers as they are. Answer with a JSON object {{"lines": [{{"i": 1, "t": "..."}}, ...]}} '
              f"with all {len(lines)} lines."
+ (' This is for dubbing, spoken over the video: each line has "sec", the seconds the speaker takes for it, '
                 'and "max", the characters that can be spoken in that time. Make each translation take about as long '
                 'as the original when spoken: close to its "sec", never over its "max"; rephrase more concisely where '
                 "the literal translation would be longer." if budgets else "")
              + "\n" + json.dumps(numbered, ensure_ascii=False, separators=(",", ":")))
    return prompt


def _ask(model, lines, target, budgets=None, url=URL, api_key=None, json_mode=True):
    return parse_reply(_post(model, _line_prompt(lines, target, budgets), url, api_key, json_mode), len(lines))


def _post(model, prompt, url=URL, api_key=None, json_mode=True):
    """One prompt to an OpenAI-compatible chat service, the answer as text."""
    body = {"model": model, "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if model.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"
    headers = {"Content-Type": "application/json", "User-Agent": "VoiceOn"}
    req = urllib.request.Request(url, json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(), headers)
    if api_key:
        req.add_unredirected_header("Authorization", f"Bearer {api_key}")
    r = json.load(urllib.request.urlopen(req, timeout=600))
    return r["choices"][0]["message"]["content"]


# batches in flight: llama-server -np 2; Groq has a token limit; each Claude request is its own process
PARALLEL = {"chatgpt": 2, "local": 2, "openai": 4, "groq": 1, "claude": 12}


PROBE = {"uk": "Доброго ранку, як справи?", "en": "Good morning, how are you today?", "zh": "早上好，你今天好吗？", "ru": "Доброе утро, как у вас дела?"}
SCRIPT = {"uk": re.compile(r"[А-ЩЬЮЯа-щьюяЄєІіЇїҐґ]"), "ru": re.compile(r"[А-Яа-яЁё]"), "zh": re.compile(r"[\u4e00-\u9fff]"), "en": re.compile(r"[A-Za-z]")}


def check(target, chat=chat, source="en"):
    """0.20.1: before a dub, one short line through the translator. None if it comes back translated into `target`,
    else why not. A translator that was down left dubs voiced in the original language and kept as translated."""
    probe = PROBE.get(source if source != target else "en", PROBE["en"])
    try:
        got = chat([probe], target)
    except Exception as e:                                  # noqa: BLE001 — any failure means no translation
        return f"{type(e).__name__}: {e}"[:200]
    text = (got[0] if got else None) or ""
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        return "the translator gave back nothing"
    if text == probe.strip() or (target in SCRIPT and not SCRIPT[target].search(text)):
        return f"the translator did not translate into {target}: {text[:60]!r}"
    return None


class Untranslated(RuntimeError):
    """The translator did not translate some lines. 0.21 («Маршруты», rule 4): nothing is voiced in their place.
    Before, such lines were read in the original language and the dub was kept as a translated one."""


def whole_batch(chat, chunk, target, budgets=None, tries=3, first=0):
    """One batch with every line translated, or Untranslated. A line the model dropped is asked for again, alone
    with the others it dropped; an answer of the wrong length or an error counts as a try."""
    got, why = [None] * len(chunk), "the answer had the wrong number of lines"
    for _ in range(tries):
        todo = [k for k, g in enumerate(got) if not g]
        if not todo:
            break
        part = [chunk[k] for k in todo]
        try:
            r = chat(part, target, [budgets[k] for k in todo]) if budgets else chat(part, target)
        except Exception as e:                            # noqa: BLE001 — a batch that fails is tried again
            logging.getLogger("translate").warning("batch %d failed: %s", first, e)
            why, r = f"{type(e).__name__}: {e}"[:200], None
        if r and len(r) == len(part):
            for k, t in zip(todo, r):
                if isinstance(t, str) and t.strip():
                    got[k] = t.strip()
            why = "the translator left lines out"
    missing = [first + k + 1 for k, g in enumerate(got) if not g]
    if missing:
        logging.getLogger("translate").warning("lines %s not translated after %d tries", missing[:5], tries)
        raise Untranslated(f"{len(missing)} lines from {missing[0]} not translated after {tries} tries: {why}")
    return got


# ---- route 3 by whole sentences (docs/spec/video-dub.md, «Маршрут 3: перевод по предложениям», 0.22) ---------------
BATCH_LINES = 40     # caption lines in one request
EDGE = 10            # a request ends at the longest pause among its last so many lines


def sentence_batches(units, size=BATCH_LINES, edge=EDGE):
    """[(a, b)]: the lines of each request. A request ends where the speaker pauses longest among its last `edge`
    lines, so a sentence is rarely cut by the edge of a request."""
    out, a, n = [], 0, len(units)
    while n - a > size:
        b = max(range(a + size - edge + 1, a + size + 1), key=lambda k: (units[k]["start"] - units[k - 1]["end"], k))
        out.append((a, b)); a = b
    if a < n:
        out.append((a, n))
    return out


DRAFTS = ("claude",)       # the translators that correct YouTube's translation (0.24); the others leave it as it is
DRAFT = ('Some lines also have "y": YouTube\'s machine translation, made line by line, so a sentence that runs over '
         'two lines is broken in it and some words are wrong. A "y" may also cover the lines after it that have '
         'none. Use it as a draft: keep what is right, fix what is wrong. The original "t" is the truth.\n')


def sentence_prompt(part, target, gaps, drafts=None, *, compact=False):
    """The request for lines `part`; gaps: per line, the silence before it (phrases.silences), 0 for none; drafts:
    per line, YouTube's translation that starts on it or "" (phrases.drafted, 0.24)."""
    drafts = drafts if drafts and any(drafts) else None
    rate = round(layout.RATE.get(target, 14.0))
    lines = []
    for k, u in enumerate(part):
        on = part[k + 1]["start"] if k + 1 < len(part) and not gaps[k + 1] else u["end"]   # till the next line is said
        lines.append({"i": k + 1, "t": u["text"], "s": round(max(0.1, on - u["start"]), 1),
                      **({"turn": 1} if u.get("turn") else {}),
                      **({"gap": gaps[k]} if gaps[k] else {}),
                      **({"y": drafts[k]} if drafts and drafts[k] else {})})
    return ("These are the caption lines of a video, numbered, in order: pieces of speech cut at arbitrary places, often "
            f"without punctuation. Make the dubbing script in natural spoken {NAMES.get(target, target)}: join the "
            "lines into whole sentences and translate each sentence as a whole. Translate everything that is said and "
            "add nothing; keep names, product names, code and numbers as they are.\n"
            "Restore punctuation and keep distinct replies separate, including one-word interruptions. "
            + ('A line with "turn":1 starts a new speaker turn. Never merge it with previous lines. '
               'Never output speaker labels or >>. ' if any(u.get("turn") for u in part) else "")
            + ('If a single caption contains several clear speakers, keep its single ID and use a JSON '
               'array of translated replies instead of a string for t, e.g. [3,3,["Ready?","Yes."]]. '
               'Do not guess names or invent replies. ' if compact else "")
            + (DRAFT if drafts else "") +
            "Rules:\n"
            '- An entry is one sentence: the lines "from".."to" and "t", their translation. Every line belongs to '
            f"exactly one entry; the entries are in order and cover lines 1..{len(part)} with none left out.\n"
            '- A line with "gap" follows that many seconds of silence: it always starts a new entry.\n'
            '- "s" is the seconds the speaker takes for the line. An entry is spoken over the video in the time of '
            f"its lines, at about {rate} characters a second: where the literal translation would be longer, say it "
            "more concisely, keeping the meaning.\n"
            f"- An entry is at most {phrases.MAX_CHARS} characters and about {round(phrases.LONGEST_RUN)} seconds of "
            "lines: split a longer sentence at a clause boundary.\n"
            + ('Every line is separate. Return exactly one entry per line, with "from" equal to "to".\n'
               if all(gaps[1:]) else "")
            + ('Return JSON only. Each entry is [from,to,t]. Example: {"sentences":[[1,1,"..."]]}\n'
               if compact else 'Answer with JSON only: {"sentences": [{"from": 1, "to": 1, "t": "..."}, ...]}\n')
            + json.dumps(lines, ensure_ascii=False, separators=(",", ":")))


def dialogue_rows(units, gaps, drafts):
    """Assign timed phrases before translation so a reply has its own ID in the full-script request."""
    rows, spans = [], []
    for i, unit in enumerate(units):
        if (not rows or unit.get("turn") or gaps[i] or phrases.SENTENCE_END.search(rows[-1]["t"])
                or unit["end"] - units[spans[-1][0]]["start"] > phrases.LONGEST_RUN
                or len(rows[-1]["t"]) + 1 + len(unit["text"]) > phrases.UNIT_CHARS):
            spans.append((i, i))
            rows.append({"i": len(rows) + 1, "t": unit["text"], **({"turn": 1} if unit.get("turn") else {})})
        else:
            spans[-1] = (spans[-1][0], i)
            rows[-1]["t"] += " " + unit["text"]
        rows[-1]["s"] = round(max(.1, unit["end"] - units[spans[-1][0]]["start"]), 1)
        if drafts and drafts[i]:
            rows[-1]["y"] = (rows[-1].get("y", "") + " " + drafts[i]).strip()
    return rows, spans


def dialogue_prompt(rows, target):
    return (f"Translate this entire dialogue into natural spoken {NAMES.get(target, target)}. "
            "Read all rows for context. Each numbered row is already timed for dubbing (s = seconds). "
            "Translate each row exactly once, including one-word replies. Keep names, numbers and meaning. "
            "Do not move speech between rows. Never write speaker labels or >>. "
            "If one row contains several speakers, return their replies as an array of strings for that row. "
            + (DRAFT if any("y" in row for row in rows) else "") +
            'Return only {"sentences":[[1,1,"translation"],[2,2,"translation"]]}. '
            f"Both numbers must equal the input row ID, in order, for all {len(rows)} rows.\n"
            + json.dumps(rows, ensure_ascii=False, separators=(",", ":")))


def parse_sentences(text):
    """The model's answer -> [{"from", "to", "t"}], or None. Accepts the object asked for, fenced or with words
    around it, and one whose wrapper is broken (every whole entry is kept)."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        data = json.loads(text)
        data = data.get("sentences") if isinstance(data, dict) else data
    except ValueError:
        dec, data, pos = json.JSONDecoder(), [], 0
        while (pos := text.find("{", pos)) >= 0:
            try:
                obj, end = dec.raw_decode(text, pos)
            except ValueError:
                pos += 1
                continue
            if isinstance(obj, dict) and isinstance(obj.get("sentences"), list):
                data = obj["sentences"]
                break
            if isinstance(obj, dict) and {"from", "to", "t"} <= set(obj):
                data.append(obj); pos = end
            else:
                pos += 1
    if isinstance(data, list) and data and all(isinstance(x, list) and len(x) == 3 for x in data):
        return [{"from": a, "to": b, "t": text} for a, b, text in data]
    if not isinstance(data, list) or not data or not all(isinstance(x, dict) for x in data):
        return None
    return data


def unpack_replies(entries):
    """Normalize the optional single-caption dialogue form before ordinary validation."""
    for e in entries or []:
        e.pop("_replies", None)
        replies = e.get("t")
        if not isinstance(replies, list):
            continue
        if (e.get("from") != e.get("to") or not 2 <= len(replies) <= 12
                or not all(isinstance(x, str) and x.strip() for x in replies)):
            return None
        e["_replies"] = [x.strip() for x in replies]
        e["t"] = " ".join(e["_replies"])
    return entries


def sentence_fault(entries, part, gaps, target):
    """Why the answer `entries` for lines `part` cannot be voiced, or None if it can."""
    if not entries:
        return "the answer is not the JSON asked for"
    nxt, n = 1, len(part)
    for e in entries:
        a, b, t = e.get("from"), e.get("to"), e.get("t")
        if not (isinstance(a, int) and isinstance(b, int)) or isinstance(a, bool) or a != nxt or not a <= b <= n:
            return f"line {nxt} is not in exactly one entry, in order"
        if not isinstance(t, str) or not t.strip():
            return f"the entry of lines {a}-{b} has no translation"
        if len(t.strip()) > phrases.MAX_CHARS:
            return f"the entry of lines {a}-{b} is {len(t.strip())} characters, over {phrases.MAX_CHARS}"
        if ">>" in t or any(part[k].get("turn") for k in range(a, b)):
            return f"the entry of lines {a}-{b} contains or crosses a speaker change"
        if any(gaps[k] for k in range(a, b)):          # lines a+1..b, 0-based a..b-1
            return f"the entry of lines {a}-{b} runs across a silence (a line with \"gap\")"
        nxt = b + 1
    if nxt != n + 1:
        return f"line {nxt} is not in exactly one entry, in order"
    script = SCRIPT.get(target)
    if script and sum(bool(script.search(e["t"])) for e in entries) < 0.8 * len(entries):
        return f"the entries are not in {NAMES.get(target, target)}"
    same = sum(e["t"].strip().casefold() == " ".join(u["text"] for u in part[e["from"] - 1:e["to"]]).casefold()
               for e in entries)
    if same * 2 >= len(entries):
        return "the entries are the original text, not a translation"
    return None


def sentences(units, target, complete=None, size=BATCH_LINES, parallel=None, tries=3, drafts=None,
              *, on_prefix=None, check_stop=None, compact=False):
    """Caption lines (phrases.units) -> whole translated sentences [{"a", "b", "text"}]: lines a..b (0-based,
    inclusive) of `units` say what `text` says in `target`. Every line is in exactly one sentence, in order. An
    answer that breaks a rule (sentence_fault) or a failing translator is asked again, `tries` times in all; then
    Untranslated: the dub fails and nothing is voiced in place of the translation."""
    log = logging.getLogger("translate")
    if complete is None:
        complete = globals()["complete"]
        st = settings()
        parallel = parallel or int(st.get("parallel") or PARALLEL.get(st["kind"], 1))
    gaps = phrases.silences(units)

    def one(rng):
        a, b = rng
        part, g = units[a:b], gaps[a:b]
        why = ""
        for attempt in range(tries):
            prompt = sentence_prompt(part, target, g, drafts[a:b] if drafts else None,
                                     compact=compact and attempt == 0)
            if check_stop:
                check_stop()
            try:
                got = parse_sentences(complete(prompt if not why else
                                               f"Your previous answer was rejected: {why}. Follow the rules exactly.\n{prompt}"))
                why = sentence_fault(got, part, g, target)
            except Exception as e:                        # noqa: BLE001 — a failing translator is tried again
                from voiceon.chatgpt import Failure
                if isinstance(e, Failure):
                    raise Untranslated(str(e)) from e
                why = f"{type(e).__name__}: {e}"[:200]
            if not why:
                return [{"a": a + e["from"] - 1, "b": a + e["to"] - 1, "text": e["t"].strip()} for e in got]
            log.warning("lines %d-%d: %s", a + 1, b, why)
        raise Untranslated(f"lines {a + 1}-{b} not translated after {tries} tries: {why}")

    # Keep the usual batch size after a single short opening request. Avoid
    # fragmenting short videos. A serial translator still runs one request at a time.
    early = on_prefix and len(units) > size >= 15
    if early:
        end = max(range(10, 16), key=lambda k: (units[k]["start"] - units[k - 1]["end"], k))
        ranges = [(0, end)] + [(a + end, b + end) for a, b in sentence_batches(units[end:], size)]
    else:
        ranges = sentence_batches(units, size)
    if (not early and (parallel or 1) <= 1) or len(ranges) <= 1:
        return [x for r in ranges for x in one(r)]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(parallel or 1) as pool:
        jobs = [pool.submit(one, r) for r in ranges]
        try:
            out = []
            for i, job in enumerate(jobs):
                out.extend(job.result())
                # The renderer consumes only ordered, validated text. Coalesce
                # already completed batches and keep the last one for final layout.
                if early and i + 1 < len(jobs) and not jobs[i + 1].done():
                    on_prefix(out)
            return out
        finally:
            for job in jobs:
                job.cancel()


def sentences_cached(units, video, captions_lang, target, cache, complete=None, drafts=None, *, provider=None,
                     check_stop=None):
    """`sentences` for a dub, kept in `cache`: another voice of the same video does not translate it again. Kept only
    when every line was translated, reused only for the same lines and translator. A correction of YouTube's
    translation (`drafts`) is kept in a file of its own, apart from the translation from scratch."""
    st = (provider or settings()) if complete is None else {"kind": "test", "model": ""}
    who, source = f"{st['kind']}:{st.get('model', '')}", [u["text"] for u in units]
    who += ":full-v1"
    turns = [i for i, u in enumerate(units) if u.get("turn")]
    timing = [[u["start"], u["end"]] for u in units]
    drafts = drafts if drafts and any(drafts) else None
    path = pathlib.Path(cache) / f"{video}.{captions_lang}.{target}{'.youtube' if drafts else ''}.sentences.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if (data["source"] == source and data["by"] == who and
                data.get("turns", []) == turns and data.get("timing") == timing and data.get("drafts") == drafts and
                not caption_language.mismatch([x["text"] for x in data["sentences"]], target)):
            return data["sentences"]
    except (OSError, ValueError, KeyError):
        pass
    if not units:
        return []
    if complete is None:
        from functools import partial
        complete = partial(globals()["complete"], provider=st)
    gaps = phrases.silences(units)
    spans = None
    if turns:
        rows, spans = dialogue_rows(units, gaps, drafts)
        prompt = dialogue_prompt(rows, target)
    else:
        prompt = sentence_prompt(units, target, gaps, drafts, compact=True)
    if check_stop:
        check_stop()
    started = time.monotonic()
    log = logging.getLogger("translate")
    log.info("%s full transcript: %d lines, %d prompt characters", st["kind"], len(units), len(prompt))
    try:
        answer = complete(prompt)
    except Exception as exc:
        from voiceon.chatgpt import Failure
        if isinstance(exc, Failure):
            reason = str(exc)
        elif isinstance(exc, urllib.error.HTTPError):
            reason = {401: "api_auth", 403: "api_auth", 429: "rate"}.get(exc.code, "api_http")
        elif isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) or isinstance(getattr(exc, "reason", None), TimeoutError):
            reason = "timeout"
        elif isinstance(exc, (urllib.error.URLError, ConnectionError)):
            reason = "local_unreachable" if st["kind"] == "local" else "api_unreachable"
        else:
            reason = type(exc).__name__
        raise Untranslated(reason) from exc
    if check_stop:
        check_stop()
    entries = parse_sentences(answer) if isinstance(answer, str) else None
    entries = unpack_replies(entries)
    if spans and entries:
        for i, entry in enumerate(entries, 1):
            if (i > len(spans) or type(entry.get("from")) is not int or type(entry.get("to")) is not int
                    or entry["from"] != i or entry["to"] != i):
                entries = None
                break
            a, b = spans[i - 1]
            entry.update({"from": a + 1, "to": b + 1})
    fault = sentence_fault(entries, units, gaps, target)
    if fault:
        log.warning("%s full transcript rejected: %s", st["kind"], fault)
        raise Untranslated("invalid_script")
    out = [{"a": e["from"] - 1, "b": e["to"] - 1, "text": e["t"].strip(),
            **({"replies": e["_replies"]} if "_replies" in e else {})} for e in entries]
    if caption_language.mismatch([x["text"] for x in out], target):
        raise Untranslated("wrong_language")
    log.info("%s full transcript validated in %.2fs: %d sentences", st["kind"], time.monotonic()-started, len(out))
    if check_stop:
        check_stop()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"source": source, "by": who, "sentences": out, "turns": turns, "timing": timing, "drafts": drafts}, ensure_ascii=False), encoding="utf-8")
    return out


def translate_batches(lines, target, chat=chat, batch=BATCH, tries=3, budgets=None, parallel=None):
    """(first line index, translated lines) per batch of `batch`, in order, each as soon as it and the ones before it
    are done; `parallel` batches are in flight at once (by default as the translator allows). A batch the translator
    does not translate raises Untranslated."""
    if parallel is None:
        st = settings()
        parallel = int(st.get("parallel") or PARALLEL.get(st["kind"], 1)) if chat is globals()["chat"] else 1

    def one(i):
        return whole_batch(chat, lines[i:i + batch], target, budgets[i:i + batch] if budgets else None, tries, i)

    starts = range(0, len(lines), batch)
    if parallel <= 1:
        for i in starts:
            yield i, one(i)
        return
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(parallel) as pool:
        futures = [(i, pool.submit(one, i)) for i in starts]
        for i, f in futures:
            yield i, f.result()


def translate_lines(lines, target, chat=chat, batch=BATCH, tries=3, budgets=None, parallel=None):
    """Lines in batches of `batch`, `parallel` batches at once (by default as the translator allows), in order."""
    return [x for _, part in translate_batches(lines, target, chat, batch, tries, budgets, parallel) for x in part]


def translate_stream(lines, video, captions_lang, target, budgets, cache, chat=chat):
    """translate_batches for a dub, kept in `cache` (docs/spec/video-dub.md): a new voice or a second dub of the
    video does not translate it again. Kept only when every line was translated (else Untranslated), reused only for the same
    lines, budgets and translator. Yields (first index, lines) in order; a kept translation comes as one piece."""
    st = settings() if chat is globals()["chat"] else {"kind": "test", "model": ""}
    who = f"{st['kind']}:{st.get('model', '')}"
    path = pathlib.Path(cache) / f"{video}.{captions_lang}.{target}.dub.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["source"] == lines and data["budgets"] == budgets and data["by"] == who:
            yield 0, data["lines"]
            return
    except (OSError, ValueError, KeyError):
        pass
    out = []
    for i, part in translate_batches(lines, target, chat=chat, budgets=budgets):
        out += part
        yield i, part
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"source": lines, "budgets": budgets, "by": who, "lines": out}, ensure_ascii=False),
                    encoding="utf-8")


def translate_cached(lines, video, captions_lang, target, budgets, cache, chat=chat):
    """translate_stream, all at once."""
    return [x for _, part in translate_stream(lines, video, captions_lang, target, budgets, cache, chat)
            for x in part]


class Lazy:
    """A dub's translation on demand (docs/spec/video-dub.md, version 6): batches of `batch` lines, the one holding
    the line in focus first (where the viewer is), then the ones after it, then those skipped; `parallel` at once.
    get(a, b) waits for lines a..b-1, or raises Untranslated once a batch could not be translated: the dub fails,
    the original is never voiced in its place. Kept in `cache` like translate_stream, once every line was translated."""

    def __init__(self, lines, video, captions_lang, target, budgets, cache, chat=chat, batch=BATCH, parallel=None,
                 tries=3):
        import threading
        self.lines, self.target, self.budgets, self.chat = list(lines), target, list(budgets), chat
        self.batch, self.tries, self.error = batch, tries, None
        st = settings() if chat is globals()["chat"] else {"kind": "test", "model": ""}
        self.who = f"{st['kind']}:{st.get('model', '')}"
        if parallel is None:
            parallel = int(st.get("parallel") or PARALLEL.get(st["kind"], 1)) if chat is globals()["chat"] else 1
        self.path = pathlib.Path(cache) / f"{video}.{captions_lang}.{target}.dub.json"
        self.texts = [None] * len(self.lines)
        self.cond = threading.Condition()
        self.started, self.failed, self.at, self.threads = set(), [], 0, []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data["source"] == self.lines and data["budgets"] == self.budgets and data["by"] == self.who:
                self.texts = list(data["lines"])
                return
        except (OSError, ValueError, KeyError):
            pass
        self.parallel = max(1, parallel)

    def _run(self):
        """The translators start on the first focus() or get(): where to begin is known by then."""
        if self.threads or all(t is not None for t in self.texts):
            return
        import threading
        for _ in range(self.parallel):
            th = threading.Thread(target=self._work, daemon=True)
            th.start()
            self.threads.append(th)

    def focus(self, i):
        with self.cond:
            self.at = max(0, min(int(i), max(0, len(self.lines) - 1)))
            self._run()

    def _pick(self):
        starts = list(range(0, len(self.lines), self.batch))
        first = self.at // self.batch * self.batch
        for i in [s for s in starts if s >= first] + [s for s in starts if s < first]:
            if i not in self.started:
                return i
        return None

    def _work(self):
        while True:
            with self.cond:
                i = self._pick()
                if i is None or self.error:
                    break
                self.started.add(i)
            try:
                out = whole_batch(self.chat, self.lines[i:i + self.batch], self.target,
                                  self.budgets[i:i + self.batch], self.tries, i)
            except Untranslated as e:
                with self.cond:
                    self.error = str(e)
                    self.cond.notify_all()
                return
            with self.cond:
                self.texts[i:i + len(out)] = out
                self.cond.notify_all()
        with self.cond:
            if all(t is not None for t in self.texts) and not self.error and not getattr(self, "kept", False):
                self.kept = True
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps({"source": self.lines, "budgets": self.budgets, "by": self.who,
                                                 "lines": self.texts}, ensure_ascii=False), encoding="utf-8")

    def get(self, a, b):
        with self.cond:
            self._run()
            self.cond.wait_for(lambda: self.error or all(t is not None for t in self.texts[a:b]))
            if not all(t is not None for t in self.texts[a:b]):
                raise Untranslated(self.error)
            return list(self.texts[a:b])

    def wait(self):
        """Until every batch is done (and the translation kept, if it can be)."""
        for th in self.threads:
            th.join()
