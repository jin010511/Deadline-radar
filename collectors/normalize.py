"""Normalization rules shared by every collector.

The only thing this module is allowed to do with a missing fact is mark it
missing. Dates are kept with the precision they arrived with (``instant`` when
the source publishes a time and an offset, ``day`` when it publishes only a
date), because a radar that invents 11:59pm is lying politely.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any

SCHEMA_VERSION = 1

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]

# Offset for the zone abbreviations the sources actually print. If a source ever
# prints something else, parse_response_date returns None instead of assuming.
ZONE_OFFSETS = {"EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6,
                "PST": -8, "PDT": -7, "UTC": 0, "GMT": 0}

_TOK = re.compile(r"(?P<mon>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?|(?P<num>\d{1,4})", re.I)


def clean_text(value: Any) -> str:
    """Decode entities, collapse whitespace, keep it plain unicode."""
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> list[tuple[str, str]]:
    return [(m.lastgroup or "", m.group(0)) for m in _TOK.finditer(text or "")]


def parse_period(text: str) -> tuple[date | None, date | None]:
    """Parse the period strings Devpost prints.

    Handles every shape the feed actually emits: ``Oct 27 - Dec 22, 2026``,
    ``Nov 11, 2026 - Jan 11, 2027`` and the abbreviated range ``Dec 18 – 20, 2026``
    where the closing day inherits its month.

    >>> parse_period("Oct 27 - Dec 22, 2026")
    (datetime.date(2026, 10, 27), datetime.date(2026, 12, 22))
    >>> parse_period("Nov 11, 2026 - Jan 11, 2027")[1]
    datetime.date(2027, 1, 11)
    >>> parse_period("Jan 02 - 17, 2027")[0]
    datetime.date(2027, 1, 2)
    >>> parse_period("Dec 18 – 20, 2026")[1]
    datetime.date(2026, 12, 20)
    >>> parse_period("")
    (None, None)
    """
    if not text:
        return None, None

    toks = _tokens(text)
    pairs: list[tuple[int, int]] = []
    years: list[int] = []
    used: set[int] = set()
    for i, (kind, value) in enumerate(toks):
        if i in used:
            continue
        if kind == "mon":
            month = MONTHS[value[:3].lower()]
            nxt = toks[i + 1] if i + 1 < len(toks) else ("", "")
            if nxt[0] == "num" and len(nxt[1]) <= 2 and 1 <= int(nxt[1]) <= 31:
                pairs.append((month, int(nxt[1])))
                used.add(i + 1)
        elif len(value) == 4 and 2000 <= int(value) <= 2099:
            years.append(int(value))
        elif len(pairs) == 1 and 1 <= int(value) <= 31:
            pairs.append((pairs[0][0], int(value)))
    if not pairs:
        return None, None

    def safe(month: int, day: int, year: int) -> date | None:
        try:
            return date(year, month, day)
        except ValueError:
            return None

    if len(pairs) == 1:
        year = years[0] if years else datetime.now(timezone.utc).year
        d = safe(pairs[0][0], pairs[0][1], year)
        return d, d

    (m1, d1), (m2, d2) = pairs[0], pairs[1]
    if len(years) >= 2:
        y1, y2 = years[0], years[1]
    elif len(years) == 1:
        y2 = years[0]
        y1 = y2 - 1 if (m1, d1) > (m2, d2) else y2
    else:
        return None, None
    return safe(m1, d1, y1), safe(m2, d2, y2)


def parse_iso_instant(text: str) -> datetime | None:
    """Parse an ISO-8601 timestamp, keeping its offset when one is present."""
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt


def parse_response_date(text: str) -> datetime | None:
    """Parse grants.gov's ``Dec 14, 2026 12:00:00 AM EST`` style timestamps."""
    m = re.match(r"(?P<rest>[A-Z][a-z]{2}\s+\d{1,2},\s+20\d{2})\s+"
                 r"(?P<h>\d{1,2}):(?P<min>\d{2}):(?P<s>\d{2})\s*(?P<ampm>AM|PM)\s+(?P<tz>[A-Z]{2,4})?",
                 clean_text(text))
    if not m:
        return None
    try:
        month = MONTHS[m.group("rest")[:3].lower()]
        day = int(re.search(r"\s(\d{1,2}),", m.group("rest")).group(1))
        year = int(re.search(r"(20\d{2})", m.group("rest")).group(1))
    except (KeyError, AttributeError):
        return None
    hour = int(m.group("h")) % 12
    if m.group("ampm") == "PM":
        hour += 12
    tz = (m.group("tz") or "").upper()
    if tz not in ZONE_OFFSETS:
        return None
    offset = timezone(timedelta(hours=ZONE_OFFSETS[tz]))
    return datetime(year, month, day, hour, int(m.group("min")), int(m.group("s")),
                    tzinfo=offset)


def parse_us_date(text: str) -> date | None:
    """Parse ``12/14/2026``."""
    m = re.match(r"(\d{1,2})/(\d{1,2})/(20\d{2})", clean_text(text))
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def deadline_label(dt: datetime, precision: str) -> str:
    """What the app prints next to a deadline, always with its zone."""
    if precision == "instant":
        zone = dt.tzname() or ""
        if zone.startswith("UTC") or zone.startswith("GMT"):
            zone = dt.strftime("UTC%z")
        clock = dt.strftime("%H:%M").lstrip("0").replace(":00", ":00")
        return f"{MONTH_NAMES[dt.month - 1]} {dt.day}, {dt.year} · {clock} {zone}".strip()
    return f"{MONTH_NAMES[dt.month - 1]} {dt.day}, {dt.year}"


def dday(deadline: datetime, now: datetime, precision: str = "instant") -> dict:
    """Days left, counted in the deadline's own zone, plus whole hours for instants."""
    local_now = now.astimezone(deadline.tzinfo)
    days = (deadline.date() - local_now.date()).days
    hours = (deadline - local_now).total_seconds() / 3600.0
    if hours < 0:
        state = "closed"
    elif days == 0:
        state = "today"
    elif days <= 3:
        state = "critical"
    elif days <= 7:
        state = "warn"
    else:
        state = "ok"
    return {"days": days, "hours": round(hours, 1), "state": state,
            "label": (f"D-{days}" if days > 0 else ("TODAY" if hours >= 0 else "CLOSED"))}


def prize_type(cash: int, other: int, amount: float | None) -> str:
    if cash and other:
        return "mixed"
    if cash or (amount and amount > 0):
        return "cash"
    if other:
        return "other"
    return "none"


def money(text: str) -> float | None:
    """Pull the first dollar amount out of Devpost's prize markup."""
    m = re.search(r"[\d,]+(?:\.\d+)?", clean_text(text).replace("$", " "))
    if not m:
        return None
    try:
        value = float(m.group(0).replace(",", ""))
    except ValueError:
        return None
    # "Prizes worth $120,000" and "$<span>120,000</span>" both land here.
    return value if value >= 100 else None


def eligibility_tags(lines: list[str]) -> dict:
    """Turn the eligibility bullets the hackathon page prints into tags.

    Anything the bullets do not say stays out of the tags, and the profile check
    later treats an untagged item as ``check`` rather than ``open``.
    """
    tags: list[str] = []
    text = " | ".join(clean_text(line) for line in lines if clean_text(line))
    age_min = None
    m = re.search(r"ages?\s+(\d{1,2})\s*\+", text, re.I)
    if m:
        age_min = int(m.group(1))
        tags.append(f"age_{age_min}+")
    if re.search(r"\bstudents?\s+only\b", text, re.I):
        tags.append("students_only")
    if re.search(r"companies|professional organisations|professional organizations", text, re.I):
        tags.append("no_companies")
    if re.search(r"\bhigh school\b", text, re.I):
        tags.append("high_school")
    if re.search(r"\binvite\b", text, re.I):
        tags.append("invite_only")
    if re.search(r"all countries|worldwide|international", text, re.I):
        tags.append("worldwide")
    if re.search(r"united states|u\.s\.|\bUSA\b", text, re.I):
        tags.append("us_only")
    return {"tags": tags, "age_min": age_min, "text": [clean_text(x) for x in lines if clean_text(x)]}


def exclusions_from_html(fragment: str) -> list[str]:
    """Read the excluded-countries tooltip, e.g. ``Brazil, Crimea, Cuba``."""
    m = re.search(r'data-tooltip[^>]*title="([^"]{3,300})"', fragment)
    if not m:
        m = re.search(r'title="([^"]{3,300})"[^>]*data-tooltip', fragment)
    if not m:
        return []
    return [clean_text(x) for x in m.group(1).split(",") if clean_text(x)]


def canonical_url(url: str) -> str:
    url = (url or "").strip().lower()
    url = re.sub(r"^https?://", "", url)
    url = url.split("#")[0].split("?")[0]
    return url.rstrip("/")


def title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", clean_text(title).lower()).strip()


def dedupe(items: list[dict]) -> tuple[list[dict], int]:
    """Drop the same opportunity reached twice (same URL, or same title+organizer).

    Devpost lists a hackathon under several theme pages, so the URL is the
    primary key and the title/organizer pair is the fallback.
    """
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    out: list[dict] = []
    dropped = 0
    for item in items:
        url_key = canonical_url(item.get("url", ""))
        t_key = f"{title_key(item.get('title', ''))}@{title_key(item.get('organizer', ''))}"
        if (url_key and url_key in seen_urls) or (t_key and t_key in seen_titles):
            dropped += 1
            continue
        if url_key:
            seen_urls.add(url_key)
        if t_key:
            seen_titles.add(t_key)
        out.append(item)
    return out, dropped


def sort_items(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda i: (i["deadline"], i["title"].lower()))
