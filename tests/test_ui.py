"""The page itself, driven in Chromium: filters, bookmarks, collisions, .ics export.

Every assertion is made against the real shipped data/deadlines.json — the same
file GitHub Pages serves — so a build that breaks the data breaks these tests.
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import re
import socketserver
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SYSLIBS = "/workspace/syslibs/usr/lib/x86_64-linux-gnu"
if Path(SYSLIBS).exists():
    os.environ["LD_LIBRARY_PATH"] = SYSLIBS + ":" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright  # noqa: E402

DATA = json.loads((ROOT / "data" / "deadlines.json").read_text(encoding="utf-8"))
HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")


@pytest.fixture(scope="session")
def server():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture()
def page(browser, server):
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="en-US",
                              timezone_id="Asia/Seoul", accept_downloads=True)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
    pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    pg.goto(server + "/index.html", wait_until="load")
    pg.wait_for_selector("[data-testid=item-row]", timeout=15000)
    pg.errors = errors  # type: ignore[attr-defined]
    yield pg
    ctx.close()


def rows(page):
    return page.locator("[data-testid=item-row]")


def test_page_loads_every_deadline(page):
    assert rows(page).count() == len(DATA["items"])
    assert page.evaluate("document.documentElement.dataset.ready") == "1"
    assert page.inner_text("#liveText").startswith(str(len([s for s in DATA["sources"] if s["status"] == "ok"])) + " source")
    assert not page.errors, page.errors


def test_search_narrows_the_board(page):
    page.fill("#search", "hack the fashion")
    page.wait_for_timeout(250)
    assert 0 < rows(page).count() < len(DATA["items"])
    assert page.locator("[data-testid=item-row] h3").first.inner_text().lower().find("hack") != -1
    page.fill("#search", "")
    page.wait_for_timeout(250)
    assert rows(page).count() == len(DATA["items"])


def test_kind_chips_filter(page):
    grants = sum(1 for i in DATA["items"] if i["kind"] == "grant")
    page.click("[data-testid=kind-chips] button[data-kind=grant]")
    page.wait_for_timeout(250)
    assert rows(page).count() == grants
    kinds = {rows(page).nth(i).get_attribute("data-kind") for i in range(rows(page).count())}
    assert kinds == {"grant"}
    page.click("[data-testid=kind-chips] button[data-kind=grant]")
    page.wait_for_timeout(250)
    assert rows(page).count() == len(DATA["items"])


def test_urgency_filter_only_shows_the_next_three_days(page):
    page.click("[data-testid=urgency-chips] button[data-u='3']")
    page.wait_for_timeout(250)
    labels = [rows(page).nth(i).locator(".dday").inner_text() for i in range(rows(page).count())]
    assert labels, "the next three days should not be empty"
    for label in labels:
        assert label in {"TODAY", "D-1", "D-2", "D-3"}, label


def test_eligibility_filter_uses_the_profile(page):
    page.click("#profileFilter button[data-f=open]")
    page.wait_for_timeout(250)
    count = rows(page).count()
    assert 0 < count < len(DATA["items"])
    states = {rows(page).nth(i).get_attribute("data-match") for i in range(count)}
    assert states == {"open"}

    page.click("#profileFilter button[data-f=check]")
    page.wait_for_timeout(250)
    assert rows(page).count() > 0
    states = {rows(page).nth(i).get_attribute("data-match") for i in range(rows(page).count())}
    assert states == {"check"}


def test_profile_changes_the_verdict(page):
    before = page.inner_text("#profileVerdict")
    page.select_option("#pCountry", "US")
    page.wait_for_timeout(250)
    after = page.inner_text("#profileVerdict")
    assert before != after
    assert "open to you" in after


def test_bookmark_survives_a_reload(page):
    first = rows(page).first
    title = first.locator("h3").inner_text()
    first.locator(".star").click()
    page.wait_for_timeout(200)
    assert page.inner_text("#savedCount") == "1"
    page.reload(wait_until="load")
    page.wait_for_selector("[data-testid=item-row]")
    assert page.inner_text("#savedCount") == "1"
    page.click("#btnSaved")
    page.wait_for_timeout(250)
    assert rows(page).count() == 1
    assert rows(page).first.locator("h3").inner_text() == title


def test_saving_two_neighbours_warns_about_the_collision(page):
    rows(page).nth(0).locator(".star").click()
    rows(page).nth(1).locator(".star").click()
    page.wait_for_timeout(250)
    note = page.locator("#clashNote")
    assert note.is_visible()
    assert "within 48 hours" in note.inner_text()


def test_exporting_the_saved_list_writes_a_calendar(page):
    rows(page).first.locator(".star").click()
    page.wait_for_timeout(200)
    with page.expect_download() as info:
        page.click("#btnExportSaved")
    download = info.value
    path = download.path()
    text = Path(path).read_bytes().decode("utf-8")
    assert text.startswith("BEGIN:VCALENDAR\r\n")
    assert text.count("BEGIN:VEVENT") == 1
    assert text.count("BEGIN:VALARM") == 2
    assert "SUMMARY:" in text and "DTSTAMP:" in text
    assert download.suggested_filename.endswith(".ics")
    for line in text.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75


def test_export_respects_the_filter(page):
    page.click("[data-testid=kind-chips] button[data-kind=grant]")
    page.wait_for_timeout(250)
    expected = rows(page).count()
    with page.expect_download() as info:
        page.click("#btnExportFiltered")
    text = Path(info.value.path()).read_bytes().decode("utf-8")
    assert text.count("BEGIN:VEVENT") == expected


def test_drawer_explains_the_verdict(page):
    rows(page).first.click()
    page.wait_for_selector("#drawer:not([hidden])")
    assert page.locator(".d-title").inner_text().strip()
    assert page.locator(".reason").count() >= 1
    assert page.locator(".d-section a[href^='http']").count() >= 1
    page.keyboard.press("Escape")
    page.wait_for_selector("#drawer", state="hidden")


def test_adding_your_own_deadline_joins_the_radar(page):
    page.click("#btnAdd")
    page.fill("#addTitleInput", "Korean Government Scholarship — embassy track")
    page.fill("#addDate", "2027-02-03")
    page.select_option("#addKind", "scholarship")
    page.click("#addForm button[type=submit]")
    page.wait_for_timeout(400)
    assert rows(page).count() == len(DATA["items"]) + 1
    page.fill("#search", "embassy track")
    page.wait_for_timeout(250)
    assert rows(page).count() == 1
    assert rows(page).first.get_attribute("data-kind") == "scholarship"
    page.reload(wait_until="load")
    page.wait_for_selector("[data-testid=item-row]")
    page.fill("#search", "embassy track")
    page.wait_for_timeout(250)
    assert rows(page).count() == 1, "a deadline you added should survive the reload"


def test_empty_state_offers_a_way_back(page):
    page.fill("#search", "zzzz-no-such-deadline")
    page.wait_for_timeout(250)
    assert rows(page).count() == 0
    assert page.locator("#empty").is_visible()
    page.click("#emptyReset")
    page.wait_for_timeout(250)
    assert rows(page).count() == len(DATA["items"])


def test_every_visible_string_is_english(page):
    body = page.inner_text("body")
    assert not HANGUL.search(body), "Hangul found in the interface"
    for chunk in [page.inner_text("#provenance"), page.inner_text("#profileVerdict"),
                  page.inner_text("#resultSub")]:
        assert chunk.strip()


def test_no_horizontal_overflow(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_phone_layout_keeps_the_essentials(browser, server):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-US",
                              timezone_id="Asia/Seoul", is_mobile=True, has_touch=True)
    pg = ctx.new_page()
    pg.goto(server + "/index.html", wait_until="load")
    pg.wait_for_selector("[data-testid=item-row]")
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    assert rows(pg).count() == len(DATA["items"])
    box = pg.locator("#radarSvg").bounding_box()
    assert box and box["height"] > 100
    pg.click("#btnExportFiltered")
    pg.wait_for_timeout(300)
    ctx.close()


def test_calendar_feed_is_reachable(page, server):
    response = page.request.get(server + "/data/feeds/deadlines.ics")
    assert response.ok
    body = response.text()
    assert body.startswith("BEGIN:VCALENDAR")
    assert body.count("BEGIN:VEVENT") == len(DATA["items"])
