"""The server stores translator and cache preferences together in one private JSON file."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

_write_lock = Lock()


def read(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def youtube(path):
    data = read(path)
    return {k: data.get(k) is not False for k in ("youtube_captions", "youtube_translate")}


DUB_STEPS = (8, 16, 32)


def dub_steps(path):
    data = read(path)
    steps = data.get("dub_steps")
    if steps == "auto" or (type(steps) is int and steps in DUB_STEPS):
        return steps
    return 16 if data.get("fast_dub") is True else 32  # 0.34 preference


@contextmanager
def edit(path):
    """Serialize read-modify-write requests and only expose complete, owner-readable files."""
    path = Path(path)
    with _write_lock:
        data = read(path)
        yield data
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            pending = Path(file.name)
            try:
                json.dump(data, file, ensure_ascii=False, indent=1)
                file.flush()
                pending.replace(path)
            finally:
                pending.unlink(missing_ok=True)
