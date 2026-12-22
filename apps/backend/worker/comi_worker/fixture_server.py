"""Deterministic fixture server for tests, local runs and benchmarks.

Serves fictional pages from tests/fixtures/sites. The served version of each
scenario is switched through a control endpoint, so tests can replay a
price change, cosmetic change, removal, blocking or failures exactly.

Routes
  /robots.txt                     fixture robots policy (/private/ disallowed)
  /acme/pricing                   current version of the Acme scenario (ETag + 304)
  /acme/changelog, /acme/product  release notes and product page (v1; any other version is v2)
  /jsonld/pricing                 schema.org JSON-LD pricing page
  /private/pricing                disallowed by robots.txt
  /blocked/pricing                403 with a CAPTCHA challenge page
  /flaky/pricing                  503 for the first N requests, then Acme v1
  /redirect-internal              302 to a cloud metadata address
  /redirect-loop                  endless redirects
  /huge                           body larger than the default byte limit
  /__control?scenario=acme&version=v2&flaky=2   switch state
  /__stats                        request counters (JSON)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "sites"


class FixtureState:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.versions = {"acme": "v1"}
        self.flaky_remaining = 0
        self.requests: dict[str, int] = {}
        self.robots_status = 200

    def hit(self, path: str) -> None:
        with self.lock:
            self.requests[path] = self.requests.get(path, 0) + 1


def make_handler(state: FixtureState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "ComiFixture/1.0"
        sys_version = ""

        def log_message(self, *args: object) -> None:  # quiet
            pass

        def _send(self, status: int, body: bytes = b"", ctype: str = "text/html; charset=utf-8",
                  headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _page(self, rel: str) -> None:
            body = (state.root / rel).read_bytes()
            etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
            if self.headers.get("If-None-Match") == etag:
                self._send(304, headers={"ETag": etag})
                return
            self._send(200, body, headers={"ETag": etag, "Cache-Control": "max-age=0"})

        def do_GET(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            path = parts.path
            state.hit(path)
            query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
            if path == "/__control":
                with state.lock:
                    if query.get("reset"):
                        state.reset()
                    if "scenario" in query and "version" in query:
                        state.versions[query["scenario"]] = query["version"]
                    if "flaky" in query:
                        state.flaky_remaining = int(query["flaky"])
                    if "robots_status" in query:
                        state.robots_status = int(query["robots_status"])
                self._send(200, b"ok", "text/plain")
            elif path == "/__stats":
                self._send(200, json.dumps(state.requests).encode(), "application/json")
            elif path == "/robots.txt":
                if state.robots_status != 200:
                    self._send(state.robots_status, b"", "text/plain")
                else:
                    self._send(200, (state.root / "robots.txt").read_bytes(), "text/plain")
            elif path == "/acme/pricing":
                self._page(f"acme/pricing.{state.versions['acme']}.html")
            elif path in ("/acme/changelog", "/acme/product"):
                self._page(f"{path[1:]}.{'v1' if state.versions['acme'] == 'v1' else 'v2'}.html")
            elif path == "/jsonld/pricing":
                self._page("jsonld/pricing.html")
            elif path == "/private/pricing":
                self._page("acme/pricing.v1.html")
            elif path == "/blocked/pricing":
                body = b"<html><title>Attention Required</title><form id='captcha'>Verify you are human</form></html>"
                self._send(403, body)
            elif path == "/flaky/pricing":
                with state.lock:
                    fail = state.flaky_remaining > 0
                    if fail:
                        state.flaky_remaining -= 1
                if fail:
                    self._send(503, b"temporarily unavailable", "text/plain", {"Retry-After": "0"})
                else:
                    self._page("acme/pricing.v1.html")
            elif path == "/redirect-internal":
                self._send(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
            elif path == "/redirect-loop":
                self._send(302, headers={"Location": "/redirect-loop"})
            elif path == "/huge":
                self._send(200, b"<html>" + b"x" * 4_000_000 + b"</html>")
            else:
                self._send(404, b"not found", "text/plain")

    return Handler


class FixtureServer:
    def __init__(self, host: str = "127.0.0.1", port: int = 0, root: Path = DEFAULT_ROOT) -> None:
        self.state = FixtureState(root)
        self.httpd = ThreadingHTTPServer((host, port), make_handler(self.state))
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> "FixtureServer":
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8900)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    server = FixtureServer(args.host, args.port, args.root)
    print(f"fixture server on {server.base_url}")
    server.httpd.serve_forever()


if __name__ == "__main__":
    main()
