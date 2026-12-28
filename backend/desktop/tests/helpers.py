"""Shared test fixtures: signing keys, a tiny threaded HTTP server."""
from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from desktop.updater import canonical_bytes

TEST_KEY = Ed25519PrivateKey.generate()
TEST_PUB_B64 = base64.b64encode(
    TEST_KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def sign(manifest: dict, key=TEST_KEY) -> dict:
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return {**body, "signature": base64.b64encode(key.sign(canonical_bytes(body))).decode()}


class Server:
    """routes: {path: (status, bytes|dict|callable(handler))}; POST bodies recorded in .posts."""

    def __init__(self, routes):
        self.routes, self.posts, self.deletes = routes, [], []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _serve(self):
                route = outer.routes.get(self.path.split("?")[0])
                if route is None:
                    self.send_response(404); self.end_headers(); return
                status, body = route
                if callable(body):
                    return body(self)
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = _serve

            def do_DELETE(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.deletes.append((self.path, self.rfile.read(n)))
                self._serve()

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.posts.append((self.path, self.rfile.read(n)))
                self._serve()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
