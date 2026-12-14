"""The first-run provider and credentials visible through the extension's configuration API."""
from io import BytesIO
from pathlib import Path
import sys
from urllib.parse import urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
import translate
from voiceon import render


@pytest.fixture(autouse=True)
def empty_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(translate, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(render, "DUBS", tmp_path / "dubs")


def save_provider(url, *, key="", model="speech-test"):
    return server.set_config(server.Config({"translator": {
        "kind": "openai", "base_url": url, "model": model, "api_key": key,
    }}))["translator"]


def test_first_run_does_not_select_a_cloud_translator():
    setting = server.get_config()["translator"]
    assert setting["kind"] not in {"groq", "openai", "claude"}, (
        "A fresh profile must let the user choose before enabling cloud translation"
    )
    if setting["base_url"]:
        assert urlsplit(setting["base_url"]).hostname in {"localhost", "127.0.0.1", "::1"}


def test_explicit_local_translation_only_calls_the_selected_endpoint(monkeypatch):
    url = "http://127.0.0.1:12345/v1"
    server.set_config(server.Config({"translator": {
        "kind": "local", "model": "local-test-model", "base_url": url,
    }}))
    requests = []

    def local_reply(request, timeout):
        requests.append(request.full_url)
        return BytesIO(b'{"choices":[{"message":{"content":"translated locally"}}]}')

    monkeypatch.setattr(translate.urllib.request, "urlopen", local_reply)
    assert translate.complete("caption fixture") == "translated locally"
    assert requests == [url + "/chat/completions"]


def test_an_explicitly_chosen_cloud_provider_is_remembered_without_returning_its_key():
    url = "https://provider.example/v1"
    result = save_provider(url, key="test-credential")
    assert result == server.get_config()["translator"]
    assert result["kind"] == "openai" and result["base_url"] == url
    assert result["has_key"] is True and "api_key" not in result
    assert "test-credential" not in result.values()


def test_editing_the_model_on_the_same_provider_retains_its_key():
    url = "https://provider.example/v1"
    save_provider(url, key="first-test-key")
    result = save_provider(url, model="replacement-model")
    assert result["model"] == "replacement-model" and result["has_key"] is True
    assert translate.settings()["api_key"] == "first-test-key"


def test_a_different_provider_never_inherits_the_previous_key():
    old_url, new_url = "https://one.example/v1", "https://two.example/v1"
    save_provider(old_url, key="first-test-key")
    # Both clearing the key and rejecting the edit until a key is supplied are safe.
    try:
        save_provider(new_url)
    except server.HTTPException as error:
        assert 400 <= error.status_code < 500
        assert server.get_config()["translator"]["base_url"] == old_url
    else:
        setting = server.get_config()["translator"]
        assert setting["base_url"] == new_url
        assert setting["has_key"] is False
        assert not translate.settings().get("api_key")


def test_changing_provider_with_an_explicit_new_key_uses_that_key():
    save_provider("https://one.example/v1", key="first-test-key")
    result = save_provider("https://two.example/v1", key="second-test-key")
    assert result["has_key"] is True
    assert translate.settings()["api_key"] == "second-test-key"


def test_an_existing_provider_is_preserved_and_the_key_can_be_cleared():
    url = "https://provider.example/v1"
    save_provider(url, key="first-test-key")
    # The same origin can expose a new API path. Its explicit default port is equivalent.
    assert save_provider("https://PROVIDER.example:443/v2")["has_key"]
    result = server.set_config(server.Config({"translator": {
        "kind": "openai", "base_url": url, "clear_api_key": True,
    }}))
    assert not result["translator"]["has_key"]
    assert not translate.settings().get("api_key")


@pytest.mark.parametrize("url", ["https://provider.example:444/v1", "http://provider.example/v1"])
def test_a_port_or_scheme_change_drops_the_previous_credential(url):
    save_provider("https://provider.example/v1", key="fixture-key")
    assert not save_provider(url)["has_key"]


def test_invalid_combined_update_does_not_change_cache_or_translator():
    save_provider("https://provider.example/v1", key="fixture-key")
    before = server.get_config()
    with pytest.raises(server.HTTPException) as error:
        server.set_config(server.Config({"dub_cache_gb": 20, "translator": {
            "kind": "openai", "base_url": "missing-host", "model": "new-model",
        }}))
    assert error.value.status_code == 422 and server.get_config() == before


def test_own_groq_endpoint_does_not_use_station_credentials(monkeypatch):
    save_provider("https://api.groq.com/openai/v1")
    monkeypatch.setattr(translate, "key", lambda: pytest.fail("Station credentials were not selected"))

    def own_provider(request, timeout):
        assert not request.has_header("Authorization")
        return BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')

    monkeypatch.setattr(translate.urllib.request, "urlopen", own_provider)
    assert translate.complete("test caption") == "ok"


def test_fast_voice_does_not_change_provider_or_accept_truthy_strings():
    save_provider("https://provider.example/v1", key="provider-key")
    assert server.get_config()["fast_dub"] is False
    before = translate.settings()
    server.set_config(server.Config({"fast_dub": True}))
    assert translate.settings() == before
    with pytest.raises(server.HTTPException) as error:
        server.set_config(server.Config({"fast_dub": "false"}))
    assert error.value.status_code == 422
    assert server.set_config(server.Config({"dub_cache_gb": 10}))["fast_dub"] is True


def test_trial_setting_migrates_old_fast_mode_and_rejects_unsupported_steps():
    translate.CONFIG.write_text('{"fast_dub":true}')
    assert server.get_config()["dub_steps"] == 16
    server.set_config(server.Config({"dub_steps": 8}))
    for invalid in ("8", 8.0, True, 0, 12, -8):
        with pytest.raises(server.HTTPException) as error:
            server.set_config(server.Config({"dub_steps": invalid}))
        assert error.value.status_code == 422 and server.get_config()["dub_steps"] == 8
    assert server.set_config(server.Config({"fast_dub": False}))["dub_steps"] == 32


def test_youtube_switches_are_independent_and_do_not_replace_local_credentials():
    url = "http://127.0.0.1:9000/v1"
    server.set_config(server.Config({"translator": {"kind":"local","base_url":url,"api_key":"test-only"}}))
    server.set_config(server.Config({"youtube_translate":False}))
    config = server.set_config(server.Config({"dub_steps":16}))
    assert config["youtube_captions"] and not config["youtube_translate"]
    assert config["translator"]["has_key"] and "test-only" not in repr(config)
    assert translate.settings()["api_key"] == "test-only"
    with pytest.raises(server.HTTPException):
        server.set_config(server.Config({"youtube_captions":"false"}))
    server.set_config(server.Config({"translator":{"kind":"local","base_url":"http://127.0.0.1:9001/v1"}}))
    assert not server.get_config()["translator"]["has_key"]
