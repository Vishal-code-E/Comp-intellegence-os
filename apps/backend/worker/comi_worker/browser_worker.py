"""Network-disabled Playwright worker. All navigation data arrives over a Unix socket.

Protocol (one render per connection, newline-delimited JSON, see render.py):
  worker -> browser  {"url", "user_agent"}
  browser -> worker  {"accepted": true}          render clock starts here
  browser -> worker  {"url", "kind"}             per forwarded request
  worker -> browser  {"status", "headers", "body"} or {} to abort
  browser -> worker  {"status", "html"?}         final result
"""

from __future__ import annotations

import base64
import os
import socket
import threading
import time
from pathlib import Path

from comi_worker.render import FORWARDED_KINDS, MAX_HTML, MAX_REQUESTS, TIMEOUT_SECONDS, receive, send

# Past the render deadline the HTTP worker has already given up. If Chromium
# does not close within this grace, the process exits; with `init: true` the
# container runtime then reaps the whole Chromium process tree and restarts it.
WATCHDOG_GRACE_SECONDS = 5
BACKLOG = 16  # queued HTTP workers wait for "accepted", not for the socket


def render(stream, url: str, user_agent: str, deadline: float) -> dict:
    from playwright.sync_api import Error, TimeoutError, sync_playwright

    def remaining_ms(cap: float | None = None) -> float:
        left = max(1.0, (deadline - time.monotonic()) * 1000)
        return min(left, cap) if cap is not None else left

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(chromium_sandbox=True, timeout=remaining_ms())
            context = browser.new_context(
                accept_downloads=False, service_workers="block", user_agent=user_agent,
            )
            page = context.new_page()
            forwarded = 0
            capped = False

            def route_request(route):
                nonlocal forwarded, capped
                request = route.request
                # Images, fonts, media and anything else are never fetched and
                # do not count against the request cap.
                if (request.method != "GET" or request.resource_type not in FORWARDED_KINDS
                        or not request.url.startswith(("https://", "http://"))
                        or (request.is_navigation_request() and request.frame != page.main_frame)):
                    route.abort()
                    return
                forwarded += 1
                if capped or forwarded > MAX_REQUESTS + 1:  # the document plus subrequests
                    capped = True
                    route.abort()
                    return
                send(stream, {"url": request.url, "kind": request.resource_type})
                result = receive(stream)
                if not result:
                    route.abort()
                    return
                route.fulfill(status=result["status"], headers=result["headers"],
                              body=base64.b64decode(result["body"], validate=True))

            context.route("**/*", route_request)
            context.route_web_socket("**/*", lambda ws: ws.close())
            page.on("download", lambda download: download.cancel())
            page.goto(url, wait_until="load", timeout=remaining_ms())
            # Give asynchronous hydration a bounded window after the load event.
            try:
                page.wait_for_load_state("networkidle", timeout=remaining_ms(1_500))
            except TimeoutError:
                pass
            if capped:
                return {"status": "render_request_limit"}
            html = page.content().encode("utf-8")
            if len(html) > MAX_HTML:
                return {"status": "render_failed"}
            return {"status": "rendered", "html": base64.b64encode(html).decode("ascii")}
    except TimeoutError:
        return {"status": "render_timeout"}
    except Error:
        return {"status": "render_failed"}


def serve(connection: socket.socket) -> None:
    connection.settimeout(TIMEOUT_SECONDS + WATCHDOG_GRACE_SECONDS)
    with connection, connection.makefile("rwb") as stream:
        job = receive(stream)
        send(stream, {"accepted": True})
        # Finish slightly before the HTTP worker's deadline so the result
        # usually arrives in time to be used.
        deadline = time.monotonic() + TIMEOUT_SECONDS - 0.5
        watchdog = threading.Timer(TIMEOUT_SECONDS + WATCHDOG_GRACE_SECONDS, os._exit, args=(124,))
        watchdog.daemon = True
        watchdog.start()
        try:
            send(stream, render(stream, job["url"], job["user_agent"], deadline))
        finally:
            watchdog.cancel()


def main() -> None:
    path = Path(os.environ["COMI_RENDERER_SOCKET"])
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        path.chmod(0o660)  # renderer and HTTP worker share uid/gid 10001
        listener.listen(BACKLOG)
        while True:  # one Chromium at a time keeps memory within the container limit
            connection, _ = listener.accept()
            try:
                serve(connection)
            except (OSError, ValueError, KeyError, TypeError):
                pass


if __name__ == "__main__":
    main()
