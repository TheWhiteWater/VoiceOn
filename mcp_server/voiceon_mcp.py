#!/usr/bin/env python3
"""VoiceOn MCP server: watch a video together with your agent (docs/spec/product.md, "Вход через MCP").

  .venv-tts/bin/python mcp_server/voiceon_mcp.py   # stdio; register it in Claude Code, Codex or any MCP client

The agent's own model translates the captions, VoiceOn voices them and lays the voice over the video; the
original and the translation stay available with phrase times, so the video can be discussed afterwards.
Talks to the local VoiceOn server (http://127.0.0.1:3610), which does the captions, voicing and mixing.
"""
import json, os, urllib.error, urllib.parse, urllib.request

from mcp.server import MCPServer

SERVER = os.environ.get("VOICEON_URL", "http://127.0.0.1:3610")

mcp = MCPServer(
    name="voiceon",
    title="VoiceOn",
    instructions=(
        "Dub a YouTube video into the user's language with a local voice, translating it yourself.\n"
        "1. dub_prepare(video, lang) starts the job. If its state becomes awaiting_translation, you translate:\n"
        "2. dub_lines(job) gives all numbered caption lines with their time and 'max', the number of\n"
        "   characters that fit the line's time on screen. Translate each line on its own into natural spoken\n"
        "   language, keeping names, code and numbers; never merge or split lines; stay under 'max'.\n"
        "3. dub_translate(job, lines=[{i, t}, ...]) returns the entire translation in one call.\n"
        "4. dub_status(job) shows voicing progress. For ready or partial audio, open VoiceOn in the YouTube player.\n"
        "   A partial result reports the number of voiced phrases. Use dub_prepare with retry=True to repair it.\n"
        "dub_transcript(video) returns the original and the translation with times, to discuss the video later."),
)


def call(path, body=None, query=None):
    url = SERVER + path + ("?" + urllib.parse.urlencode(query) if query else "")
    req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"VoiceOn {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"VoiceOn server is not running at {SERVER}: {e.reason}") from None


def video_id(video):
    """A YouTube id from an id or any YouTube link."""
    if "://" not in video and "/" not in video:
        return video
    u = urllib.parse.urlparse(video)
    q = urllib.parse.parse_qs(u.query).get("v")
    if q:
        return q[0]
    parts = [p for p in u.path.split("/") if p]
    return parts[-1] if parts else video


@mcp.tool()
def dub_prepare(video: str, lang: str = "ru", voice: str = "", translate_myself: bool = True,
                retry: bool = False) -> dict:
    """Start dubbing a YouTube video (id or link) into `lang` (ru, en, uk or zh).

    translate_myself=True: if the captions are in another language, the job waits for your translation
    (state awaiting_translation; continue with dub_lines and dub_translate). False: VoiceOn's own translator.
    voice: "omnivoice:male, low pitch" or "qwen-uk:female, middle-aged" (uk only).
    Default for Ukrainian is Qwen3 Ukrainian when installed. Explicit OmniVoice is also supported.
    Set retry=True to regenerate missing audio in a partial dub."""
    body = {"video": video_id(video), "lang": lang, "translator": "agent" if translate_myself else "api"}
    if retry:
        body["retry"] = True
    if voice:
        body["voice"] = voice
    return call("/dub/prepare", body)


@mcp.tool()
def dub_lines(job: str, start: int = 0, count: int = 0) -> dict:
    """Caption lines waiting for your translation: [{i, start (seconds in the video), text, max (characters)}]."""
    return call("/dub/lines", query={"job": job, "start": start, "count": count or "all"})


@mcp.tool()
def dub_translate(job: str, lines: list[dict]) -> dict:
    """Send translated lines: [{"i": <line number>, "t": "<translation>"}]. Returns how many remain, lines over
    their character budget (shorten and resend them if far over), and the next line number to translate."""
    return call("/dub/translate", {"job": job, "lines": lines})


@mcp.tool()
def dub_status(job: str) -> dict:
    """Stage, progress and time left. A partial dub keeps playable audio and reports done/total and an error."""
    return call("/dub/status", query={"job": job})


@mcp.tool()
def dub_transcript(video: str) -> dict:
    """The dubbed video's phrases with times: original text and the spoken translation. Use it to discuss the
    video with the user and to point at moments ("at 3:12 ...")."""
    return call("/dub/transcript", query={"video": video_id(video)})


if __name__ == "__main__":
    mcp.run("stdio")
