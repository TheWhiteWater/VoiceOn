"""Exercise the public and worker HTTP boundaries using only a read-only health route."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import threading

import pytest

import server
from worker import tts_worker


@pytest.fixture(params=[server.Handler, tts_worker.Handler], ids=["speech", "gpu"])
def service(request, monkeypatch):
    monkeypatch.setitem(server.ROUTES, ("GET", "/health"), (lambda: {"ok": True}, None))
    with ThreadingHTTPServer(("127.0.0.1", 0), request.param) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield httpd.server_port, request.param
        finally:
            httpd.shutdown()
            thread.join()


def health(port, method="GET", body=None, **headers):
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request(method, "/health", body=body, headers=headers)
        response = conn.getresponse()
        response.read()
        return response.status, response.getheader("Access-Control-Allow-Origin")
    finally:
        conn.close()


def test_native_clients_can_check_health(service):
    port, _ = service
    assert health(port) == (200, None)


def test_an_unrelated_web_origin_is_rejected_before_routing(service):
    port, _ = service
    assert health(port, Origin="https://reader.example") == (403, None)


def test_the_http_host_must_name_the_local_service(service):
    port, _ = service
    assert health(port, Host="reader.example") == (403, None)


def test_browser_access_goes_through_the_speech_service(service):
    port, handler = service
    origin = "chrome-extension://" + "a" * 32
    assert health(port, Origin=origin) == ((200, origin) if handler is server.Handler else (403, None))


def test_the_speech_services_own_browser_page_can_connect(service):
    port, handler = service
    origin = f"http://localhost:{port}"
    assert health(port, Origin=origin) == ((200, origin) if handler is server.Handler else (403, None))


def test_speech_preflight_uses_the_same_origin_check(service):
    port, handler = service
    if handler is server.Handler:
        origin = "chrome-extension://" + "a" * 32
        assert health(port, "OPTIONS", Origin=origin) == (204, origin)
    assert health(port, "OPTIONS", Origin="https://reader.example") == (403, None)


def test_cross_site_browser_subresources_require_an_allowed_origin(service):
    port, _ = service
    assert health(port, **{"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"}) == (403, None)


def test_json_posts_reach_routing_and_other_content_types_are_rejected(service):
    port, _ = service
    # Health is read-only, so a well-formed POST reaches normal routing and has no handler.
    assert health(port, "POST", b"{}", **{"Content-Type": "application/json; charset=utf-8"}) == (404, None)
    assert health(port, "POST", b"{}", **{"Content-Type": "text/plain"}) == (415, None)
