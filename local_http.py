"""Common request boundary for VoiceOn's two loopback HTTP services."""
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler


class LoopbackRequestHandler(BaseHTTPRequestHandler):
    def permits_origin(self, origin):
        # The GPU worker serves native clients. The speech service also has a browser UI.
        return False

    def parse_request(self):
        if not super().parse_request():
            return False
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        port = self.server.server_port
        authorities = {f"localhost:{port}", f"127.0.0.1:{port}"}
        if port == 80:
            authorities.update(("localhost", "127.0.0.1"))
        if len(hosts) != 1 or hosts[0].lower() not in authorities:
            self.send_error(HTTPStatus.FORBIDDEN, "Expected a local service address")
            return False
        if origins and (len(origins) != 1 or not self.permits_origin(origins[0])):
            self.send_error(HTTPStatus.FORBIDDEN, "Browser origin is not allowed")
            return False
        if (not origins and self.headers.get("Sec-Fetch-Site") == "cross-site"
                and self.headers.get("Sec-Fetch-Mode") in ("navigate", "no-cors")
                and not (self.command == "GET" and self.path == "/")):
            self.send_error(HTTPStatus.FORBIDDEN, "Cross-site browser request")
            return False
        if self.command == "POST":
            if self.headers.get_content_type() != "application/json":
                self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Expected application/json")
                return False
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                self.send_error(HTTPStatus.BAD_REQUEST, "Expected a single Content-Length")
                return False
        return True
