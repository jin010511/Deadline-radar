# Deadline Radar

**Every deadline a student is chasing, on one axis — at the exact instant it closes, checked against who you actually are.**

> **Live:** <https://jin010511.github.io/Deadline-radar/> — static page, no build step, no account, no key.
> **Demo video:** <https://youtu.be/3kuPV7P9JxU> — 1 min 53 s, English narration.
> **Code:** this repository. `python3 -m http.server` in the folder is the whole install.

---

## Why it exists

A student in December is not short of opportunities. They are short of a single place that says *what closes when*. A hackathon ends at 5 p.m. Eastern on a Sunday, a federal grant closes "12/31/2026" with no time at all, and a scholarship form lives in a tab that has been open for three weeks. Miss one and the work you did in November is worth nothing.

Deadline Radar collects dated opportunities from public sources, normalises each deadline to one comparable instant, and answers the only question that matters at 11 p.m. on a Tuesday: *is this worth my weekend, and by when?*

Two rules run through the whole product:

1. **Never invent precision.** If the organiser published a time and a timezone, the row shows it to the minute. If they published only a date, the row says **date only** and the calendar file writes an all-day event. It never quietly assumes 11:59 p.m.
2. **Never turn "unknown" into "yes".** The eligibility check is a three-way verdict — *open to you*, *needs a check*, *out of reach* — and anything the source does not state stays a check, with the reason printed.

## What it does

| | |
| --- | --- |
| **Live deadlines from public sources** | Devpost's hackathon feed (title, organiser, themes, prize counts, participants) and Grants.gov's public search API, filtered to opportunities a person rather than only an institution can apply for. |
| **Exact instants, honestly labelled** | The deadline is read from the hackathon page's own `data-iso-date` attribute, with its UTC offset, then shown in the publisher's zone and counted down in that zone. Date-only deadlines are marked as such. |
| **A radar, not a list** | Eight weeks of deadlines as a dot-density strip: x is the day it closes, dot size is the money, colour is the source, a hollow dot is one you cannot enter. Click a dot to open the row. |
| **Urgency you can act on** | D-day badges with the three-colour system: red inside three days, amber inside a week, green beyond. One click filters to *within 3 days*. |
| **An eligibility check that can say no** | Student status, age and country are matched against the rules the organiser publishes — including the excluded-country list behind Devpost's "standard exceptions" tooltip. A U.S. federal grant read from outside the U.S. is a *check*, not a *yes*. |
| **Bookmarks that survive a reload** | Saved in `localStorage`. The saved list is what the collision check runs on. |
| **A collision check** | Two saved deadlines inside 48 hours and the board says so: plan the week, not the deadline. |
| **Real `.ics` export** | Export everything you filtered, or just what you saved. Each event carries the source link, the eligibility text, and two reminders — 7 days and 2 days before. Exact deadlines become UTC timestamps; date-only ones become all-day events. There is also a prebuilt feed URL to subscribe to. |
| **Your own deadlines** | The scholarship no API carries can be added in the page. It lands in the same radar, the same bookmarks, the same collision check and the same calendar file, stored only in your browser. |
| **A drawer with the evidence** | Every row opens into its reasons, the eligibility bullets verbatim, a summary from the source, and the link. |

## Screens

| The board | The radar |
| --- | --- |
| ![hero](screens/01-hero.png) | ![radar](screens/02-radar.png) |

| Every deadline, sorted by what closes next | The eligibility filter |
| --- | --- |
| ![board](screens/03-board.png) | ![open to me](screens/04-open-to-me.png) |

| Why this verdict | Saved, colliding, and ready to export |
| --- | --- |
| ![drawer](screens/05-drawer.png) | ![export](screens/06-saved-and-export.png) |

On a phone the deadline and the verdict come first (`screens/07-phone.png`): judges and students open these on whatever they are holding.

![phone](screens/07-phone.png)

## How it decides

```
Devpost feed ─┐                            ┌─ data/deadlines.json ─→ index.html
              ├─ normalize → dedupe → sort ┤
Grants.gov ───┘                            └─ data/feeds/*.ics
```

1. **Collect.** `collectors/devpost.py` reads the public listing feed, then each hackathon's own page. `collectors/grants.py` reads the Grants.gov search API and then each opportunity, keeping only rows whose applicant types include individuals or unrestricted.
2. **Normalise.** `collectors/normalize.py` parses the shapes the sources actually print — `Oct 27 - Dec 22, 2026`, `Nov 11, 2026 - Jan 11, 2027`, `Dec 18 – 20, 2026`, `Dec 14, 2026 5:00:00 PM EST` — into one instant with its offset, or a date with precision `day`.
3. **Dedupe.** Canonical URL first, then title + organiser. Devpost lists the same hackathon on several theme pages.
4. **Publish.** One JSON file, plus two `.ics` feeds written by `collectors/icsgen.py`.
5. **Decide in the browser.** `app.js` merges the JSON with the deadlines you added, computes D-days in each publisher's zone, and runs the eligibility check against your profile.

## Run it

Static files. Serve the folder and open it:

```bash
python3 -m http.server 8080
# http://127.0.0.1:8080/index.html
```

Rebuild the dataset (needs `requests`):

```bash
pip install requests
python3 -m collectors.build                 # fetch, normalise, write data/ + feeds
python3 -m collectors.build --offline       # rebuild from data/cache only, no network
python3 -m collectors.build --pages 4 --grants 8   # a smaller slice
```

A source that fails is recorded as `failed` in the JSON next to the sources that answered, and the page prints which ones are missing, rather than silently showing less.

## Checks

```bash
python3 -m pytest -q          # 74 checks
python3 tools/shots.py        # regenerate the screenshots
python3 tools/record_demo.py  # re-record the demo video (Playwright + edge-tts + ffmpeg)
```

- **`tests/test_collectors.py`** — every date shape the sources print, offsets, D-day boundaries, prize parsing, eligibility bullets, dedupe, and both collectors' merge logic against saved fixtures.
- **`tests/test_dataset.py`** — the shipped JSON: required fields, unique ids, deadlines with a zone in the future, sort order, counts that add up, no HTML leaking into text, and **no Hangul or CJK anywhere** (this is an English-only product, and the data is part of the product).
- **`tests/test_ics.py`** — RFC 5545 shape: CRLF, 75-octet folding without splitting UTF-8, escaping `\ ; ,`, UTC timestamps for exact deadlines, all-day events for date-only ones, two reminders per event, stable UIDs across rebuilds.
- **`tests/test_ui.py`** — the real page in Chromium: every row renders, search and each filter narrow correctly, the eligibility verdict changes with the profile, a bookmark survives a reload, saving two neighbours raises the collision warning, the downloaded `.ics` parses with the right number of events, the drawer shows reasons and a source link, a deadline you add survives a reload, the empty state offers a way back, no console errors, no horizontal overflow at 390 px, and the feed URL responds.

## What it does not do

- **It is not an authority.** Rules change and pages get edited. The source link sits on every row for that reason.
- **It does not cover scholarships from a live source.** There is no public, machine-readable scholarship API; the sites that hold them block automated reading or render client-side. The app says so by letting you add those deadlines yourself instead of half-filling the category with noise.
- **It does not judge a grant's fit for you.** Grants.gov is a U.S. federal service, so every grant row is tagged as such and stays a *check* for applicants outside the U.S. — the eligibility text is shown verbatim.
- **It does not guess an event's internal schedule.** A hackathon whose page publishes `Dec 18 – 20` is treated as closing on the 20th, at day precision.
- **It stores nothing about you on a server.** Profile and bookmarks live in `localStorage`; there is no backend and no analytics.

## Sources, licences, and AI disclosure

- **Data:** Devpost's public hackathon feed and hackathon pages; the Grants.gov public search and opportunity APIs. Both are used as published, at a polite request rate; the cache under `data/cache/` is a build artefact and is not committed.
- **Fonts:** Inter and Instrument Serif, SIL Open Font License, self-hosted in `fonts/`.
- **Narration in the demo video:** generated with `edge-tts` (Microsoft Edge's speech synthesis) from the script in `tools/record_demo.py`. No human voice recording.
- **AI assistance:** parts of this project were written with an AI coding assistant, and the demo voice is synthetic. The disclosure is also stated on the Devpost submission page, as the rules require. Every number in the video is read off the running page at record time.
- **Libraries:** none at runtime — the page is plain HTML, CSS and JavaScript. Python side: `requests` for fetching, `pytest` for the suite, Playwright for the browser tests, `ffmpeg`/`edge-tts` for the video.
- **Licence:** MIT (`LICENSE`).

## Files

```
index.html · styles.css · app.js      the page
ics.js                                 .ics writer used by the export buttons
data/deadlines.json                    the collected dataset
data/feeds/deadlines.ics               prebuilt subscription feed
data/feeds/next-30-days.ics            the next 30 days only
collectors/devpost.py                  listing feed + page parsing
collectors/grants.py                   Grants.gov search + opportunity detail
collectors/normalize.py                dates, eligibility, prizes, dedupe
collectors/icsgen.py                   RFC 5545 writer for the feeds
collectors/httpcache.py                polite, cached HTTP
collectors/build.py                    the pipeline: fetch → normalise → write
tests/                                 74 automated checks
tools/record_demo.py                   the demo video
tools/shots.py                         the screenshots above
tools/look.py                          quick load-and-screenshot while building
demo/youtube-upload.md                 the title and description for the upload
demo/deadline-radar-demo.mp4           the 1 min 53 s demo
fonts/                                 Inter, Instrument Serif (OFL)
```
