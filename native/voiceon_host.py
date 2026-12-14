#!/usr/bin/env python3
"""Native messaging host for the VoiceOn extension: starts server.py when it is not running.

Chrome starts this script for chrome.runtime.sendNativeMessage("com.brainops.voiceon", {"cmd": "start"}),
writes one message to stdin (4-byte length + JSON) and reads one reply the same way. The only command is
"start": if nothing listens on 127.0.0.1:3610, the server is launched detached (its own session, so it
outlives this script), with output in logs/server.log. Installed by native/install.sh.
"""
import fcntl
import json, os, pathlib, socket, struct, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
def server_python():
    configured = os.environ.get("VOICEON_PYTHON")
    if configured:
        return pathlib.Path(configured)
    local = ROOT / ".venv" / "bin" / "python"
    legacy = pathlib.Path.home() / ".venvs" / "mv-voice" / "bin" / "python"
    return legacy if not local.exists() and legacy.exists() else local


PYTHON = server_python()
PORT = int(os.environ.get("VOICEON_PORT", "3610"))
LOG = ROOT / "logs" / "server.log"


def read():
    head = sys.stdin.buffer.read(4)
    if len(head) < 4:
        return None
    (n,) = struct.unpack("=I", head)
    return json.loads(sys.stdin.buffer.read(n))


def send(obj):
    data = json.dumps(obj).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
    sys.stdout.buffer.flush()


def listening():
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.5).close()
        return True
    except OSError:
        return False


def start():
    if listening():
        return {"ok": True, "started": False, "message": "server is already running"}
    if not PYTHON.exists():
        return {"ok": False, "code": "installFirst", "folder": str(ROOT),
                "message": f"Run sh install.sh in {ROOT}, then try starting the server again."}
    LOG.parent.mkdir(exist_ok=True)
    # Keep the same lock in the child while it loads models. Another extension
    # can then wait on /health without starting a second copy of the server.
    with (LOG.parent / "native-start.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"ok": True, "started": False, "message": "server is starting"}
        if listening():
            return {"ok": True, "started": False, "message": "server is already running"}
        with open(LOG, "ab") as log, open(os.devnull, "rb") as null:
            p = subprocess.Popen([str(PYTHON), str(ROOT / "server.py")], cwd=ROOT, stdin=null, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True, pass_fds=(lock.fileno(),))
        return {"ok": True, "started": True, "pid": p.pid}


if __name__ == "__main__":
    msg = read() or {}
    try:
        send(start() if msg.get("cmd") == "start" else {"ok": False, "message": f"unknown command {msg.get('cmd')!r}"})
    except Exception as e:  # the extension shows this text
        send({"ok": False, "message": f"{type(e).__name__}: {e}"})
