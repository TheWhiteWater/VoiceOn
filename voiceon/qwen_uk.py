"""Keep Qwen's pinned Transformers stack out of the OmniVoice and server interpreters."""
import atexit
import json
import os
import socket
import subprocess
import threading
from pathlib import Path

import numpy as np

from . import ROOT

PREFIX = "qwen-uk:"
DEPS = ROOT / ".venv-tts" / "qwen-uk"
PYTHON = ROOT / ".venv-tts" / "bin" / "python"


def supported():
    return PYTHON.is_file() and (DEPS / "qwen_tts").is_dir()


def weights():
    from . import models
    if shared := shared_weights():
        return shared
    if supported() and models.installed("qwen"):
        return models.STORE / "qwen"


def shared_weights():
    try:
        folder = Path((DEPS / "weights.txt").read_text().strip())
    except OSError:
        return None
    required = ("config.json", "model.safetensors", "speech_tokenizer/model.safetensors")
    if (PYTHON.is_file() and (DEPS / "qwen_tts").is_dir() and folder.is_absolute()
            and all((folder / f).is_file() for f in required)):
        return folder
    return None


class Worker:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = self.channel = self.stream = None

    def close(self):
        if self.stream:
            self.stream.close()
        if self.channel:
            self.channel.close()
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process = self.channel = self.stream = None

    def start(self):
        model = weights()
        if model is None:
            raise OSError("Qwen Ukrainian is not installed")
        env = dict(os.environ, PYTHONPATH=str(DEPS), OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="2")
        (ROOT / "logs").mkdir(exist_ok=True)
        self.channel, child = socket.socketpair()
        with child, (ROOT / "logs/qwen-uk.log").open("ab") as log:
            self.process = subprocess.Popen(
                [str(PYTHON), "-B", str(ROOT / "worker/qwen_uk.py"), str(child.fileno()), str(model)],
                cwd=ROOT, pass_fds=(child.fileno(),), env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT)
        self.channel.settimeout(300)
        self.stream = self.channel.makefile("rwb")

    def batch(self, texts, ref, limit):
        with self.lock:
            try:
                if self.process is None or self.process.poll() is not None:
                    self.close()
                    self.start()
                data = {"texts": texts, "ref": ref, "limit": limit}
                self.stream.write((json.dumps(data) + "\n").encode())
                self.stream.flush()
                header = self.stream.readline()
                if not header:
                    raise OSError("Qwen worker disconnected")
                sizes = json.loads(header)
                if sizes is None:
                    raise RuntimeError("Qwen generation failed, see logs/qwen-uk.log")
                if len(sizes) != len(texts) or any(n < 0 or n > 10_000_000 or n % 4 for n in sizes):
                    raise OSError("invalid Qwen batch")
                result = []
                for n in sizes:
                    buf = self.stream.read(n)
                    if len(buf) != n:
                        raise OSError("truncated Qwen audio")
                    result.append(np.frombuffer(buf, dtype="<f4").copy())
                return result
            except (OSError, ValueError):
                self.close()
                raise


worker = Worker()
atexit.register(worker.close)
