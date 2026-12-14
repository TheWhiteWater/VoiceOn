"""VoiceOn client for Sign in with ChatGPT. Only the companion handles tokens."""
import base64
import hashlib
import json
import logging
import http.client
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import configfile
from . import ROOT
from .http import BaseModel, HTTPException

ISSUER = "https://auth.openai.com"
AUTH = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
RESOURCE = "https://api.openai.com/v1"
DIRECT = "chatgpt.tokens.use.direct"
SCOPE = "openid profile email offline_access resource.invoke " + DIRECT
DYNAMIC = "dynamic_agent_client"
lock = threading.RLock()
pending = None
notice = ""
catalog = []


def store_origin(origin):
    # Only the VoiceOn ID explicitly registered by the local installer.
    try:
        value = (ROOT / ".venv/voiceon-store-id").read_text("ascii").strip()
    except (OSError, UnicodeError):
        return False
    return (len(value) == 32 and all("a" <= c <= "p" for c in value)
            and origin == "chrome-extension://" + value)


def trusted(origin):
    if store_origin(origin):
        return True
    # Chrome derives unpacked extension IDs from the absolute directory path.
    for path in (ROOT / "extension", ROOT / "build/extensions/voiceon", ROOT / "build/extensions/public/voiceon"):
        digest = hashlib.sha256(bytes(path.resolve())).digest()[:16].hex()
        if origin == "chrome-extension://" + "".join(chr(97 + int(c, 16)) for c in digest):
            return True
    return False


def storage():
    import translate
    return translate.CONFIG.with_name(translate.CONFIG.name + ".chatgpt")


def read():
    return configfile.read(storage())


class Failure(RuntimeError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise Failure("redirect")


def error_reason(event, default):
    result = event.get("response") or {}
    error = result.get("error") or event.get("error") or event
    code = error.get("code") or (result.get("incomplete_details") or {}).get("reason")
    known = {
        "subscription_sharing_usage_limit_exceeded":"limit", "insufficient_quota":"limit",
        "rate_limit_exceeded":"rate", "subscription_sharing_usage_unavailable":"unavailable",
        "subscription_sharing_user_unavailable":"unavailable", "server_error":"unavailable",
        "subscription_sharing_user_not_eligible":"permission", "chatpass_v2_scope_not_authorized":"permission",
        "subscription_sharing_unsupported_capability":"model", "model_not_found":"model",
        "max_output_tokens":"length", "context_length_exceeded":"length", "content_filter":"filtered",
        "invalid_api_key":"signin",
    }
    # Never record error messages, which can contain submitted text.
    reason = known.get(code, default) if isinstance(code, str) else default
    logging.getLogger("voiceon").warning("ChatGPT %s: %s", default, code if isinstance(code, str) and code in known else reason)
    return reason


def request(url, *, form=None, access=None, body=None, stream=False, empty=False):
    data = None
    headers = {"User-Agent": "VoiceOn", "Accept": "text/event-stream" if stream else "application/json"}
    if access:
        headers["Authorization"] = "Bearer " + access
    if form:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if body:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    try:
        req = urllib.request.Request(url, data, headers)
        with urllib.request.build_opener(NoRedirect).open(req, timeout=600 if stream else 20) as response:
            if stream:
                return events(response)
            return None if empty else json.load(response)
    except urllib.error.HTTPError as exc:
        kind = {401: "signin", 403: "permission", 429: "limit"}.get(exc.code, "service")
        if url == RESOURCE + "/responses":
            try:
                kind = error_reason(json.loads(exc.read(65536)), kind)
            except (ValueError, AttributeError, TypeError, OSError, http.client.HTTPException):
                pass
        if url == TOKEN and exc.code == 400:
            kind = "signin"
        raise Failure(kind) from None
    except (OSError, ValueError, http.client.HTTPException):
        raise Failure("network") from None


def events(response):
    chunks = []
    for raw in response:
        if not raw.startswith(b"data:"):
            continue
        payload = raw[5:].strip()
        if payload == b"[DONE]":
            break
        event = json.loads(payload)
        kind = event.get("type")
        if kind == "response.output_text.delta":
            chunks.append(event["delta"])
        elif kind in ("error", "response.failed", "response.incomplete"):
            default = {"error":"stream_error", "response.failed":"failed", "response.incomplete":"incomplete"}
            raise Failure(error_reason(event, default[kind]))
        elif kind == "response.completed":
            result = event.get("response") or {}
            if result.get("status", "completed") != "completed":
                raise Failure(error_reason(event, "incomplete"))
            text = "".join(chunks) or "".join(c["text"] for m in result.get("output", [])
                if m.get("type") == "message" for c in m.get("content", []) if c.get("type") == "output_text")
            if text.strip():
                return text
            raise Failure("empty")
    raise Failure("interrupted")


def validate(token, client, nonce, subject=None):
    import jwt
    try:
        kid = jwt.get_unverified_header(token)["kid"]
        keys = request(ISSUER + "/.well-known/jwks.json")["keys"]
        key = jwt.PyJWK(next(k for k in keys if k["kid"] == kid and k["kty"] == "RSA")).key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=client, issuer=ISSUER,
                            options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]})
        if (claims["nonce"] != nonce or claims.get("azp", client) != client or
                (subject and claims["sub"] != subject)):
            raise Failure("identity")
        return claims["sub"]
    except (jwt.PyJWTError, StopIteration, ValueError, TypeError, KeyError):
        raise Failure("identity") from None


def credentials(data, previous=None):
    previous = previous or {}
    if DIRECT not in data.get("scope", previous.get("scope", "")).split():
        raise Failure("permission")
    if data.get("token_type", "").lower() != "bearer" or not data.get("access_token") or not data.get("refresh_token"):
        raise Failure("signin")
    return dict(access=data["access_token"], refresh=data["refresh_token"],
                scope=data.get("scope", previous.get("scope")), expires=time.time() + int(data["expires_in"]))


def access():
    with lock:
        profile = read()
        if not profile.get("access"):
            raise Failure("signin")
        if time.time() + 90 >= profile["expires"]:
            data = request(TOKEN, form=dict(grant_type="refresh_token", client_id=profile["client"],
                           refresh_token=profile["refresh"], resource=RESOURCE))
            updates = credentials(data, profile)
            with configfile.edit(storage()) as saved:
                saved.update(updates)
            profile.update(updates)
        return profile["access"]


def finish(params):
    global pending, notice, catalog
    with lock:
        attempt = pending
        if not attempt or time.monotonic() > attempt["deadline"] or params.get("state") != attempt["state"]:
            return False
        pending = None
        notice = "signin"
        if params.get("error") or not params.get("code"):
            return False
        client = params.get("client_id", attempt.get("client"))
        if not client or client == DYNAMIC or (attempt.get("client") and client != attempt["client"]):
            return False
        try:
            data = request(TOKEN, form=dict(grant_type="authorization_code", code=params["code"],
                           code_verifier=attempt["verifier"], redirect_uri=attempt["redirect"],
                           resource=RESOURCE, client_id=client))
            subject = validate(data["id_token"], client, attempt["nonce"], attempt.get("subject"))
            tokens = credentials(data)
            with configfile.edit(storage()) as saved:
                saved.update(tokens, client=client, subject=subject)
            catalog = []
            notice = ""
            return True
        except Failure as exc:
            notice = str(exc)
        except Exception:
            notice = "identity"
        return False


class Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path != "/auth/callback" or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(404)
            return
        values = urllib.parse.parse_qs(u.query, keep_blank_values=True)
        ok = all(len(v) == 1 for v in values.values()) and finish({k:v[0] for k,v in values.items()})
        self.send_response(200 if ok else 400)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.end_headers()
        self.wfile.write(b"<title>VoiceOn</title><h2>VoiceOn</h2>" +
            (b"Connected. Return to the VoiceOn tab and choose a model." if ok else
             b"Not connected. Return to the VoiceOn tab and try again."))


def listen(server, attempt):
    global pending, notice
    with server:
        server.timeout = .5
        while pending is attempt and time.monotonic() < attempt["deadline"]:
            server.handle_request()
    with lock:
        if pending is attempt:
            pending, notice = None, "expired"


def begin():
    global pending, notice
    with lock:
        with configfile.edit(storage()) as data:
            host = data.setdefault("host", uuid.uuid4().urn)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Callback)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        attempt = dict(state=secrets.token_urlsafe(32), nonce=secrets.token_urlsafe(32), verifier=verifier,
                       redirect=f"http://127.0.0.1:{server.server_port}/auth/callback",
                       deadline=time.monotonic()+300, client=data.get("client"), subject=data.get("subject"))
        query = dict(client_id=data.get("client", DYNAMIC), ext_agent_host_id=host,
                     response_type="code", redirect_uri=attempt["redirect"], scope=SCOPE,
                     resource=RESOURCE, state=attempt["state"], nonce=attempt["nonce"],
                     code_challenge_method="S256", code_challenge=challenge)
        if not data.get("client"):
            query["agent_name_hint"] = "VoiceOn"
        pending, notice = attempt, ""
        threading.Thread(target=listen, args=(server, attempt), daemon=True).start()
        return {"url": AUTH + "?" + urllib.parse.urlencode(query)}


def disconnect():
    global pending, notice, catalog
    with lock:
        pending, notice, catalog = None, "", []
        profile = read()
        if profile.get("refresh"):
            for delay in (0, .5):
                time.sleep(delay)
                try:
                    request(ISSUER + "/api/accounts/oauth/revoke", empty=True, form=dict(
                        token=profile["refresh"], token_type_hint="refresh_token", client_id=profile["client"]))
                    notice = ""
                    break
                except Failure:
                    notice = "revocation"
        with configfile.edit(storage()) as data:
            for k in ("access","refresh","scope","expires"):
                data.pop(k, None)


def models():
    global catalog
    with lock:
        result = request(RESOURCE + "/models", access=access())
        catalog = [{"id":m["slug"], "name":m["display_name"]} for m in result["models"]
                   if m.get("visibility") == "list" and m.get("slug") and m.get("display_name")]
        if not catalog:
            raise Failure("permission")
        return catalog


def complete(prompt, model):
    global notice
    try:
        result = request(RESOURCE + "/responses", access=access(), stream=True, body={
            "model":model, "store":False, "stream":True, "input":[{"role":"user", "content":prompt}]})
    except Failure as exc:
        notice = str(exc)
        raise
    notice = ""
    return result


class Action(BaseModel):
    action: str
    model: str = ""
    consent: bool = False


def action(req):
    import translate
    if not trusted(getattr(req, "_origin", "")):
        raise HTTPException(403, "installation")
    try:
        if req.action == "login":
            return begin()
        if req.action == "disconnect":
            disconnect()
            with configfile.edit(translate.CONFIG) as settings:
                settings.pop("chatgpt_model", None)
        elif req.action == "models":
            return {"models":models()}
        elif req.action in ("test","activate"):
            if not any(m["id"] == req.model for m in catalog):
                raise Failure("model")
            if req.action == "test":
                start = time.monotonic()
                sample = complete("Translate to Ukrainian. Only the translation: The train leaves from platform seven.", req.model)
                return {"sample":sample, "ms":round(1000*(time.monotonic()-start))}
            if req.consent is not True:
                raise Failure("permission")
            access()
            with configfile.edit(translate.CONFIG) as settings:
                settings["chatgpt_model"] = req.model
        elif req.action != "status":
            raise Failure("action")
        st = translate.settings()
        return {"connected":bool(read().get("access")), "waiting":pending is not None,
                "notice":notice, "model":st.get("model") if st["kind"] == "chatgpt" else ""}
    except Failure as exc:
        raise HTTPException(409, str(exc)) from None
    except Exception:
        raise HTTPException(503, "service") from None
