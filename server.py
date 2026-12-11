#!/usr/bin/env python3
"""VoiceOn's local HTTP service. Start it with .venv/bin/python server.py."""
import logging
import os
import threading
from http.server import ThreadingHTTPServer

os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

import configfile
import dubcache
import translate
from voiceon import ROOT, diagnostics, dubbing, legacy_dub, reading, render, speech
from voiceon.http import BaseModel, HTTPException, RequestHandler, Response

HOST, PORT = "127.0.0.1", int(os.environ.get("VOICEON_PORT", "3610"))
log = logging.getLogger("voiceon")
CLAUDE_MODELS = ("haiku", "sonnet", "opus")


class Config(BaseModel):
    translator: dict = {}
    dub_cache_gb: float = 0            # 0 = left as it is


def get_config():
    t = translate.settings()
    return {"translator": {"kind": t["kind"], "base_url": t.get("base_url", ""), "model": t.get("model", ""),
                           "has_key": bool(t.get("api_key"))},           # the key itself never leaves the server
            "dub_cache": {"limit_gb": dubcache.limit_gb(translate.CONFIG), "used_bytes": dubcache.used(render.DUBS)}}


def set_config(req: Config):
    t = req.translator or {}
    if not isinstance(t, dict) or (t and t.get("kind") not in translate.KINDS):
        raise HTTPException(422, "kind must be local, openai, groq, claude or agent")
    if t.get("kind") == "claude":                      # no address; the model of another translator is not Claude's
        t = {**t, "base_url": "", "model": t.get("model") if str(t.get("model") or "").lower() in CLAUDE_MODELS else ""}
    if t or req.dub_cache_gb:
        try:
            with configfile.edit(translate.CONFIG) as data:
                if t:
                    translate.store_translator(data, t)
                if req.dub_cache_gb:
                    dubcache.store_limit(data, req.dub_cache_gb)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
    if req.dub_cache_gb:
        dubbing.keep_cache()
    return get_config()


def index():
    return Response((ROOT / "test.html").read_bytes(), "text/html; charset=utf-8")


def interface_messages():
    return Response((ROOT / "extension" / "ui.js").read_bytes(), "text/javascript; charset=utf-8")


ROUTES = {
    ("GET", "/health"): (reading.health, None),
    ("POST", "/prefetch"): (reading.prefetch, reading.Prefetch),
    ("GET", "/audio/"): (reading.audio, None),
    ("POST", "/dub"): (legacy_dub.dub, legacy_dub.Dub),
    ("POST", "/dub/prepare"): (dubbing.dub_prepare, dubbing.PrepareDub),
    ("POST", "/dub/cancel"): (dubbing.dub_cancel, dubbing.DubCancel),
    ("POST", "/dub/position"): (dubbing.dub_position, dubbing.DubPosition),
    ("GET", "/dub/track"): (dubbing.dub_track, None),
    ("GET", "/dub/status"): (dubbing.dub_status, None),
    ("GET", "/dub/lines"): (dubbing.dub_lines, None),
    ("POST", "/dub/translate"): (dubbing.dub_translate, dubbing.AgentTranslation),
    ("GET", "/dub/transcript"): (dubbing.dub_transcript, None),
    ("GET", "/dub/piece"): (dubbing.dub_piece, None),
    ("POST", "/log"): (diagnostics.post_log, diagnostics.ErrorReport),
    ("GET", "/log"): (diagnostics.get_log, None),
    ("GET", "/dub/manifest"): (dubbing.dub_manifest, None),
    ("GET", "/config"): (get_config, None),
    ("POST", "/config"): (set_config, Config),
    ("POST", "/synth"): (reading.synth, reading.Synth),
    ("GET", "/"): (index, None),
    ("GET", "/ui.js"): (interface_messages, None),
}


class Handler(RequestHandler):
    routes = ROUTES


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    threading.Thread(target=speech.load_models, daemon=True, name="loader").start()
    threading.Thread(target=reading.worker, daemon=True, name="tts").start()
    threading.Thread(target=dubbing.dub_runner, daemon=True, name="dub").start()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.daemon_threads = True
    log.info("listening on http://%s:%d", HOST, PORT)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
