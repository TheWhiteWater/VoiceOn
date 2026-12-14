"""JSON bodies, responses and dispatch for the local speech service."""
import copy
import json
import logging
import re
import urllib.parse

from local_http import LoopbackRequestHandler

log = logging.getLogger("voiceon")


ALLOWED_ORIGIN = re.compile(r"^(chrome-extension://[a-p]{32}|moz-extension://[-0-9a-f]+|https?://(127\.0\.0\.1|localhost)(:\d+)?)$")


class HTTPException(Exception):
    def __init__(self, status, detail, code=None):
        super().__init__(detail)
        self.status_code, self.detail, self.code = status, detail, code


class Response:
    def __init__(self, body, media_type="application/octet-stream", headers=None):
        self.body, self.media_type, self.headers = body, media_type, headers or {}


class BaseModel:
    """A JSON body: annotated fields, class attributes as defaults, fields without one are required."""
    def __init__(self, data):
        if not isinstance(data, dict):
            raise HTTPException(422, "JSON object expected")
        for name in self.__annotations__:
            if name in data:
                setattr(self, name, data[name])
            elif hasattr(type(self), name):
                setattr(self, name, copy.deepcopy(getattr(type(self), name)))
            else:
                raise HTTPException(422, f"missing field '{name}'")


class RequestHandler(LoopbackRequestHandler):
    # The application supplies its public endpoints in server.py.
    routes: dict
    protocol_version = "HTTP/1.1"

    def permits_origin(self, origin):
        return ALLOWED_ORIGIN.fullmatch(origin) is not None

    def log_message(self, *args):          # requests are not logged, synthesis is
        pass

    def cors(self):
        origin = self.headers.get("Origin", "")
        if self.permits_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Expose-Headers", "X-Audio-Seconds, X-Lang, X-Voice")

    def send(self, status, body, media_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        if self.permits_origin(self.headers.get("Origin", "")):
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "3600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def dispatch(self, method):
        url = urllib.parse.urlsplit(self.path)
        query = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if method == "GET" and url.path.startswith("/audio/"):
                fn, model = self.routes[("GET", "/audio/")]
                kwargs = {"jid": url.path[len("/audio/"):]}
                if "wait" in query:
                    kwargs["wait"] = float(query["wait"])
            elif (method, url.path) in self.routes:
                (fn, model), kwargs = self.routes[(method, url.path)], {}
                if method == "GET" and not model:
                    kwargs = {k: v for k, v in query.items() if k in fn.__code__.co_varnames[:fn.__code__.co_argcount]}
            else:
                raise HTTPException(404, "not found")
            if model:
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    data = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    raise HTTPException(400, "body is not JSON")
                request = model(data)
                request._origin = self.headers.get("Origin", "")
                result = fn(request)
            else:
                result = fn(**kwargs)
            if isinstance(result, Response):
                self.send(200, result.body, result.media_type, result.headers)
            else:
                self.send(200, json.dumps(result, ensure_ascii=False).encode(), "application/json")
        except HTTPException as e:
            body = {"detail": e.detail}
            if e.code:
                body["code"] = e.code
            self.send(e.status_code, json.dumps(body, ensure_ascii=False).encode(), "application/json")
        except (BrokenPipeError, ConnectionResetError):
            pass                            # the player went away mid-answer (skip, stop)
        except Exception as e:
            log.exception("%s %s failed", method, self.path)
            self.send(500, json.dumps({"detail": f"{type(e).__name__}: {e}"}).encode(), "application/json")

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")
