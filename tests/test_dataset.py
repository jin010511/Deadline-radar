"""The shipped dataset: is it complete, consistent, English-only, and in order?"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "data" / "deadlines.json").read_text(encoding="utf-8"))

REQUIRED = {"id", "source", "kind", "title", "organizer", "url", "deadline", "precision",
            "zone", "label", "prize", "themes", "eligibility", "region"}
HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff]")


def test_header():
    assert DATA["schema"] == 1
    assert DATA["timezone"] == "Asia/Seoul"
    datetime.fromisoformat(DATA["generated_at"])
    assert DATA["sources"], "no source was recorded"


def test_every_source_reports_its_state():
    for source in DATA["sources"]:
        assert source["status"] in {"ok", "failed"}
        assert source["name"] and source["url"]
        assert datetime.fromisoformat(source["fetched_at"])
        if source["status"] == "failed":
            assert source["error"]


def test_items_are_complete():
    for item in DATA["items"]:
        missing = REQUIRED - set(item)
        assert not missing, f"{item.get('id')} missing {missing}"
        assert item["title"].strip()
        assert item["url"].startswith("http")
        assert item["kind"] in {"hackathon", "grant", "scholarship", "other"}
        assert item["precision"] in {"instant", "day"}
        assert item["label"].strip()
        assert isinstance(item["prize"], dict) and "type" in item["prize"]
        assert isinstance(item["eligibility"], dict) and "tags" in item["eligibility"]


def test_ids_are_unique():
    ids = [i["id"] for i in DATA["items"]]
    assert len(ids) == len(set(ids))


def test_deadlines_have_a_zone_and_are_in_the_future():
    generated = datetime.fromisoformat(DATA["generated_at"])
    for item in DATA["items"]:
        deadline = datetime.fromisoformat(item["deadline"])
        assert deadline.tzinfo is not None, item["id"]
        assert deadline > generated, item["id"]


def test_items_are_sorted_by_deadline():
    stamps = [datetime.fromisoformat(i["deadline"]) for i in DATA["items"]]
    assert stamps == sorted(stamps)


def test_counts_match_the_items():
    counts = DATA["counts"]
    assert counts["total"] == len(DATA["items"])
    assert counts["instant_precision"] + counts["day_precision"] == counts["total"]
    for kind in ("hackathon", "grant", "scholarship"):
        assert counts[kind] == sum(1 for i in DATA["items"] if i["kind"] == kind)


def test_no_html_leaked_into_text_fields():
    for item in DATA["items"]:
        for field in ("title", "organizer", "label"):
            assert "<" not in item[field], (item["id"], field)
        assert "<" not in (item["prize"].get("text") or "")


def test_dataset_is_english_only():
    """The hackathon requires a 100% English product; the data counts as product."""
    raw = (ROOT / "data" / "deadlines.json").read_text(encoding="utf-8")
    hangul = HANGUL.findall(raw)
    assert not hangul, f"Hangul in the dataset: {''.join(hangul[:20])}"
    assert not CJK.search(raw), "CJK characters in the dataset"
    for item in DATA["items"]:
        assert not HANGUL.search(item["title"])
        assert not HANGUL.search(item["label"])


def test_precision_is_justified_by_the_source_shape():
    """A hackathon item that claims an instant must carry an offset, and a grant a date."""
    for item in DATA["items"]:
        if item["precision"] == "instant":
            assert re.search(r"[+-]\d{2}:\d{2}$", item["deadline"]), item["id"]
        else:
            assert item["deadline"].endswith("T00:00:00-05:00") or "T00:00:00" in item["deadline"], item["id"]


@pytest.mark.parametrize("feed,expected", [
    ("data/feeds/deadlines.ics", lambda d: len(d["items"])),
    ("data/feeds/next-30-days.ics", lambda d: None),
])
def test_feeds_exist_and_are_calendars(feed, expected):
    path = ROOT / feed
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    assert text.startswith("BEGIN:VCALENDAR\r\n")
    assert text.rstrip().endswith("END:VCALENDAR")
    events = text.count("BEGIN:VEVENT")
    want = expected(DATA)
    if want is not None:
        assert events == want
    assert events > 0
