# Devpost submission — copy to paste

**Submitted:** 2026-12-14 — https://devpost.com/software/deadline-radar-ojki3z (status: Submitted, editable until 2027-01-17 17:00 EST)

**Project name:** Deadline Radar

**Tagline (≤ 60 chars):** Every student deadline on one radar, to the exact minute.

**Links**

- Live app: https://jin010511.github.io/Deadline-radar/
- Code: https://github.com/jin010511/Deadline-radar
- Video (public, 1:53): https://youtu.be/3kuPV7P9JxU

---

## Inspiration

I am a university student in Korea, on a leave of absence, and the way I find work is hackathons and grant calls. Last month I lost a weekend because I read a deadline as "Sunday" when the organiser meant 5 p.m. Eastern on Sunday, which is Monday morning where I live. Nothing about that mistake was careless. The information was spread across four kinds of page: a hackathon feed with a countdown, a federal grant with no time at all, a scholarship with a PDF, and a note to myself in my phone.

Every deadline app I tried lists dates. None of them told me the two things I actually needed: the exact moment it closes in my own timezone, and whether I was even allowed to enter.

## What it does

Deadline Radar puts live opportunities on one axis and answers three questions per row.

**What closes when.** It collects hackathons from Devpost and student-eligible opportunities from Grants.gov, then normalises each deadline to a single instant with its UTC offset. The offset comes from the organiser's own page (Devpost marks it in `data-iso-date`), not from a guess. When a source publishes only a date, the row says **date only** and the calendar export writes an all-day event, because inventing 11:59 p.m. is how people miss deadlines.

**Whether you can enter.** A profile of student status, age and country is matched against the rules the organiser publishes, including the excluded-country list that Devpost hides behind its "standard exceptions" tooltip. The verdict is three-way: *open to you*, *needs a check*, *out of reach*. A U.S. federal grant stays a check for an applicant outside the U.S. and shows the applicant types verbatim. The rule that makes it trustworthy: anything the page does not state is a check, never a yes.

**What to do about it.** An eight-week radar strip where each dot is a deadline, positioned by day, sized by prize money, coloured by source, hollow when you cannot enter. D-day badges use red / amber / green. Save the ones you intend to do and the board warns when two land within 48 hours, so you plan the week instead of three separate weekends. Then export: a real `.ics` with the source link and two reminders (7 days and 2 days before), for the filtered view or just the saved list. Anything no public source carries, such as a scholarship, you add in the page, and it joins the same radar, the same bookmarks and the same calendar file.

## How we built it

A Python pipeline, a static page, and no framework.

- **Collection.** Devpost's public hackathon feed gives title, organiser, themes, prize counts and participant numbers; each hackathon's own page gives the deadline instant and the eligibility bullets. Grants.gov's search API lists opportunities open to individuals; the per-opportunity endpoint supplies the response date with its zone, the award ceiling and the applicant types. Every response is cached to disk, so a rebuild works offline and the tests run against the same bytes the site was built from.
- **Normalisation.** One module turns the shapes the sources actually print (`Oct 27 - Dec 22, 2026`, `Nov 11, 2026 - Jan 11, 2027`, `Dec 18 – 20, 2026`, `Dec 14, 2026 5:00:00 PM EST`) into instants or dates with explicit precision, then dedupes by canonical URL and by title plus organiser.
- **Publishing.** One JSON file plus two `.ics` feeds written by a small RFC 5545 writer with 75-octet folding, escaping and stable UIDs.
- **The page.** Plain HTML, CSS and JavaScript. D-days are computed in each publisher's zone, not the reader's. The radar is an SVG built from the data. The export uses a second copy of the same RFC 5545 rules so the browser and the build produce the same file.
- **Verification.** 74 automated checks: collector rules against saved fixtures, dataset invariants (including "no Hangul anywhere", because the product is English-only), RFC 5545 conformance, and a Chromium suite that loads the real page and clicks through filters, bookmarks, the collision warning and an actual `.ics` download.

## Challenges

**Sources fight back politely.** Devpost's CDN answers a 403 to one HTTP client and a 200 to another with the same user agent. The first version of the collector therefore fell back to "date only" for every hackathon, silently. Finding that took diffing two clients against one URL; the fix was to use the client the CDN accepts and to treat a failed page fetch as a recorded failure rather than a quieter product.

**Timezones are the product, not a detail.** Deadlines arrive as dates, as date ranges, as "5:00pm EST", and once as a range whose closing day repeats only the day number (`Dec 18 – 20, 2026`). Each shape needed its own parsing rule and its own test, and the countdown has to be counted in the publisher's zone or a Korean student sees the wrong D-day for a California hackathon.

**Honesty is a design constraint.** It would have been easy to fill the scholarships category with scraped aggregator rows. Those sites have no API and their dates are often stale, so instead the app ships two live sources and lets you add the rest yourself, and the footer says exactly that. The eligibility engine follows the same rule: no source statement, no yes.

## Accomplishments

- 104 live deadlines normalised from two public APIs, 53 of them carrying an exact time with its offset.
- An eligibility engine that produces reasons, not just a badge, and that can say *out of reach*.
- A calendar export that survives a real calendar: two reminders, source link, all-day handling for date-only deadlines, and one file per intent (filtered view or saved list).
- 74 automated checks that run in about twelve seconds, including a browser suite that downloads the `.ics` and parses it.
- A page that works with no build step, no login, no key, and no server, on a phone.

## What we learned

That the hard part of a deadline tool is not the list. It is the trust: showing the reason for every verdict, keeping the difference between "exact" and "date only" visible, and writing down what the product does not know.

## What's next

- A GitHub Action that re-runs the collector daily and commits the JSON, so the page refreshes itself.
- More sources with real structured dates, in the same normaliser: student competitions and open calls, not scraped aggregators.
- A weekly digest export (one `.ics` per week of work), and a two-way "did I actually submit this" state.

## Built with

`python` · `requests` · `pytest` · `playwright` · `html` · `css` · `javascript` · `svg` · `icalendar (rfc 5545)` · `ffmpeg` · `edge-tts` · `github-pages` · `devpost-api` · `grantsgov-api`

## AI and third-party disclosure

- Parts of the code and copy were written with an AI coding assistant. The architecture, the source selection and the verification suite are ours, and every check runs in the repository.
- The demo video's narration is synthetic (Microsoft Edge's `edge-tts`), generated from a script in `tools/record_demo.py`. No human voice recording.
- Fonts: Inter and Instrument Serif, SIL Open Font License, self-hosted.
- No runtime libraries. The page is plain HTML, CSS and JavaScript; the build uses `requests`, `pytest`, Playwright and `ffmpeg`.
- Data: Devpost's public hackathon feed and pages; the Grants.gov public search API. Deadlines are always attributed with a link to their source page.

## Try it in thirty seconds

1. Open https://jin010511.github.io/Deadline-radar/ — 104 deadlines are already there.
2. Press **Within 3 days** to see what is actually on fire.
3. Press **Open to me** and watch the U.S. federal grants drop to *needs a check*.
4. Star two rows at the top: the collision warning appears.
5. Press **Export my saved list** and open the file in Google Calendar or Apple Calendar.
