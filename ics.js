/* Deadline Radar — iCalendar (RFC 5545) export, in the browser.
   Same rules as collectors/icsgen.py, so the file the page downloads and the
   feed the build writes agree down to the fold points:
     · an exact deadline becomes a UTC timestamp (no VTIMEZONE to trust),
     · a date-only deadline becomes an all-day event on the publisher's date,
     · lines fold at 75 octets, text escapes \ ; , and newlines,
     · two reminders, 7 and 2 days before. */
(function (root) {
  "use strict";

  var CRLF = "\r\n";

  function esc(text) {
    return String(text == null ? "" : text)
      .replace(/\\/g, "\\\\")
      .replace(/;/g, "\\;")
      .replace(/,/g, "\\,")
      .replace(/\r\n/g, "\\n")
      .replace(/\n/g, "\\n");
  }

  function utf8Length(str) {
    return new TextEncoder().encode(str).length;
  }

  function fold(line, limit) {
    limit = limit || 75;
    if (utf8Length(line) <= limit) return line;
    var out = [];
    var current = "";
    var size = 0;
    var budget = limit;
    for (var i = 0; i < line.length; i++) {
      var ch = line[i];
      var bytes = utf8Length(ch);
      if (size + bytes > budget) {
        out.push(current);
        current = "";
        size = 0;
        budget = limit - 1; /* continuation lines start with a space */
      }
      current += ch;
      size += bytes;
    }
    if (current) out.push(current);
    return out.join(CRLF + " ");
  }

  function pad(n) {
    return String(n).padStart(2, "0");
  }

  function utcStamp(date) {
    return (
      date.getUTCFullYear() +
      pad(date.getUTCMonth() + 1) +
      pad(date.getUTCDate()) +
      "T" +
      pad(date.getUTCHours()) +
      pad(date.getUTCMinutes()) +
      pad(date.getUTCSeconds()) +
      "Z"
    );
  }

  function dayStamp(date, isoString) {
    /* The date the publisher printed, not the date in the reader's zone. */
    var fromIso = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoString || "");
    if (fromIso) return fromIso[1] + fromIso[2] + fromIso[3];
    return date.getUTCFullYear() + pad(date.getUTCMonth() + 1) + pad(date.getUTCDate());
  }

  function plusOneDay(stamp) {
    var y = +stamp.slice(0, 4);
    var m = +stamp.slice(4, 6);
    var d = +stamp.slice(6, 8);
    var next = new Date(Date.UTC(y, m - 1, d + 1));
    return next.getUTCFullYear() + pad(next.getUTCMonth() + 1) + pad(next.getUTCDate());
  }

  function vevent(item, stamp) {
    var deadline = new Date(item.deadline);
    var kind = (item.kind || "hackathon");
    var summary = kind.charAt(0).toUpperCase() + kind.slice(1) + " deadline: " + item.title;
    var desc = [];
    if (item.label) desc.push(item.label);
    if (item.prize && item.prize.text) desc.push("Prize: " + item.prize.text);
    if (item.eligibility && item.eligibility.text && item.eligibility.text.length) {
      desc.push("Eligibility: " + item.eligibility.text.join(" / "));
    }
    if (item.note) desc.push("Note: " + item.note);
    if (item.url) desc.push("Source: " + item.url);
    desc.push("Added by Deadline Radar — confirm the deadline on the source page.");

    var lines = ["BEGIN:VEVENT", "UID:" + item.id + "@deadline-radar", "DTSTAMP:" + stamp];
    if (item.precision === "instant") {
      lines.push("DTSTART:" + utcStamp(deadline));
    } else {
      var day = dayStamp(deadline, item.deadline);
      lines.push("DTSTART;VALUE=DATE:" + day, "DTEND;VALUE=DATE:" + plusOneDay(day));
    }
    lines.push(
      "SUMMARY:" + esc(summary),
      "DESCRIPTION:" + esc(desc.join("\n")),
      "CATEGORIES:" + esc(kind.charAt(0).toUpperCase() + kind.slice(1)),
      "TRANSP:TRANSPARENT"
    );
    if (item.url) lines.push("URL:" + item.url);
    [7, 2].forEach(function (days) {
      lines.push(
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        "DESCRIPTION:" + esc("Deadline in " + days + " days: " + item.title),
        "TRIGGER:-P" + days + "D",
        "END:VALARM"
      );
    });
    lines.push("END:VEVENT");
    return lines;
  }

  function buildCalendar(items, opts) {
    opts = opts || {};
    var now = opts.now || new Date();
    var stamp = utcStamp(now);
    var lines = [
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//Deadline Radar//student deadline calendar//EN",
      "CALSCALE:GREGORIAN",
      "METHOD:PUBLISH",
      "X-WR-CALNAME:" + esc(opts.name || "Deadline Radar"),
      "X-WR-TIMEZONE:UTC"
    ];
    items.forEach(function (item) {
      lines = lines.concat(vevent(item, stamp));
    });
    lines.push("END:VCALENDAR");
    return lines.map(function (l) { return fold(l); }).join(CRLF) + CRLF;
  }

  function fileName(count) {
    var d = new Date();
    var stamp = d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate());
    return "deadline-radar-" + count + "-deadlines-" + stamp + ".ics";
  }

  function download(items, opts) {
    opts = opts || {};
    var text = buildCalendar(items, opts);
    var blob = new Blob([text], { type: "text/calendar;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = opts.filename || fileName(items.length);
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
    return { text: text, filename: a.download, count: items.length };
  }

  root.DeadlineICS = {
    buildCalendar: buildCalendar,
    download: download,
    fileName: fileName,
    escapeText: esc,
    fold: fold
  };
})(window);
