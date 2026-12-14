"""Grants.gov collector.

The public Grants.gov search API (``search2``) lists every open federal
opportunity that a person, rather than only an institution, may apply to:
eligibility codes 07/21 (individuals), 05/06/99 (unrestricted) and 25 (other,
described in the text). ``fetchOpportunity`` then supplies the facts the search
row omits — the response date with its zone, the award ceiling, and the applicant
types the agency actually accepts.

Grants.gov is a U.S. federal service, so every item this collector produces is
tagged ``region: us`` and the app says so out loud instead of letting a student
in another country find out at the application form.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import normalize as nz
from .httpcache import fetch_json

SEARCH = "https://api.grants.gov/v1/api/search2"
DETAIL = "https://api.grants.gov/v1/api/fetchOpportunity"
OPP_URL = "https://www.grants.gov/search-results-detail/{id}"
ET = ZoneInfo("America/New_York")

# Eligibility codes a private individual could plausibly use.
ELIGIBILITY_CODES = "07|21|99|06|05|25|20"
SCHOLARSHIP = re.compile(r"scholarship|fellowship|traineeship|studentship", re.I)

APPLICANT_LABELS = {
    "07": "Individuals",
    "21": "Individuals",
    "05": "Unrestricted",
    "06": "Unrestricted",
    "99": "Unrestricted",
    "25": "Other (see eligibility text)",
    "20": "Private institutions of higher education",
}


def classify(title: str) -> str:
    """A scholarship is a grant a student applies for in their own name."""
    return "scholarship" if SCHOLARSHIP.search(title or "") else "grant"


def applicant_tags(types: list[dict]) -> dict:
    ids = {str(t.get("id", "")).strip() for t in (types or [])}
    labels = [APPLICANT_LABELS.get(i, nz.clean_text((t or {}).get("description", "")))
              for i, t in zip(ids, (types or []))]
    tags: list[str] = []
    if ids & {"07", "21"}:
        tags.append("individuals")
    if ids & {"05", "06", "99"}:
        tags.append("unrestricted")
    if ids & {"20"}:
        tags.append("higher_ed")
    if not tags:
        tags.append("check_text")
    return {"tags": tags, "age_min": None, "text": [l for l in labels if l]}


def item_from(hit: dict, detail: dict, now: datetime) -> dict | None:
    syn = (detail.get("data") or {}).get("synopsis") or {}
    title = nz.clean_text(hit.get("title") or syn.get("opportunityTitle"))
    if not title:
        return None

    exact = nz.parse_response_date(syn.get("responseDate") or "")
    if exact is not None:
        exact = exact.astimezone(ET)
    day = nz.parse_us_date(hit.get("closeDate") or "") or (exact.date() if exact else None)
    if exact and (exact.hour or exact.minute):
        deadline = exact
        precision = "instant"
    elif day:
        deadline = datetime(day.year, day.month, day.day, tzinfo=ET)
        precision = "day"
    else:
        return None
    if deadline <= now:
        return None

    opens = nz.parse_us_date(hit.get("openDate") or "")
    ceiling = syn.get("awardCeiling")
    try:
        amount = float(str(ceiling).replace(",", "")) if ceiling and str(ceiling).lower() != "none" else None
    except ValueError:
        amount = None

    kind = classify(title)
    desc = nz.clean_text(syn.get("synopsisDesc") or "")
    summary = desc[:260].rsplit(" ", 1)[0] + "…" if len(desc) > 260 else desc

    return {
        "id": f"grantsgov:{hit.get('id')}",
        "source": "grantsgov",
        "kind": kind,
        "title": title,
        "organizer": nz.clean_text(hit.get("agency") or syn.get("agencyName")),
        "url": OPP_URL.format(id=hit.get("id")),
        "opens": nz.iso(datetime(opens.year, opens.month, opens.day, tzinfo=ET)) if opens else None,
        "deadline": deadline.isoformat(),
        "precision": precision,
        "zone": str(deadline.tzinfo),
        "label": nz.deadline_label(deadline, precision),
        "prize": {
            "amount_usd": int(amount) if amount else None,
            "text": f"up to ${int(amount):,}" if amount else "",
            "cash_prizes": 1 if amount else 0,
            "other_prizes": 0,
            "type": "cash" if amount else "none",
        },
        "themes": [nz.clean_text(x.get("description")) for x in (syn.get("fundingActivityCategories") or [])
                   if x.get("description")][:3],
        "eligibility": applicant_tags(syn.get("applicantTypes") or []),
        "region": "us",
        "region_note": "U.S. federal program: applicants usually need a U.S. entity or residency. Read the eligibility section before starting.",
        "participants": None,
        "location": "United States",
        "invite_only": False,
        "summary": summary,
    }


def collect_scholarships(limit: int = 8, scan: int = 20, offline: bool = False) -> tuple[list[dict], dict]:
    """Harvest the programs that are scholarships or fellowships by name.

    Grants.gov has no scholarship category, so this asks its full-text search for
    the words students use and then keeps only the rows whose *title* names a
    scholarship or fellowship and whose applicant types include individuals.
    Anything else is someone's research grant wearing the word "student".
    """
    now = datetime.now(timezone.utc)
    items: list[dict] = []
    seen: set[str] = set()
    scanned = 0
    dropped = 0
    for keyword in ("scholarship", "fellowship", "studentship"):
        payload = fetch_json(SEARCH, json_body={
            "keyword": keyword,
            "oppStatuses": "posted|forecasted",
            "eligibilities": ELIGIBILITY_CODES,
            "rows": scan,
            "sortBy": "closeDate|asc",
        }, max_age=3600, offline=offline)
        for hit in (payload.get("data") or {}).get("oppHits") or []:
            if len(items) >= limit:
                break
            if hit["id"] in seen or not SCHOLARSHIP.search(hit.get("title") or ""):
                continue
            seen.add(hit["id"])
            scanned += 1
            try:
                detail = fetch_json(DETAIL, json_body={"opportunityId": int(hit["id"])},
                                    max_age=6 * 3600, offline=offline)
            except Exception:
                continue
            item = item_from(hit, detail, now)
            if not item:
                continue
            if "individuals" not in item["eligibility"]["tags"]:
                dropped += 1
                continue
            item["kind"] = "scholarship"
            items.append(item)
    return items, {"scanned": scanned, "items": len(items), "not_open_to_individuals": dropped}


def collect(limit: int = 16, scan: int = 160, per_agency: int = 3, offline: bool = False) -> tuple[list[dict], dict]:
    """Scan the soonest-closing individual-eligible opportunities and keep a bounded set.

    The cap matters: Grants.gov sends dozens of NIH research announcements with
    almost the same close date, and a radar that shows eleven of them teaches a
    student nothing. Three per agency keeps the list varied.
    """
    now = datetime.now(timezone.utc)
    hits: list[dict] = []
    start = 0
    while len(hits) < scan:
        payload = fetch_json(SEARCH, json_body={
            "keyword": "",
            "oppStatuses": "posted|forecasted",
            "eligibilities": ELIGIBILITY_CODES,
            "rows": min(50, scan - len(hits)),
            "startRecordNum": start,
            "sortBy": "closeDate|asc",
        }, max_age=3600, offline=offline)
        rows = (payload.get("data") or {}).get("oppHits") or []
        if not rows:
            break
        hits.extend(rows)
        start += len(rows)
        if start >= int((payload.get("data") or {}).get("hitCount") or 0):
            break

    items: list[dict] = []
    filtered = 0
    failed = 0
    per: dict[str, int] = {}
    for hit in hits:
        if len(items) >= limit:
            break
        day = nz.parse_us_date(hit.get("closeDate") or "")
        if day and day < now.astimezone(ET).date():
            continue
        try:
            detail = fetch_json(DETAIL, json_body={"opportunityId": int(hit["id"])},
                                max_age=6 * 3600, offline=offline)
        except Exception:
            failed += 1
            continue
        item = item_from(hit, detail, now)
        if not item:
            continue
        if "individuals" not in item["eligibility"]["tags"] and "unrestricted" not in item["eligibility"]["tags"]:
            filtered += 1
            continue
        agency = item["organizer"] or "unknown"
        if per.get(agency, 0) >= per_agency:
            continue
        per[agency] = per.get(agency, 0) + 1
        items.append(item)

    items, dropped = nz.dedupe(items)
    meta = {"hits": len(hits), "items": len(items), "filtered_not_individual": filtered,
            "duplicates": dropped, "detail_failures": failed}
    return items, meta


if __name__ == "__main__":
    got, stats = collect(limit=8, scan=12)
    print(stats)
    for it in got:
        print(it["deadline"], it["precision"], it["kind"], "|", it["organizer"][:26], "|",
              it["title"][:56], "|", it["eligibility"]["tags"])
