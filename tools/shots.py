#!/usr/bin/env python3
"""Take the screenshots the README and the Devpost gallery use.

    python3 tools/shots.py

Serves the folder, drives the page, and writes screens/01..06.png at 1440x900
(desktop) plus one phone shot at 390x844.
"""
from __future__ import annotations

import functools
import http.server
import os
import socketserver
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "screens"
SYSLIBS = "/workspace/syslibs/usr/lib/x86_64-linux-gnu"
if Path(SYSLIBS).exists():
    os.environ["LD_LIBRARY_PATH"] = SYSLIBS + ":" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright  # noqa: E402


def main() -> None:
    OUT.mkdir(exist_ok=True)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/index.html"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US",
                                      timezone_id="Asia/Seoul", device_scale_factor=2)
            page = ctx.new_page()
            page.goto(url, wait_until="load")
            page.wait_for_selector("[data-testid=item-row]")
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "01-hero.png"))

            page.locator(".radar").scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            page.locator(".radar").screenshot(path=str(OUT / "02-radar.png"))

            page.evaluate("() => window.scrollTo(0, document.querySelector('#board').offsetTop - 70)")
            page.wait_for_timeout(350)
            page.screenshot(path=str(OUT / "03-board.png"))

            page.click("#profileFilter button[data-f=open]")
            page.wait_for_timeout(300)
            page.screenshot(path=str(OUT / "04-open-to-me.png"))
            page.click("#profileFilter button[data-f=all]")

            page.locator("[data-testid=item-row]").nth(2).click()
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "05-drawer.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(250)

            for i in range(2):
                page.locator("[data-testid=item-row]").nth(i).locator(".star").click()
                page.wait_for_timeout(200)
            page.evaluate("() => document.querySelector('.export-bar').scrollIntoView({block:'center'})")
            page.wait_for_timeout(350)
            page.screenshot(path=str(OUT / "06-saved-and-export.png"))

            phone = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-US",
                                        timezone_id="Asia/Seoul", is_mobile=True, has_touch=True,
                                        device_scale_factor=2)
            mp = phone.new_page()
            mp.goto(url, wait_until="load")
            mp.wait_for_selector("[data-testid=item-row]")
            mp.wait_for_timeout(400)
            mp.screenshot(path=str(OUT / "07-phone.png"))
            browser.close()
    finally:
        httpd.shutdown()
    print("wrote", sorted(p.name for p in OUT.glob("*.png")))


if __name__ == "__main__":
    main()
