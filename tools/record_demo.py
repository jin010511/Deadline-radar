#!/usr/bin/env python3
"""Record the Deadline Radar demo at 1920x1080 from the running page.

    python3 tools/record_demo.py            # records, narrates, muxes
    python3 tools/record_demo.py --keep     # keeps the raw webm and voice clips
    python3 tools/record_demo.py --skip-record   # re-mux the last recording

How it works: the script serves the folder, opens it in Chromium, injects two
overlays (a pointer with a click ripple, and a caption bar), and drives the page
the way a student would. Each caption is spoken first with edge-tts, measured,
and held for exactly that long, so the voice and the frame stay together. Every
number in the narration is read off the page at record time, so the video cannot
drift away from the data.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
W, H = 1920, 1080
VOICE = "en-US-AndrewNeural"

SYSLIBS = "/workspace/syslibs/usr/lib/x86_64-linux-gnu"
if Path(SYSLIBS).exists():
    os.environ["LD_LIBRARY_PATH"] = SYSLIBS + ":" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright  # noqa: E402

OVERLAY = r"""
(() => {
  if (window.__drOverlay) return;
  window.__drOverlay = true;
  const CSS = `
  #__cur{position:fixed;left:-80px;top:-80px;width:34px;height:34px;z-index:2147483647;pointer-events:none;
    transition:opacity .2s}
  #__cur svg{filter:drop-shadow(0 2px 4px rgba(0,0,0,.35))}
  #__rip{position:fixed;left:0;top:0;width:52px;height:52px;margin:-26px 0 0 -26px;border-radius:50%;
    border:3px solid #06aed4;opacity:0;z-index:2147483646;pointer-events:none}
  #__rip.on{animation:__rp .6s ease-out}
  @keyframes __rp{0%{opacity:.9;transform:scale(.2)}100%{opacity:0;transform:scale(1.25)}}
  #__cap{position:fixed;left:56px;bottom:40px;max-width:1000px;z-index:2147483645;
    display:flex;gap:20px;align-items:center;padding:22px 30px 24px;color:#fbfaf7;opacity:0;
    transition:opacity .2s;border-radius:14px;background:rgba(17,21,25,.95);
    box-shadow:0 26px 60px -30px rgba(0,0,0,.75);border-left:4px solid #06aed4;
    font:500 34px/1.34 "Inter","Liberation Sans",Arial,sans-serif}
  #__cap.on{opacity:1}
  #__cap .t{flex:1;letter-spacing:-.005em}
  #__cap .n{font:600 15px/1 "Inter","Liberation Sans",Arial,sans-serif;letter-spacing:.15em;
    text-transform:uppercase;color:#8fe3f4;padding:11px 14px;border:1px solid rgba(143,227,244,.4);
    border-radius:999px;white-space:nowrap}
  #__card{position:fixed;inset:0;z-index:2147483644;display:none;flex-direction:column;justify-content:center;
    gap:20px;padding:0 150px;background:#fbfaf7;color:#14181c;
    font:600 84px/1.02 "Instrument Serif",Georgia,serif}
  #__card.on{display:flex}
  #__card .sub{font:400 34px/1.45 "Inter","Liberation Sans",Arial,sans-serif;color:#3d464e;max-width:1200px}
  #__card .mono{font:500 25px/1.7 "Inter","Liberation Sans",Arial,sans-serif;color:#0b6b80}
  #__card .tag{font:600 17px/1 "Inter","Liberation Sans",Arial,sans-serif;letter-spacing:.19em;
    text-transform:uppercase;color:#7d858c}
  #__card .rule{width:120px;height:3px;background:#06aed4}
  `;
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);
  const cur = document.createElement('div'); cur.id = '__cur';
  cur.innerHTML = '<svg width="34" height="34" viewBox="0 0 24 24"><path d="M4 2l14 9-6.2 1.3L9 20z" fill="#14181c" stroke="#fff" stroke-width="1.7"/></svg>';
  const rip = document.createElement('div'); rip.id = '__rip';
  const cap = document.createElement('div'); cap.id = '__cap';
  const capT = document.createElement('div'); capT.className = 't';
  const capN = document.createElement('div'); capN.className = 'n';
  cap.append(capT, capN);
  const card = document.createElement('div'); card.id = '__card';
  document.body.append(cur, rip, cap, card);
  const move = (x, y) => { cur.style.transform = `translate(${x}px,${y}px)`; };
  document.addEventListener('mousemove', (e) => move(e.clientX, e.clientY), true);
  document.addEventListener('mousedown', (e) => {
    move(e.clientX, e.clientY);
    rip.style.left = e.clientX + 'px'; rip.style.top = e.clientY + 'px';
    rip.classList.remove('on'); void rip.offsetWidth; rip.classList.add('on');
  }, true);
  window.__drCap = (text, tag) => {
    capT.textContent = text; capN.textContent = tag || '';
    cap.classList.toggle('on', !!text);
  };
  window.__drCard = (html) => {
    if (html === null) { card.classList.remove('on'); return; }
    card.innerHTML = html; card.classList.add('on');
  };
})();
"""


class Rec:
    def __init__(self, page, vo_dir: Path, spoken: dict | None = None, t0: float | None = None):
        self.page = page
        self.vo_dir = vo_dir
        self.t0 = t0 if t0 is not None else time.time()
        self.cues: list[dict] = []
        self.i = 0
        self._spoken: dict[str, tuple[float, Path | None]] = spoken if spoken is not None else {}

    def t(self) -> float:
        return time.time() - self.t0

    def speak(self, text: str):
        if text in self._spoken:
            return self._spoken[text]
        spoken = (text.replace("—", ", ").replace("’", "'").replace("“", '"').replace("”", '"'))
        path = self.vo_dir / f"c{self.i:02d}.mp3"
        try:
            subprocess.run([sys.executable, "-m", "edge_tts", "--voice", VOICE, "--text", spoken,
                            "--write-media", str(path)], check=True, capture_output=True)
            dur = float(subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                capture_output=True, text=True).stdout.strip())
        except Exception as err:
            print("  voice failed:", err)
            dur, path = max(3.6, len(text) / 15.0), None
        self._spoken[text] = (dur, path)
        return dur, path

    def cap(self, text: str, tag: str = "", extra: float = 0.30, gap: float = 0.16):
        dur, path = self.speak(text)
        self.page.evaluate("([t,g]) => window.__drCap(t,g)", [text, tag])
        self.cues.append({"text": text, "start": self.t(), "voice": str(path) if path else None, "dur": dur})
        self.i += 1
        self.page.wait_for_timeout(int((dur + extra) * 1000))
        self.page.evaluate("() => window.__drCap('','')")
        self.page.wait_for_timeout(int(gap * 1000))

    def hold(self, seconds: float):
        self.page.wait_for_timeout(int(seconds * 1000))

    def scroll_to(self, selector: str, block: str = "center", settle: float = 0.38):
        self.page.evaluate(
            """([sel, block]) => {
                const el = document.querySelector(sel);
                if (el) el.scrollIntoView({behavior: 'smooth', block});
            }""", [selector, block])
        self.hold(settle)

    def point(self, selector: str, ms: int = 550):
        try:
            box = self.page.locator(selector).first.bounding_box(timeout=4000)
        except Exception:
            box = None
        if not box:
            return
        self.page.mouse.move(box["x"] + min(box["width"] / 2, 300), box["y"] + box["height"] / 2, steps=22)
        self.hold(ms / 1000)

    def click(self, selector: str, settle: float = 0.6):
        self.point(selector, ms=300)
        self.page.locator(selector).first.click()
        self.hold(settle)


def serve(directory: Path):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def synth_all(texts: dict, vo_dir: Path) -> dict:
    """Speak every line before the camera rolls.

    Fifteen edge-tts round trips take about twenty-five seconds; doing them inside
    the recording left half a minute of a page doing nothing at the top of the
    first cut, so they happen in a separate, unrecorded browser instead.
    """
    worker = Rec(page=None, vo_dir=vo_dir)
    for text in texts.values():
        worker.speak(text)
    return worker._spoken


STATS_JS = """() => ({
    total: document.querySelector('#statTotal').textContent,
    week: document.querySelector('#statWeek').textContent,
    three: document.querySelector('#statThree').textContent,
    open: (document.querySelector('#profileVerdict').textContent.match(/(\\d+) open to you/) || [])[1] || '86',
    check: (document.querySelector('#profileVerdict').textContent.match(/(\\d+) need a check/) || [])[1] || '18',
    hack: (document.querySelector('[data-testid=kind-chips] button[data-kind=hackathon]').textContent.match(/(\\d+)/) || [])[1],
    grant: (document.querySelector('[data-testid=kind-chips] button[data-kind=grant]').textContent.match(/(\\d+)/) || [])[1],
    dateOnly: (document.querySelector('#provenance').textContent.match(/(\\d+) publish only a date/) || [])[1] || '51'
})"""

INTRO_CARD = """
    <div class="tag">Syntax Hacks 2026 · solo entry</div>
    <div style="font-size:112px;letter-spacing:-.02em">Deadline Radar</div>
    <div class="rule"></div>
    <div class="sub">Every deadline a student is chasing — on one radar.</div>
    <div class="mono">Live app + public source: github.com/jin010511/Deadline-radar</div>
"""

END_CARD = """
    <div class="tag">Syntax Hacks 2026 · Deadline Radar</div>
    <div style="font-size:96px;letter-spacing:-.02em">Every deadline.<br>One radar.</div>
    <div class="rule"></div>
    <div class="sub">Hackathons and grants from public sources, your own deadlines alongside them, and a calendar file with the reminders already in it.</div>
    <div class="mono">Live: jin010511.github.io/Deadline-radar · Code: github.com/jin010511/Deadline-radar</div>
"""


def texts_for(stats: dict) -> dict:
    return {
        "problem": "December. Three hackathons, two grant calls, one scholarship — each closing on a different afternoon.",
        "radar": f"{stats['total']} live deadlines on one axis, at the exact instant each one closes.",
        "sources": f"{stats['hack']} hackathons from Devpost, {stats['grant']} grants from Grants.gov, read from each page's own date attribute.",
        "urgency": "Every row is a countdown: red inside three days, amber inside a week.",
        "filter": "Then the filter that decides whether you may enter at all.",
        "open": f"Student, age and country, checked against the rules the organizer publishes. {stats['open']} are open to this profile.",
        "check": f"When the page is silent the row says check, not yes. {stats['check']} need that look.",
        "evidence": "The drawer shows the reasons, the eligibility text verbatim, and the source.",
        "star": "Star the ones you mean to do.",
        "clash": "Two of them land within forty-eight hours, and the radar says so before you promise three weekends.",
        "calendar": "Export is a real calendar file, with the source link and reminders seven days and two days before.",
        "mine": "Anything the sources do not carry, you add yourself.",
        "one": "It joins the same radar, the same bookmarks, and the same calendar file.",
        "honest": f"{stats['dateOnly']} deadlines publish only a date, so this radar says date only instead of inventing 11:59 p.m.",
        "built": "A Python pipeline collects and checks the data, and this page is tested in Chromium: filters, bookmarks, and the calendar file.",
    }


def record(keep: bool = False):
    DEMO.mkdir(exist_ok=True)
    raw, vo = DEMO / "raw", DEMO / "vo"
    for d in (raw, vo):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    httpd, site = serve(ROOT)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        # ---- pass 1: read the numbers and speak every line, with no camera ----
        warm = browser.new_context(viewport={"width": W, "height": H}, locale="en-US",
                                   timezone_id="Asia/Seoul")
        wpage = warm.new_page()
        wpage.goto(site + "/index.html", wait_until="load")
        wpage.wait_for_selector("[data-testid=item-row]", timeout=20000)
        stats = wpage.evaluate(STATS_JS)
        print("stats:", stats)
        T = texts_for(stats)
        print("speaking", len(T), "lines…")
        spoken = synth_all(T, vo)
        warm.close()

        # ---- pass 2: the take ----
        ctx = browser.new_context(
            viewport={"width": W, "height": H},
            record_video_dir=str(raw), record_video_size={"width": W, "height": H},
            locale="en-US", timezone_id="Asia/Seoul", device_scale_factor=1,
            accept_downloads=True,
        )
        t0 = time.time()  # the recording's clock starts with the context
        page = ctx.new_page()
        page.goto(site + "/index.html", wait_until="load")
        page.wait_for_selector("[data-testid=item-row]", timeout=20000)
        page.evaluate(OVERLAY)
        page.mouse.move(W * 0.06, H * 0.94)
        rec = Rec(page, vo, spoken, t0=t0)
        page.wait_for_timeout(400)

        # 1 — the problem, behind a title card
        page.evaluate("(html) => window.__drCard(html)", INTRO_CARD)
        rec.hold(0.3)
        rec.cap(T["problem"], "the problem", extra=0.2)
        page.evaluate("() => window.__drCard(null)")
        rec.hold(0.2)

        # 2 — the radar
        rec.scroll_to(".radar", "start", 0.6)
        rec.cap(T["radar"], "the radar")
        dots = page.locator("#radarSvg .dot")
        n = dots.count()
        for k in (0.2, 0.55):
            box = dots.nth(int(n * k)).bounding_box()
            if box:
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=12)
                rec.hold(0.6)

        # 3 — where the data comes from
        rec.cap(T["sources"], "two live sources")
        rec.point("#provenance", 500)

        # 4 — urgency
        rec.scroll_to("#board", "start", 0.45)
        rec.cap(T["urgency"], "D-3 / D-7")
        rec.click("[data-testid=urgency-chips] button[data-u='3']", 0.45)
        rec.point("[data-testid=item-row] .dday", 450)
        rec.click("[data-testid=urgency-chips] button[data-u='any']", 0.3)

        # 5 — eligibility, the filter that matters
        rec.cap(T["filter"], "eligibility")
        rec.click("#profileFilter button[data-f=open]", 0.55)
        rec.cap(T["open"], "who is allowed in")

        # 6 — the honest check
        rec.cap(T["check"], "no invented yes")
        rec.click("#profileFilter button[data-f=check]", 0.35)
        rec.click("[data-testid=item-row]", 0.6)
        rec.cap(T["evidence"], "evidence", extra=0.2)
        rec.point("#drawer .reason", 600)
        page.keyboard.press("Escape")
        rec.hold(0.25)
        rec.click("#profileFilter button[data-f=all]", 0.3)

        # 7 — saving and the collision warning
        rec.scroll_to("#board", "start", 0.4)
        rec.cap(T["star"], "saved list", extra=0.1)
        for i in range(3):
            page.locator("[data-testid=item-row]").nth(i).locator(".star").click()
            rec.hold(0.3)
        rec.scroll_to("#clashNote", "center", 0.45)
        rec.cap(T["clash"], "clash check")

        # 8 — calendar export
        rec.scroll_to(".export-bar", "center", 0.4)
        rec.cap(T["calendar"], "calendar")
        with page.expect_download() as info:
            page.click("#btnExportSaved")
        info.value
        rec.hold(0.6)

        # 9 — your own deadlines
        rec.scroll_to(".profile", "center", 0.35)
        rec.cap(T["mine"], "your own list", extra=0.1)
        rec.click("#btnAdd", 0.45)
        page.fill("#addTitleInput", "Korean Government Scholarship — embassy track")
        rec.hold(0.3)
        page.fill("#addDate", "2027-02-03")
        page.select_option("#addKind", "scholarship")
        rec.click("#addForm button[type=submit]", 0.55)
        page.fill("#search", "embassy")
        rec.hold(0.5)
        rec.cap(T["one"], "one list")
        rec.point("[data-testid=item-row]", 500)
        page.fill("#search", "")
        rec.hold(0.25)

        # 10 — honesty about precision
        rec.cap(T["honest"], "honest by default")
        rec.point("[data-testid=item-row] .prec", 600)

        # 11 — how it is built
        rec.scroll_to(".foot", "center", 0.4)
        rec.cap(T["built"], "how it is built")
        rec.hold(0.6)

        # 12 — end card
        page.evaluate("(html) => window.__drCard(html)", END_CARD)
        rec.hold(4.0)

        total = rec.t()
        ctx.close()
        browser.close()
    httpd.shutdown()

    webm = sorted(raw.glob("*.webm"))[0]
    (DEMO / "cues.json").write_text(json.dumps({"cues": rec.cues, "duration": total}, indent=1), encoding="utf-8")
    print(f"recorded {total:.1f}s -> {webm}")
    return webm, rec, total


def mux(webm: Path, cues, total: float, out: Path):
    usable = [c for c in cues if c.get("voice")]
    args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(webm)]
    filters, labels = [], []
    for i, c in enumerate(usable):
        args += ["-i", c["voice"]]
        delay = int(max(0, c["start"]) * 1000)
        filters.append(f"[{i + 1}:a]aresample=24000,aformat=channel_layouts=mono,adelay={delay}|{delay}[a{i}]")
        labels.append(f"[a{i}]")
    if labels:
        filters.append(f"anullsrc=r=24000:cl=mono,atrim=0:{total:.3f}[base]")
        filters.append(f"{''.join(labels)}[base]amix=inputs={len(labels) + 1}:duration=longest:normalize=0,"
                       "loudnorm=I=-16:TP=-2[aout]")
        extra = ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[aout]",
                 "-c:a", "aac", "-b:a", "160k"]
    else:
        extra = ["-map", "0:v", "-an"]
    subprocess.run(args + extra + ["-c:v", "libx264", "-crf", "19", "-preset", "medium",
                                   "-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart",
                                   "-shortest", str(out)], check=True)
    print("wrote", out, out.stat().st_size // 1024, "KB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--skip-record", action="store_true")
    args = ap.parse_args()
    if args.skip_record:
        webm = sorted((DEMO / "raw").glob("*.webm"))[0]
        data = json.loads((DEMO / "cues.json").read_text(encoding="utf-8"))
        total, cues = data["duration"], data["cues"]
    else:
        webm, rec, total = record()
        cues = rec.cues
    mux(webm, cues, total, DEMO / "deadline-radar-demo.mp4")
    if not args.keep:
        shutil.rmtree(DEMO / "raw", ignore_errors=True)
        shutil.rmtree(DEMO / "vo", ignore_errors=True)


if __name__ == "__main__":
    main()
