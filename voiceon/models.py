"""Optional models. Only files installed into our own private directories can be removed."""
import hashlib
import json
import logging
import os
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from . import ROOT
from .http import BaseModel, HTTPException

CATALOG = json.loads((ROOT / "engines/downloads.json").read_text())
STORE = ROOT / ".venv-tts/voiceon-models"
GEMMA = next(iter(CATALOG["gemma"]["files"]))
WHISPER = Path(os.environ.get("VOICEON_ASR_DIR", Path.home() / "Models/asr/whisper-large-v3"))
RUNTIME = "llama-b13171"
ARCHIVE = RUNTIME + "-bin-ubuntu-vulkan-x64.tar.gz"
RUNTIME_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13171/" + ARCHIVE
RUNTIME_HASH = "40233e459624654c2d05cc4e43df51c3072be4ac255e3d83e69380fe1a2708b0"
RUNTIME_BYTES = 36947787
lock = threading.RLock()
active = {}
errors = {}
log = logging.getLogger("voiceon")


def external(name):
    if name == "qwen":
        from . import qwen_uk
        return qwen_uk.shared_weights()
    if name == "whisper" and (WHISPER / "model.safetensors").is_file():
        return WHISPER
    if name == "gemma":
        path = Path.home() / "Models" / GEMMA
        if path.is_file() and path.stat().st_size == CATALOG[name]["files"][GEMMA][0]:
            return path.parent
    return None


def managed(name):
    folder = STORE / name
    return not folder.is_symlink() and (folder / ".voiceon").is_file()


def installed(name):
    shared = external(name)
    if shared and name != "gemma":
        return True
    if not managed(name):
        return False
    folder = STORE / name
    if name == "gemma" and not (folder / RUNTIME / "llama-server").is_file():
        return False
    return bool(shared) or all((folder / f).is_file() and (folder / f).stat().st_size == size
                               for f, (size, digest) in CATALOG[name]["files"].items())


def amount(name):
    size = sum(v[0] for v in CATALOG[name]["files"].values())
    if name == "gemma":
        return RUNTIME_BYTES + (0 if external(name) else size)
    return size


def status():
    from . import speech
    with lock:
        items = [{"id": "omni", "size": 3300000000, "state": "required" if speech.OMNI_MODEL.is_file() else "missing"}]
        for name in CATALOG:
            shared = external(name)
            state = ("downloading" if name in active else "installed" if installed(name)
                     else "failed" if name in errors else "available")
            items.append(dict(id=name, size=amount(name), state=state, shared=bool(shared),
                              progress=active.get(name, 0), error=errors.get(name, ""),
                              removable=managed(name) and name not in active))
        return {"models": items}


def fetch(url, target, size, digest, report):
    target.parent.mkdir(parents=True, exist_ok=True)
    check = hashlib.sha256() if len(digest) == 64 else hashlib.sha1(f"blob {size}\0".encode())
    count = 0
    with urllib.request.urlopen(url, timeout=60) as response, target.open("xb") as out:
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            if count > size:
                raise ValueError("size")
            check.update(chunk)
            out.write(chunk)
            report(len(chunk))
    if count != size or check.hexdigest() != digest:
        raise ValueError("integrity")


def download(name):
    spec = CATALOG[name]
    total = amount(name)
    done = 0

    def report(n):
        nonlocal done
        done += n
        with lock:
            if name in active:
                active[name] = min(99, done * 100 // total)

    STORE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if shutil.disk_usage(STORE).free < total + 256_000_000:
        raise OSError(28, "space")
    with tempfile.TemporaryDirectory(dir=STORE) as tmp:
        stage = Path(tmp) / "model"
        stage.mkdir()
        if name == "gemma":
            archive = Path(tmp) / ARCHIVE
            fetch(RUNTIME_URL, archive, RUNTIME_BYTES, RUNTIME_HASH, report)
            with tarfile.open(archive) as bundle:
                bundle.extractall(stage, filter="data")
            if not (stage / RUNTIME / "llama-server").is_file():
                raise ValueError("runtime")
        if not external(name):
            for f, (size, digest) in spec["files"].items():
                url = f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{f}"
                fetch(url, stage / f, size, digest, report)
        (stage / ".voiceon").write_text(spec["revision"])
        with lock:
            if managed(name):
                (STORE / name).rename(Path(tmp) / "previous")
            stage.rename(STORE / name)


def run(name):
    try:
        download(name)
    except Exception as exc:
        log.warning("Model %s download failed (%s)", name, type(exc).__name__)
        with lock:
            errors[name] = "space" if getattr(exc, "errno", None) == 28 else "download"
    finally:
        with lock:
            active.pop(name, None)


def request(name, retry=False):
    with lock:
        if installed(name) or name in active or (name in errors and not retry):
            return
        errors.pop(name, None)
        active[name] = 0
        threading.Thread(target=run, args=(name,), daemon=True, name="model-" + name).start()


def progress(name):
    with lock:
        return active.get(name)


def ensure(name, check_stop):
    request(name)
    while True:
        check_stop()
        with lock:
            if name not in active:
                if installed(name):
                    return
                raise RuntimeError(f"{name} unavailable. Retry in VoiceOn settings.")
        time.sleep(.4)


class Action(BaseModel):
    id: str
    action: str


def change(req):
    from . import dubbing, qwen_uk, gemma
    name = req.id
    if not isinstance(name, str) or name not in CATALOG or req.action not in ("download", "remove"):
        raise HTTPException(422, "Unknown model or action")
    if req.action == "download":
        request(name, retry=True)
    else:
        with dubbing.dub_wake, lock:
            if not managed(name) or name in active:
                raise HTTPException(409, "Protected model")
            if any(j.state not in ("ready", "partial", "stopped", "error") for j in dubbing.dub_jobs.values()):
                raise HTTPException(409, "Model in use")
            if name == "qwen":
                with qwen_uk.worker.lock:
                    qwen_uk.worker.close()
            if name == "gemma":
                gemma.stop()
            shutil.rmtree(STORE / name)
            errors.pop(name, None)
    return status()
