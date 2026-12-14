import hashlib
import time
import urllib.parse
import urllib.request

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

import configfile
import translate
from voiceon import chatgpt as c


def invoke(action, **kw):
    req = c.Action(dict(action=action, **kw))
    digest = hashlib.sha256(bytes((c.ROOT / "extension").resolve())).hexdigest()[:32]
    req._origin = "chrome-extension://" + "".join(chr(97 + int(k, 16)) for k in digest)
    return c.action(req)


def test_personal_chatgpt(tmp_path, monkeypatch):
    monkeypatch.setattr(translate, "CONFIG", tmp_path / "config")
    for key, val in dict(catalog=[], pending=None, notice="").items():
        monkeypatch.setattr(c, key, val)
    before = translate.settings()
    with pytest.raises(c.HTTPException):
        c.action(c.Action({"action":"login", "_origin":"chrome-extension://fake"}))
    url = invoke("login")["url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert q["client_id"] == c.DYNAMIC and not c.finish({"state":"wrong"})
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time.time())
    token = jwt.encode(dict(sub="me", iss=c.ISSUER, aud="client", nonce=q["nonce"], iat=now,
                            exp=now+300), private, algorithm="RS256", headers={"kid":"a"})
    calls = []

    def request(url, **kw):
        calls.append(url)
        if url.endswith("jwks.json"):
            return {"keys":[dict(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True), kid="a")]}
        if url == c.TOKEN:
            refresh = kw["form"]["grant_type"] == "refresh_token"
            if not refresh:
                assert kw["form"]["client_id"] == "client"
                assert kw["form"]["redirect_uri"] == q["redirect_uri"]
            return dict(access_token="secret", refresh_token="new" if refresh else "old", id_token=token,
                        token_type="Bearer", expires_in=3600 if refresh else 1, scope=c.SCOPE)
        if url.endswith("/models"):
            return {"models":[dict(slug="test", display_name="Visible", visibility="list"),{}]}
        if url.endswith("/responses"):
            assert kw["access"] == "secret" and kw["body"]["store"] is False
            return "Сьома"
        assert url.endswith("/revoke") and kw["form"]["token"] == "new"

    monkeypatch.setattr(c, "request", request)
    callback = q["redirect_uri"] + "?" + urllib.parse.urlencode(dict(state=q["state"], code="xyz", client_id="client"))
    with urllib.request.urlopen(callback, timeout=5) as r:
        assert r.status == 200
    with pytest.raises(c.Failure):
        c.validate(token, "client", "wrong")
    assert c.storage().stat().st_mode & 0o777 == 0o600
    assert "secret" not in str(invoke("status"))
    assert invoke("models") == {"models":[{"id":"test","name":"Visible"}]}
    assert calls.count(c.TOKEN) == 2
    assert invoke("test", model="test")["sample"] == "Сьома"
    with pytest.raises(c.HTTPException):
        invoke("activate", model="test")
    assert translate.settings() == before
    assert invoke("activate", model="test", consent=True)["model"] == "test"
    with pytest.raises(c.Failure):
        translate.complete("private")
    assert translate.complete("video", provider=dict(translate.settings(), _personal=True)) == "Сьома"
    assert not invoke("disconnect")["connected"]
    assert translate.settings() == before and "access" not in c.read()


def test_stream_and_scope():
    delta = b'data: {"type":"response.output_text.delta","delta":"seven"}'
    assert c.events([delta, b'data: {"type":"response.completed"}']) == "seven"
    with pytest.raises(c.Failure, match="interrupted"):
        c.events([delta, b"data: [DONE]"])
    with pytest.raises(c.Failure, match="permission"):
        c.credentials({"scope":"openid"})


@pytest.mark.parametrize("folder", ["extension", "build/extensions/voiceon", "build/extensions/public/voiceon"])
def test_unpacked_origins(folder):
    digest = hashlib.sha256(bytes((c.ROOT / folder).resolve())).hexdigest()[:32]
    origin = "chrome-extension://" + "".join(chr(97 + int(k, 16)) for k in digest)
    assert c.trusted(origin)
    assert not c.trusted(origin + ".example")


@pytest.mark.parametrize("payload, reason", [
    (b'{"type":"response.failed","response":{"error":{"code":"subscription_sharing_usage_limit_exceeded"}}}', "limit"),
    (b'{"type":"response.incomplete","response":{"incomplete_details":{"reason":"max_output_tokens"}}}', "length"),
    (b'{"type":"error","code":"subscription_sharing_usage_unavailable"}', "unavailable"),
    (b'{"type":"response.incomplete"}', "incomplete"),
    (b'{"type":"response.failed"}', "failed"),
])
def test_terminal_failure_reasons(payload, reason):
    with pytest.raises(c.Failure, match=reason):
        c.events([b'data: {"type":"response.output_text.delta","delta":"partial"}', b"data: " + payload])


def test_registered_store_requires_page_captions(tmp_path, monkeypatch):
    from voiceon import dubbing
    monkeypatch.setattr(c, "ROOT", tmp_path)
    monkeypatch.setattr(translate, "CONFIG", tmp_path / "config")
    (tmp_path / ".venv").mkdir()
    origin = "chrome-extension://" + "a" * 32
    assert not c.trusted(origin)
    (tmp_path / ".venv/voiceon-store-id").write_text("a" * 32)
    assert c.trusted(origin) and not c.trusted(origin + "b")
    for source in ("", "whisper"):
        req = dubbing.PrepareDub(dict(video="testvideo01", lang="en", source=source))
        req._origin = origin
        with pytest.raises(dubbing.HTTPException) as error:
            dubbing.dub_prepare(req)
        assert error.value.status_code == 422
