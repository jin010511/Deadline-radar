"""Collector rules: dates, eligibility, prize parsing, dedupe, and one honest build.

The live network is not touched here. Every case is either a string the sources
actually print or a saved fixture, so this file keeps passing on a plane.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from collectors import devpost, grants
from collectors import normalize as nz

ROOT = Path(__file__).resolve().parents[1]


# ---------- periods ----------
@pytest.mark.parametrize("text,start,end", [
    ("Oct 27 - Dec 22, 2026", date(2026, 10, 27), date(2026, 12, 22)),
    ("Nov 11, 2026 - Jan 11, 2027", date(2026, 11, 11), date(2027, 1, 11)),
    ("Jan 02 - 17, 2027", date(2027, 1, 2), date(2027, 1, 17)),
    ("Dec 18 – 20, 2026", date(2026, 12, 18), date(2026, 12, 20)),
    ("Dec 01, 2026 - Jan 25, 2027", date(2026, 12, 1), date(2027, 1, 25)),
    ("Sep 30 - Jan 05, 2027", date(2026, 9, 30), date(2027, 1, 5)),
])
def test_period_shapes(text, start, end):
    assert nz.parse_period(text) == (start, end)


def test_period_rejects_nonsense():
    assert nz.parse_period("") == (None, None)
    assert nz.parse_period("rolling admissions") == (None, None)


def test_single_month_day_parses_to_same_day():
    start, end = nz.parse_period("Mar 04, 2027")
    assert start == end == date(2027, 3, 4)


# ---------- instants ----------
def test_iso_instant_keeps_offset():
    dt = nz.parse_iso_instant("2027-01-17T17:00:00-05:00")
    assert dt is not None and dt.utcoffset().total_seconds() == -5 * 3600
    assert dt.astimezone(timezone.utc).hour == 22


def test_iso_instant_needs_a_zone():
    assert nz.parse_iso_instant("2027-01-17T17:00:00") is None
    assert nz.parse_iso_instant("") is None


@pytest.mark.parametrize("text,hour,utcoff", [
    ("Dec 14, 2026 5:00:00 PM EST", 17, -5),
    ("Jul 04, 2027 11:59:00 PM EDT", 23, -4),
    ("Jan 01, 2027 12:30:00 AM EST", 0, -5),
])
def test_grants_response_date(text, hour, utcoff):
    dt = nz.parse_response_date(text)
    assert dt is not None
    assert dt.hour == hour
    assert dt.utcoffset().total_seconds() == utcoff * 3600


def test_grants_response_date_refuses_unknown_zone():
    assert nz.parse_response_date("Dec 14, 2026 5:00:00 PM XYZ") is None


def test_us_date():
    assert nz.parse_us_date("12/14/2026") == date(2026, 12, 14)
    assert nz.parse_us_date("14/12/2026") is None


# ---------- labels and countdowns ----------
def test_label_carries_zone_name():
    dt = datetime(2026, 12, 22, 17, 0, tzinfo=devpost.ET)
    assert nz.deadline_label(dt, "instant") == "December 22, 2026 · 17:00 EST"
    assert nz.deadline_label(dt, "day") == "December 22, 2026"


def test_dday_states():
    now = datetime(2026, 12, 14, 5, 0, tzinfo=timezone.utc)
    et = devpost.ET
    cases = {
        "2026-12-14T17:00:00-05:00": ("today", "TODAY"),
        "2026-12-17T17:00:00-05:00": ("critical", "D-3"),
        "2026-12-21T17:00:00-05:00": ("warn", "D-7"),
        "2027-01-20T17:00:00-05:00": ("ok", "D-37"),
        "2026-12-13T17:00:00-05:00": ("closed", "CLOSED"),
    }
    for iso, (state, label) in cases.items():
        got = nz.dday(datetime.fromisoformat(iso), now, "instant")
        assert (got["state"], got["label"]) == (state, label), iso
    assert et is not None


# ---------- prize ----------
@pytest.mark.parametrize("raw,value", [
    ("$<span data-currency-value>120,000</span>", 120000.0),
    ("$<span data-currency-value>0</span>", None),
    ("", None),
    ("$5,000 in prizes", 5000.0),
])
def test_money(raw, value):
    assert nz.money(raw) == value


def test_prize_type():
    assert nz.prize_type(7, 1, 120000) == "mixed"
    assert nz.prize_type(3, 0, None) == "cash"
    assert nz.prize_type(0, 5, None) == "other"
    assert nz.prize_type(0, 0, None) == "none"


# ---------- eligibility ----------
def test_eligibility_bullets_become_tags():
    lines = ["Ages 13+ only", "Students only",
             "Companies/professional organizations excluded from participation",
             "All countries/territories, excluding standard exceptions"]
    got = nz.eligibility_tags(lines)
    assert got["age_min"] == 13
    assert set(got["tags"]) == {"age_13+", "students_only", "no_companies", "worldwide"}
    assert got["text"][0] == "Ages 13+ only"


def test_eligibility_is_silent_when_the_page_is_silent():
    got = nz.eligibility_tags([])
    assert got["tags"] == [] and got["age_min"] is None


def test_excluded_countries_tooltip():
    fragment = ('<span data-tooltip title="Brazil, Crimea, Cuba, Iran, North Korea">standard exceptions</span>')
    assert "North Korea" in nz.exclusions_from_html(fragment)
    assert nz.exclusions_from_html("<span>nothing here</span>") == []


# ---------- dedupe ----------
def test_dedupe_by_url_then_title():
    items = [
        {"title": "Arbiter Hacks V1", "organizer": "Arbiter", "url": "https://arbiter.devpost.com/"},
        {"title": "Arbiter Hacks V1", "organizer": "Arbiter", "url": "https://arbiter.devpost.com/?ref=x"},
        {"title": "Arbiter Hacks v1", "organizer": "Arbiter", "url": "https://elsewhere.example/"},
        {"title": "GenHacks", "organizer": "Gen", "url": "https://genhacks.devpost.com/"},
    ]
    kept, dropped = nz.dedupe(items)
    assert dropped == 2
    assert [i["title"] for i in kept] == ["Arbiter Hacks V1", "GenHacks"]


# ---------- devpost page ----------
PAGE = """
<div class="deadline" data-date-info-tag data-iso-date="2027-01-17T17:00:00-05:00">
  <span data-dates-text>Deadline: Jan 17, 2027 @ 5:00pm EST</span>
</div>
<div class="requirements-col">
  <ul id="eligibility-list" class="no-bullet">
    <li>Ages 13+ only</li>
    <li>Students only</li>
    <li>Companies/professional organizations excluded from participation</li>
    <li>All countries/territories, excluding
      <span data-tooltip title="Brazil, Crimea, Cuba, Iran, North Korea" class="has-tip">standard exceptions</span></li>
  </ul>
</div>
"""

RECORD = {
    "id": 32103,
    "title": "Syntax Hacks 2026",
    "organization_name": "Syntax Hacks Team",
    "url": "https://syntax-hacks-2026.devpost.com/",
    "open_state": "open",
    "submission_period_dates": "Dec 14, 2026 - Jan 17, 2027",
    "prizes_counts": {"cash": 1, "other": 7},
    "prize_amount": "$<span data-currency-value>0</span>",
    "themes": [{"id": 1, "name": "Open Ended"}],
    "registrations_count": 401,
    "displayed_location": {"location": "Online"},
    "invite_only": False,
}


def test_devpost_detail_parse():
    got = devpost.parse_detail(PAGE)
    assert got["deadline"].timestamp() == datetime(2027, 1, 17, 22, 0, tzinfo=timezone.utc).timestamp()
    assert len(got["eligibility_lines"]) == 4
    assert "North Korea" in got["exclusions"]


def test_devpost_item_from_merges_feed_and_page():
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    item = devpost.item_from(RECORD, devpost.parse_detail(PAGE), now)
    assert item["id"] == "devpost:32103"
    assert item["kind"] == "hackathon"
    assert item["precision"] == "instant"
    assert item["deadline"].startswith("2027-01-17T17:00:00-05:00")
    assert item["label"] == "January 17, 2027 · 17:00 EST"
    assert item["prize"]["type"] == "mixed"
    assert item["prize"]["amount_usd"] is None
    assert item["prize"]["text"] == ""
    assert "students_only" in item["eligibility"]["tags"]
    assert item["region"] == "worldwide"


def test_devpost_falls_back_to_date_precision_without_an_instant():
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    item = devpost.item_from(RECORD, {"deadline": None, "eligibility_lines": [], "exclusions": []}, now)
    assert item["precision"] == "day"
    assert item["deadline"].startswith("2027-01-17T00:00:00-05:00")
    assert item["eligibility"]["tags"] == []


def test_devpost_drops_finished_hackathons():
    now = datetime(2027, 2, 1, tzinfo=timezone.utc)
    assert devpost.item_from(RECORD, devpost.parse_detail(PAGE), now) is None


# ---------- grants ----------
SYNOPSIS = {
    "agencyName": "National Geospatial-Intelligence Agency",
    "responseDate": "Jan 05, 2027 5:00:00 PM EST",
    "synopsisDesc": "All responsible sources may submit. " * 20,
    "awardCeiling": "500000",
    "applicantTypes": [{"id": "07", "description": "Individuals"}],
    "fundingActivityCategories": [{"description": "Science and Technology"}],
}

HIT = {"id": "351404", "title": "Genesis Mission Graduate Fellowship Pilot",
       "agency": "National Science Foundation", "openDate": "11/01/2026",
       "closeDate": "01/05/2027", "oppStatus": "posted"}


def test_grants_classifies_scholarships_by_name():
    assert grants.classify("Graduate Fellowship Pilot") == "scholarship"
    assert grants.classify("Aquatic Invasive Species Grants") == "grant"


def test_grants_applicant_tags():
    tags = grants.applicant_tags([{"id": "07", "description": "Individuals"},
                                 {"id": "99", "description": "Unrestricted"}])
    assert "individuals" in tags["tags"] and "unrestricted" in tags["tags"]
    assert grants.applicant_tags([{"id": "13", "description": "Nonprofits"}])["tags"] == ["check_text"]


def test_grants_item_from_keeps_the_response_time():
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    item = grants.item_from(HIT, {"data": {"synopsis": SYNOPSIS}}, now)
    assert item["kind"] == "scholarship"
    assert item["precision"] == "instant"
    assert item["deadline"].startswith("2027-01-05T17:00:00-05:00")
    assert item["region"] == "us"
    assert item["prize"]["amount_usd"] == 500000
    assert "U.S." in item["region_note"]


def test_grants_item_from_falls_back_to_the_close_date():
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    synopsis = dict(SYNOPSIS, responseDate="Jan 05, 2027 12:00:00 AM EST")
    item = grants.item_from(HIT, {"data": {"synopsis": synopsis}}, now)
    assert item["precision"] == "day"
    assert item["deadline"].startswith("2027-01-05T00:00:00-05:00")


# ---------- the dataset on disk ----------
def test_dataset_is_a_real_build():
    data = json.loads((ROOT / "data" / "deadlines.json").read_text(encoding="utf-8"))
    assert data["schema"] == nz.SCHEMA_VERSION
    assert data["items"], "the build produced no items"
    sources = {s["id"]: s for s in data["sources"]}
    assert sources["devpost"]["status"] == "ok"
    assert sources["devpost"]["items"] > 20
    kinds = {i["kind"] for i in data["items"]}
    assert {"hackathon", "grant"} <= kinds
