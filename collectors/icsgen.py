"""iCalendar (RFC 5545) writer used for the prebuilt feeds.

The browser has its own copy of this logic in ``ics.js`` so that "export what I
filtered" works with no server; this module produces the same two feeds the page
links to, and the test suite checks both against the same rules:

* every timestamp for an exact deadline is written in UTC (``Z``), so no
  VTIMEZONE block has to be trusted by the calendar app;
* a date-only deadline is written as an all-day event, because claiming a time
  the publisher never printed would be the same lie with better formatting;
* lines fold at 75 octets, text escapes ``\\ ; ,`` and newlines;
* each event carries two reminders, 7 days and 2 days before.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

PRODID = "-//Deadline Radar//student deadline calendar//EN"
CALNAME = "Deadline Radar"


def esc(text: str) -> str:
    return (str(text or "")
            .replace("\\", "\\\\")
            .replace(";", "\\;")
            .replace(",", "\\,")
            .replace("\r\n", "\\n")
            .replace("\n", "\\n"))


def fold(line: str, limit: int = 75) -> str:
    """Fold on octet boundaries without splitting a UTF-8 character."""
    raw = line.encode("utf-8")
    if len(raw) <= limit:
        return line
    out: list[bytes] = []
    chunk, size = bytearray(), 0
    for ch in line:
        b = ch.encode("utf-8")
        if size + len(b) > limit:
            out.append(bytes(chunk))
            chunk, size = bytearray(), 0
            limit = 74  # continuation lines carry a leading space
        chunk += b
        size += len(b)
    if chunk:
        out.append(bytes(chunk))
    return ("\r\n ".join(p.decode("utf-8") for p in out))


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _local_day(dt: datetime) -> str:
    return dt.strftime("%Y%m%d")


def vevent(item: dict, now: datetime, stamp: datetime | None = None) -> list[str]:
    deadline = datetime.fromisoformat(item["deadline"])
    stamp = stamp or now
    kind = item.get("kind", "hackathon").upper()
    summary = f"{kind.title()} deadline: {item['title']}"
    description_parts = [item.get("label", "")]
    prize = (item.get("prize") or {})
    if prize.get("text"):
        description_parts.append(f"Prize: {prize['text']}")
    if item.get("eligibility", {}).get("text"):
        description_parts.append("Eligibility: " + " / ".join(item["eligibility"]["text"]))
    description_parts.append(f"Source: {item.get('url', '')}")
    description_parts.append("Added by Deadline Radar — always confirm the deadline on the source page.")

    lines = ["BEGIN:VEVENT",
             f"UID:{item['id']}@deadline-radar",
             f"DTSTAMP:{_utc(stamp)}"]
    if item.get("precision") == "instant":
        lines += [f"DTSTART:{_utc(deadline)}"]
    else:
        # All-day, owned by the zone the publisher used.
        end = deadline + timedelta(days=1)
        lines += [f"DTSTART;VALUE=DATE:{_local_day(deadline)}",
                  f"DTEND;VALUE=DATE:{_local_day(end)}"]
    lines += [
        f"SUMMARY:{esc(summary)}",
        f"DESCRIPTION:{esc(chr(10).join(p for p in description_parts if p))}",
        f"URL:{item.get('url', '')}",
        f"CATEGORIES:{esc(item.get('kind', 'hackathon').title())}",
        "TRANSP:TRANSPARENT",
    ]
    for days in (7, 2):
        lines += ["BEGIN:VALARM",
                  "ACTION:DISPLAY",
                  f"DESCRIPTION:{esc('Deadline in ' + str(days) + ' days: ' + item['title'])}",
                  f"TRIGGER:-P{days}D",
                  "END:VALARM"]
    lines.append("END:VEVENT")
    return lines


def calendar(items: list[dict], now: datetime | None = None, name: str = CALNAME,
             stamp: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    stamp = stamp or now
    lines = ["BEGIN:VCALENDAR",
             "VERSION:2.0",
             f"PRODID:{PRODID}",
             "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH",
             f"X-WR-CALNAME:{esc(name)}",
             "X-WR-TIMEZONE:UTC",
             "REFRESH-INTERVAL;VALUE=DURATION:PT12H"]
    for item in items:
        lines += vevent(item, now, stamp)
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


def write_feeds(items: list[dict], out_dir, now: datetime | None = None) -> dict:
    """Write the two feeds the page offers as a subscription."""
    from pathlib import Path
    now = now or datetime.now(timezone.utc)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    all_path = out / "deadlines.ics"
    soon = [i for i in items
            if (datetime.fromisoformat(i["deadline"]) - now).days <= 30]
    soon_path = out / "next-30-days.ics"
    all_path.write_text(calendar(items, now), encoding="utf-8")
    soon_path.write_text(calendar(soon, now, name="Deadline Radar — next 30 days"), encoding="utf-8")
    return {"all": str(all_path), "all_count": len(items),
            "soon": str(soon_path), "soon_count": len(soon)}
