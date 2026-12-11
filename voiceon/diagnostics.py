"""The persistent, area-filtered error log shared by dubbing and the extension."""
import json
import threading
import time

from . import ROOT
from .http import BaseModel


ERRORS = ROOT / "logs" / "errors.log"    # the error log: one JSON line per error, by area (docs/spec/video-dub.md)
errors_lock = threading.Lock()


def log_error(area, message, **extra):
    line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "area": str(area)[:20], "message": str(message)[:2000],
            **{k: str(v)[:200] for k, v in extra.items() if v}}
    with errors_lock:
        ERRORS.parent.mkdir(parents=True, exist_ok=True)
        with ERRORS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


class ErrorReport(BaseModel):
    area: str = "page"             # dub | captions | subs | panel | player | extension | reading
    message: str = ""
    video: str = ""
    version: str = ""


def post_log(req: ErrorReport):
    log_error(req.area, req.message, video=req.video, version=req.version, by="extension")
    return {"ok": True}


def get_log(area: str = "", n: str = "50"):
    """The last n errors (of one area, if given), newest last."""
    try:
        lines = ERRORS.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    got = [json.loads(x) for x in lines[-5000:] if x.strip()]
    got = [x for x in got if not area or x.get("area") == area]
    return {"errors": got[-max(1, min(500, int(n) if n.isdigit() else 50)):]}
