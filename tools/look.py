#!/usr/bin/env python3
"""Serve the folder over HTTP and take a first look at the page.

Used while building: starts a server on a free port, loads the page in Chromium,
prints console errors, and saves screenshots to browser/.
"""
from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def serve(directory: Path, port: int = 0):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    httpd = socketserver.TCPServer(("127.0.0.1", port), handler)
    httpd.allow_reuse_address = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, httpd.server_address[1]


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/browser/dr")
    out.mkdir(parents=True, exist_ok=True)
    httpd, port = serve(ROOT)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="en-US")
            errors = []
            page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="load")
            page.wait_for_timeout(1500)
            print("ready:", page.evaluate("document.documentElement.dataset.ready"))
            print("rows:", page.locator("[data-testid=item-row]").count())
            print("count text:", page.inner_text("#resultCount"), "|", page.inner_text("#liveText"))
            print("errors:", errors or "none")
            page.screenshot(path=str(out / "desk.png"), full_page=False)
            page.screenshot(path=str(out / "desk-full.png"), full_page=True)
            browser.close()
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    main()
