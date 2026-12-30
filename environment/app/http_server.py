"""HTTP transport for the OTA fleet controller.

A ThreadingHTTPServer listens on a real TCP port and routes JSON
requests to the injected controller object at request time. The health
route calls the injected health provider, which the main entry point
wires to the runtime diagnostics, so transport, rollout behaviour and
dependency checks stay separate.
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

MAX_BODY_BYTES = 1048576


def supported_routes():
    """Route table served by this transport."""
    return [
        "GET /health",
        "GET /metrics",
        "GET /api/v1/gateways",
        "POST /api/v1/plan",
        "POST /api/v1/manifests",
        "POST /api/v1/heartbeats",
        "POST /api/v1/rollback",]


def make_handler(controller, health_provider=None):
    """Build a request handler class bound to one controller."""

    class FleetRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "OtaFleet/3.0"

        def log_message(self, format, *args):
            return

        def _send_json(self, status, body, headers=None):
            payload = json.dumps(body, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            for name, value in (headers or {}).items():
                self.send_header(name, str(value))
            self.end_headers()
            self.wfile.write(payload)

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0 or length > MAX_BODY_BYTES:
                raise ValueError("request body size is out of range")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("request body must be a JSON object") from exc
            if not isinstance(payload, dict):
                raise ValueError("request body must be a JSON object")
            return payload

        def _dispatch(self, method):
            started = time.perf_counter()
            path = urlparse(self.path).path
            status = 500
            try:
                if method == "GET" and path == "/health":
                    body = health_provider() if health_provider else controller.health_state()
                    status = 200 if body.get("status") == "ok" else 503
                    self._send_json(status, body)
                elif method == "GET" and path == "/metrics":
                    status, body = 200, controller.metrics_snapshot()
                    self._send_json(status, body)
                elif method == "GET" and path == "/api/v1/gateways":
                    status, body = controller.get_gateways()
                    self._send_json(status, body)
                elif method == "POST" and path == "/api/v1/plan":
                    status, body = controller.post_plan(self._read_json())
                    self._send_json(status, body)
                elif method == "POST" and path == "/api/v1/manifests":
                    status, body = controller.post_manifest(self._read_json())
                    self._send_json(status, body)
                elif method == "POST" and path == "/api/v1/heartbeats":
                    status, body = controller.post_heartbeat(self._read_json())
                    self._send_json(status, body)
                elif method == "POST" and path == "/api/v1/rollback":
                    status, body = controller.post_rollback(self._read_json())
                    self._send_json(status, body)
                else:
                    status = 404
                    self._send_json(status, {"error": "not_found", "path": path})
            except (KeyError, TypeError, ValueError) as exc:
                status = 400
                self._send_json(
                    status, {"error": "validation_error", "detail": str(exc)})
            except Exception as exc:
                status = 500
                self._send_json(
                    status, {"error": "internal_error", "detail": str(exc)})
            finally:
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                controller.record_http(status, elapsed_ms)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return FleetRequestHandler


def create_server(host, port, controller, health_provider=None):
    """Create a bound ThreadingHTTPServer without serving yet."""
    handler = make_handler(controller, health_provider=health_provider)
    server = ThreadingHTTPServer((host, int(port)), handler)
    server.daemon_threads = True
    return server


def serve(host, port, controller, health_provider=None):
    """Serve until interrupted, closing the listening socket after."""
    server = create_server(host, port, controller, health_provider=health_provider)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
    return server
