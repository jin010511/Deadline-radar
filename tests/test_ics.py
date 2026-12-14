"""The calendar files: RFC 5545 shape, folding, escaping, reminders."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from collectors import icsgen

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "data" / "deadlines.json").read_text(encoding="utf-8"))

EXACT = {
    "id": "devpost:1", "kind": "hackathon", "title": "Arbiter Hacks, V1; round 2",
    "url": "https://arbiter.devpost.com/",
    "deadline": "2027-01-17T17:00:00-05:00", "precision": "instant",
    "label": "January 17, 2027 · 17:00 EST",
    "prize": {"amount_usd": 7800, "text": "$7,800", "type": "cash"},
    "eligibility": {"text": ["Students only", "Ages 13+ only"], "tags": ["students_only"]},
}
DAY_ONLY = dict(EXACT, id="grantsgov:2", kind="grant", precision="day",
                deadline="2027-01-05T00:00:00-05:00", label="January 5, 2027",
                prize={"amount_usd": None, "text": "", "type": "none"},
                eligibility={"text": [], "tags": []})


def lines_of(text: str) -> list[str]:
    assert "\r\n" in text
    return text.split("\r\n")


def unfold(text: str) -> str:
    return text.replace("\r\n ", "")


def test_calendar_wrapper():
    text = icsgen.calendar([EXACT], now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    assert text.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n")
    assert "METHOD:PUBLISH" in text
    assert text.endswith("END:VCALENDAR\r\n")


def test_every_line_folds_at_75_octets():
    text = icsgen.calendar(DATA["items"][:40], now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    for line in lines_of(text):
        assert len(line.encode("utf-8")) <= 75, line


def test_folding_keeps_utf8_whole():
    long = "SUMMARY:" + "é" * 60
    folded = icsgen.fold(long)
    assert "\r\n " in folded
    assert unfold(folded + "\r\n") == long + "\r\n"
    for part in folded.split("\r\n"):
        assert len(part.encode("utf-8")) <= 75


def test_text_escaping():
    text = icsgen.calendar([EXACT], now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    joined = unfold(text)
    assert "SUMMARY:Hackathon deadline: Arbiter Hacks\\, V1\\; round 2" in joined


def test_exact_deadline_is_utc_and_day_deadline_is_all_day():
    exact = unfold(icsgen.calendar([EXACT], now=datetime(2026, 12, 14, tzinfo=timezone.utc)))
    day = unfold(icsgen.calendar([DAY_ONLY], now=datetime(2026, 12, 14, tzinfo=timezone.utc)))
    assert "DTSTART:20270117T220000Z" in exact
    assert "DTSTART;VALUE=DATE:20270105" in day
    assert "DTEND;VALUE=DATE:20270106" in day


def test_two_reminders_per_event():
    text = icsgen.calendar([EXACT, DAY_ONLY], now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    assert text.count("BEGIN:VALARM") == 4
    assert "TRIGGER:-P7D" in text and "TRIGGER:-P2D" in text


def test_description_carries_the_source_and_the_caveat():
    text = unfold(icsgen.calendar([EXACT], now=datetime(2026, 12, 14, tzinfo=timezone.utc)))
    assert "Source: https://arbiter.devpost.com/" in text
    assert "confirm the deadline on the source page" in text


def test_uids_are_unique_and_stable():
    a = icsgen.calendar(DATA["items"], now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    b = icsgen.calendar(DATA["items"], now=datetime(2026, 12, 14, tzinfo=timezone.utc),
                        stamp=datetime(2026, 12, 20, tzinfo=timezone.utc))
    uids_a = [l for l in unfold(a).split("\r\n") if l.startswith("UID:")]
    uids_b = [l for l in unfold(b).split("\r\n") if l.startswith("UID:")]
    assert len(uids_a) == len(set(uids_a)) == len(DATA["items"])
    assert uids_a == uids_b, "a rebuild must update the event, not duplicate it"


def test_events_are_balanced():
    text = unfold(icsgen.calendar(DATA["items"], now=datetime(2026, 12, 14, tzinfo=timezone.utc)))
    assert text.count("BEGIN:VEVENT") == text.count("END:VEVENT")
    assert text.count("BEGIN:VALARM") == text.count("END:VALARM")


def test_write_feeds(tmp_path):
    out = icsgen.write_feeds(DATA["items"], tmp_path,
                             now=datetime.fromisoformat(DATA["generated_at"]))
    assert out["all_count"] == len(DATA["items"])
    assert Path(out["all"]).exists() and Path(out["soon"]).exists()
    soon = Path(out["soon"]).read_text(encoding="utf-8")
    assert soon.count("BEGIN:VEVENT") == out["soon_count"]
    assert soon.count("BEGIN:VEVENT") <= out["all_count"]
