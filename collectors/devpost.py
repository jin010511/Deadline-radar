"""Devpost collector.

Two calls per opportunity, both to Devpost itself:

1. ``https://devpost.com/api/hackathons?page=N`` — the public listing feed the
   site's own hackathon browser uses. It carries title, organizer, themes, prize
   counts, participant count and the printed submission period.
2. The hackathon's own page — it carries the one fact the feed does not: the
   deadline as an instant with its UTC offset (``data-iso-date``), plus the
   eligibility bullets and their excluded-country tooltip.

No login, no key, no HTML guessing beyond those two attributes.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from . import normalize as nz
from .httpcache import fetch, fetch_json

API = "https://devpost.com/api/hackathons?page={page}"
ET = ZoneInfo("America/New_York")

_TAG = re.compile(r"<[^>]+>")
_DEADLINE = re.compile(r'data-iso-date="([^"]+)"')
_ELIG_BLOCK = re.compile(r'<ul[^>]*id="eligibility-list"[^>]*>(.*?)</ul>', re.S | re.I)
_LI = re.compile(r"<li[^>]*>(.*?)</li>", re.S | re.I)


def parse_detail(html: str) -> dict:
    """Extract the deadline instant, eligibility bullets and exclusions."""
    m = _DEADLINE.search(html or "")
    deadline = nz.parse_iso_instant(m.group(1)) if m else None
    lines: list[str] = []
    exclusions: list[str] = []
    block = _ELIG_BLOCK.search(html or "")
    if block:
        for raw in _LI.findall(block.group(1)):
            text = nz.clean_text(_TAG.sub(" ", raw))
            if text:
                lines.append(text)
        exclusions = nz.exclusions_from_html(block.group(1))
    return {"deadline": deadline, "eligibility_lines": lines, "exclusions": exclusions}


def item_from(record: dict, detail: dict, now: datetime) -> dict | None:
    """Merge one feed record with its parsed page into the shared item schema."""
    period_start, period_end = nz.parse_period(record.get("submission_period_dates", ""))
    deadline: datetime | None = detail.get("deadline")
    precision = "instant"
    if deadline is not None:
        deadline = deadline.astimezone(ET)
    if deadline is None:
        if period_end is None:
            return None
        # The feed prints a date and nothing else. Say so: midnight local, day precision.
        deadline = datetime(period_end.year, period_end.month, period_end.day, tzinfo=ET)
        precision = "day"

    opens = None
    if period_start:
        opens = datetime(period_start.year, period_start.month, period_start.day, tzinfo=ET)
    if deadline <= now:
        return None

    prizes = record.get("prizes_counts") or {}
    cash = int(prizes.get("cash") or 0)
    other = int(prizes.get("other") or 0)
    amount = nz.money(record.get("prize_amount", ""))
    prize_text = nz.clean_text(re.sub(r"<[^>]+>", "", record.get("prize_amount") or ""))
    if amount:
        prize_text = f"${int(amount):,}"
    elif not re.sub(r"[^0-9.]", "", prize_text).strip("0."):
        prize_text = ""  # "$0", "CAD 0", "Prizes worth 0": the feed has no total to show
    elig = nz.eligibility_tags(detail.get("eligibility_lines") or [])
    tags = elig["tags"]
    region = "worldwide"
    region_note = ""
    if "us_only" in tags and "worldwide" not in tags:
        region = "us"
    exclusions = detail.get("exclusions") or []
    if exclusions:
        region_note = "Excluded: " + ", ".join(exclusions)

    return {
        "id": f"devpost:{record.get('id')}",
        "source": "devpost",
        "kind": "hackathon",
        "title": nz.clean_text(record.get("title")),
        "organizer": nz.clean_text(record.get("organization_name")),
        "url": (record.get("url") or "").strip(),
        "opens": nz.iso(opens),
        "deadline": deadline.isoformat(),
        "precision": precision,
        "zone": str(deadline.tzinfo),
        "label": nz.deadline_label(deadline, precision),
        "prize": {
            "amount_usd": int(amount) if amount else None,
            "text": prize_text,
            "cash_prizes": cash,
            "other_prizes": other,
            "type": nz.prize_type(cash, other, amount),
        },
        "themes": [nz.clean_text(t.get("name")) for t in (record.get("themes") or [])],
        "eligibility": elig,
        "region": region,
        "region_note": region_note,
        "excluded_countries": exclusions,
        "participants": record.get("registrations_count"),
        "location": nz.clean_text((record.get("displayed_location") or {}).get("location")),
        "invite_only": bool(record.get("invite_only")),
    }


def collect(pages: int = 10, limit: int = 110, offline: bool = False) -> tuple[list[dict], dict]:
    now = datetime.now(timezone.utc)
    records: list[dict] = []
    for page in range(1, pages + 1):
        payload = fetch_json(API.format(page=page), max_age=3600, offline=offline)
        batch = payload.get("hackathons") or []
        if not batch:
            break
        records.extend(batch)

    # Skip what the feed already marks ended, then fetch the page for the rest.
    kept_feed: list[dict] = []
    for rec in records:
        if rec.get("open_state") == "ended":
            continue
        _, end = nz.parse_period(rec.get("submission_period_dates", ""))
        if end and end < (now.astimezone(ET).date()):
            continue
        kept_feed.append(rec)
    kept_feed = kept_feed[:limit]

    items: list[dict] = []
    failed = 0
    for rec in kept_feed:
        try:
            html = fetch(rec.get("url", ""), max_age=6 * 3600, offline=offline)
        except Exception:
            html = ""
            failed += 1
        detail = parse_detail(html) if html else {"deadline": None, "eligibility_lines": [], "exclusions": []}
        item = item_from(rec, detail, now)
        if item:
            items.append(item)

    meta = {"records": len(records), "pages_requested": pages, "candidates": len(kept_feed),
            "items": len(items), "page_failures": failed}
    return items, meta


if __name__ == "__main__":
    got, stats = collect()
    print(stats)
    for it in got[:5]:
        print(it["deadline"], it["precision"], it["title"][:60], it["eligibility"]["tags"])
