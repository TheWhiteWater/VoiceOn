"""TubeBridge caption retrieval, disk caches and the optional transcript corpus."""
import json
import logging
import os
import pathlib
import subprocess
import sys

from . import ROOT

log = logging.getLogger("voiceon")


TUBEBRIDGE = pathlib.Path(os.environ.get("TUBEBRIDGE_DIR", pathlib.Path.home() / "Workspace/BrainOps/MCP/tube-bridge"))
# TubeBridge runs in its own environment, so it is called as a process: one JSON line out
TB_SCRIPT = """
import json, sys
sys.path.insert(0, sys.argv[1])
from tube_bridge.youtube import transcript as tr
segs, code, gen = tr.get_transcript(sys.argv[2], sys.argv[3] or None)
print(json.dumps({"segments": segs, "language": code, "is_generated": gen}))
"""
transcripts = {}                   # (video, lang) -> TubeBridge result, for the life of the server


CAPTIONS = ROOT / "cache" / "captions"


def tubebridge(video, lang):
    """Captions through TubeBridge: the tube-bridge package in this environment (pip install tube-bridge), or a
    TubeBridge checkout with its own environment (TUBEBRIDGE_DIR), called as a process. Kept on disk, and so is
    "this video has none": YouTube throttles repeated requests (a 90 s wait, 2026-12-06), a second dub asks it nothing."""
    key = (video, lang or "")
    if key in transcripts:
        return transcripts[key]
    saved = CAPTIONS / f"{video}.{lang or 'any'}.json"
    if saved.exists():
        got = json.loads(saved.read_text())
        if got.get("none"):
            raise RuntimeError(f"No transcript found for video {video} (remembered)")
        transcripts[key] = got
        return got
    try:
        try:
            from tube_bridge.youtube import transcript as tbt
        except ImportError:
            tbt = None
        if tbt is not None and not (TUBEBRIDGE / ".venv").exists():
            try:
                segs, code, gen = tbt.get_transcript(video, lang or None)
            except Exception as e:
                raise RuntimeError(f"{type(e).__name__}: {e}") from e
            got = {"segments": segs, "language": code, "is_generated": gen}
        else:
            py = TUBEBRIDGE / ".venv" / "bin" / "python"
            r = subprocess.run([str(py), "-c", TB_SCRIPT, str(TUBEBRIDGE), video, lang or ""],
                               capture_output=True, text=True, timeout=90)
            if r.returncode:
                raise RuntimeError((r.stderr.strip().splitlines() or ["TubeBridge failed"])[-1][:300])
            got = json.loads(r.stdout.strip().splitlines()[-1])
    except RuntimeError as e:
        if "No transcript found" in str(e) or "TranscriptsDisabled" in str(e):   # an answer, not a hiccup: keep it
            CAPTIONS.mkdir(parents=True, exist_ok=True)
            saved.write_text(json.dumps({"none": True}))
        raise
    CAPTIONS.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(got, ensure_ascii=False))
    transcripts[key] = got
    return got

TRANSLATIONS = ROOT / "cache" / "translations"


def remember_video(video):
    """Keep the video's transcript in the TubeBridge corpus "voiceon", so an agent can find and discuss it
    later; the translation with phrase times is in the dub's manifest (dub_transcript)."""
    py = TUBEBRIDGE / ".venv" / "bin" / "python"
    if not py.exists():
        py = pathlib.Path(sys.executable)          # tube-bridge installed in this environment
    code = ("import asyncio, sys; sys.path.insert(0, sys.argv[1]); from tube_bridge import tools as t\n"
            "async def m():\n"
            "    ids = [c.get('corpus_id') for c in (await t.corpus_list()).get('corpora', [])]\n"
            "    if 'voiceon' not in ids: await t.corpus_create('voiceon', 'Videos dubbed with VoiceOn')\n"
            "    print(await t.corpus_add('voiceon', sys.argv[2]))\n"
            "asyncio.run(m())")
    try:
        r = subprocess.run([str(py), "-c", code, str(TUBEBRIDGE), video], capture_output=True, text=True, timeout=600)
        log.info("corpus voiceon += %s: %s", video, (r.stdout.strip() or r.stderr.strip()[-200:])[:200])
    except Exception as e:
        log.warning("corpus add of %s failed: %s", video, e)
