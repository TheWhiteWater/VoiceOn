"""Private loopback llama.cpp instance for the opt-in Gemma translator."""
import atexit
import os
import secrets
import socket
import subprocess
import threading
import time
import urllib.request

from . import models

guard = threading.RLock()
process = None
endpoint = None
key = None


def stop():
    global process
    with guard:
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process = None


atexit.register(stop)


def start():
    global process, endpoint, key
    with guard:
        if process and process.poll() is None:
            return endpoint, key
        folder = models.STORE / "gemma"
        binary = folder / models.RUNTIME / "llama-server"
        model = (models.external("gemma") or folder) / models.GEMMA
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        endpoint = f"http://127.0.0.1:{port}"
        key = secrets.token_hex(32)
        args = [str(binary), "-m", str(model), "--host", "127.0.0.1", "--port", str(port),
                "--alias", "gemma", "-ngl", "99", "-c", "16384", "-np", "1", "--reasoning-budget", "0",
                "--no-webui", "--sleep-idle-seconds", "120"]
        env = dict(os.environ, LLAMA_API_KEY=key, LD_LIBRARY_PATH=str(binary.parent))
        process = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        for _ in range(600):
            if process.poll() is not None:
                break
            try:
                with urllib.request.urlopen(endpoint + "/health", timeout=1):
                    return endpoint, key
            except OSError:
                time.sleep(.2)
        stop()
        raise RuntimeError("Gemma failed to start")


def complete(prompt):
    import translate
    models.ensure("gemma", lambda: None)
    url, token = start()
    return translate._post("gemma", prompt, url + "/v1/chat/completions", token, False)
