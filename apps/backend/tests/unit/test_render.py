import base64
import socket
import threading
from types import SimpleNamespace

import httpx

from comi_core.settings import Settings
from comi_worker import render
from comi_worker.extract.pages import extract_changelog
from comi_worker.fetch import FetchResult, Outcome, SafeFetcher

SHELL = b'<!doctype html><div id="root"></div><script src="/bundle.js"></script>'


def html(body=SHELL):
    return FetchResult(Outcome.ok, "https://93.184.216.34/pricing",
                       final_url="https://93.184.216.34/pricing", body=body)


def test_render_eligibility_requires_a_js_shell_without_extractable_content():
    assert render.needs_render(html())
    assert not render.needs_render(html(b"<h1>Pricing</h1>"))
    assert not render.needs_render(FetchResult(Outcome.blocked, "https://example.com", body=SHELL))


def test_a_server_rendered_frame_around_client_loaded_prices_is_rendered():
    menu = b"<nav>" + b"Product Docs Customers Company " * 20 + b"</nav>"
    page = b"<html><body><div id='__next'>" + menu + b"<h1>Pricing</h1></div><script src='/_next/x.js'></script></body>"
    assert render.needs_render(html(page))
    # Analytics on a plain page that simply has no prices costs no browser time.
    assert not render.needs_render(html(b"<h1>About</h1><script src='/analytics.js'></script>"))
    # Content already in the HTML needs no browser, for each page type.
    log = page.replace(b"<h1>Pricing</h1>", b"<h2>v1.2.0</h2><p>Faster</p>")
    assert not render.needs_render(html(log), extract_changelog)


def test_subresources_use_robots_and_vet_redirects():
    requested = []

    def route(req):
        requested.append(req.url.path)
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /no.js")
        return httpx.Response(302, headers={"location": "http://169.254.169.254/file.js"})

    fetcher = SafeFetcher(Settings(allow_private_hosts="", max_retries=0), transport=httpx.MockTransport(route))
    try:
        resources = render.RenderResources(fetcher, html())
        # Robots-disallowed: not fetched, but the page may still render.
        assert resources.route("https://93.184.216.34/no.js", "script") == {}
        assert resources.reason is None and resources.skipped == 1
        # Images and other kinds are never fetched.
        assert resources.route("https://93.184.216.34/logo.png", "image") == {}
        # A redirect towards a private address fails the whole render.
        assert resources.route("https://93.184.216.34/bundle.js", "script") == {}
        assert resources.reason == "render_blocked"
        assert requested == ["/robots.txt", "/bundle.js"]
    finally:
        fetcher.close()


def fake_renderer(monkeypatch, behaviour):
    """Connect render_remotely to an in-process fake browser worker."""
    client, worker_socket = socket.socketpair()

    class ConnectedSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            client.close()

        def connect(self, _):
            pass

        def __getattr__(self, name):
            return getattr(client, name)

    monkeypatch.setattr(render, "socket", SimpleNamespace(
        AF_UNIX=socket.AF_UNIX, socket=lambda *_: ConnectedSocket(),
    ))
    finished = threading.Event()

    def serve():
        with worker_socket, worker_socket.makefile("rwb") as stream:
            render.receive(stream)
            behaviour(stream)
            finished.wait(2)

    worker = threading.Thread(target=serve)
    worker.start()
    try:
        return render.render_remotely(html(), Settings(renderer_socket="unused.sock"))
    finally:
        finished.set()
        worker.join(timeout=3)


def test_renderer_socket_timeout_is_bounded_and_charged_from_acceptance(monkeypatch):
    monkeypatch.setattr(render, "TIMEOUT_SECONDS", 0.1)
    result = fake_renderer(monkeypatch, lambda stream: render.send(stream, {"accepted": True}))
    assert result.status == "render_timeout"
    assert result.attempted and result.duration_ms <= 100


def test_waiting_for_a_busy_renderer_is_unavailable_and_not_charged(monkeypatch):
    monkeypatch.setattr(render, "QUEUE_WAIT_SECONDS", 0.1)
    result = fake_renderer(monkeypatch, lambda stream: None)  # never accepts
    assert result.status == "render_unavailable"
    assert not result.attempted


def test_render_result_round_trip(monkeypatch):
    page = b"<html><body><h1>Pricing</h1></body></html>"

    def respond(stream):
        render.send(stream, {"accepted": True})
        render.send(stream, {"status": "rendered", "html": base64.b64encode(page).decode()})

    result = fake_renderer(monkeypatch, respond)
    assert (result.status, result.html, result.attempted) == ("rendered", page, True)
