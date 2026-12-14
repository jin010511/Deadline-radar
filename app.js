/* Deadline Radar — the whole client, no framework and no build step.
   Read data/deadlines.json, merge the deadlines the user added in this browser,
   then answer one question per row: is this worth your weekend, and by when? */
(function () {
  "use strict";

  var KEYS = { saved: "deadlineRadar.saved.v1", custom: "deadlineRadar.custom.v1", profile: "deadlineRadar.profile.v1" };
  var WEEKS = 8;
  var DAY = 86400000;

  var state = {
    items: [],
    data: null,
    now: new Date(),
    q: "",
    kinds: new Set(),
    match: "all",
    prize: "any",
    urgency: "any",
    sort: "soonest",
    savedOnly: false,
    saved: new Set(),
    custom: [],
    profile: { student: true, age: 20, country: "KR" },
    active: null
  };

  /* ---------- storage ---------- */
  function readJSON(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) { return fallback; }
  }
  function writeJSON(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private mode */ }
  }
  function loadLocal() {
    state.saved = new Set(readJSON(KEYS.saved, []));
    state.custom = readJSON(KEYS.custom, []);
    var profile = readJSON(KEYS.profile, null);
    if (profile && typeof profile === "object") {
      state.profile = {
        student: profile.student !== false,
        age: Number(profile.age) || 20,
        country: profile.country || "KR"
      };
    }
  }
  function saveProfile() { writeJSON(KEYS.profile, state.profile); }

  /* ---------- dates ---------- */
  function pad(n) { return String(n).padStart(2, "0"); }

  function zoneOffsetMinutes(iso) {
    var m = /([+-])(\d{2}):(\d{2})$/.exec(iso || "");
    if (!m) return 0;
    return (m[1] === "-" ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3]));
  }
  function itemDateParts(item) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(item.deadline || "");
    if (!m) {
      var d = new Date(item.deadline);
      return [d.getFullYear(), d.getMonth() + 1, d.getDate()];
    }
    return [Number(m[1]), Number(m[2]), Number(m[3])];
  }
  function nowPartsInZone(iso, now) {
    var shifted = new Date(now.getTime() + zoneOffsetMinutes(iso) * 60000);
    return [shifted.getUTCFullYear(), shifted.getUTCMonth() + 1, shifted.getUTCDate()];
  }
  function daysLeft(item, now) {
    var a = itemDateParts(item);
    var b = nowPartsInZone(item.deadline, now);
    return Math.round((Date.UTC(a[0], a[1] - 1, a[2]) - Date.UTC(b[0], b[1] - 1, b[2])) / DAY);
  }
  function hoursLeft(item, now) { return (new Date(item.deadline).getTime() - now.getTime()) / 3600000; }
  function urgencyState(item, now) {
    var days = daysLeft(item, now);
    var hours = hoursLeft(item, now);
    if (hours < 0) return "closed";
    if (days <= 0) return "today";
    if (days <= 3) return "critical";
    if (days <= 7) return "warn";
    return "ok";
  }
  function ddayLabel(item, now) {
    var days = daysLeft(item, now);
    if (hoursLeft(item, now) < 0) return "CLOSED";
    if (days <= 0) return "TODAY";
    return "D-" + days;
  }
  function isoWithOffset(date) {
    var off = -date.getTimezoneOffset();
    var sign = off >= 0 ? "+" : "-";
    var abs = Math.abs(off);
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) +
      "T" + pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":00" +
      sign + pad(Math.floor(abs / 60)) + ":" + pad(abs % 60);
  }
  function prettyLabel(date, withTime) {
    var months = ["January", "February", "March", "April", "May", "June", "July", "August",
      "September", "October", "November", "December"];
    var base = months[date.getMonth()] + " " + date.getDate() + ", " + date.getFullYear();
    if (!withTime) return base;
    return base + " · " + pad(date.getHours()) + ":" + pad(date.getMinutes());
  }
  function money(n) {
    if (n == null || isNaN(n)) return "";
    return "$" + Number(n).toLocaleString("en-US");
  }

  /* ---------- eligibility ---------- */
  var COUNTRY_NAMES = {
    KR: "South Korea", US: "United States", IN: "India", GB: "United Kingdom", DE: "Germany",
    FR: "France", JP: "Japan", CN: "China", CA: "Canada", AU: "Australia", NG: "Nigeria",
    KE: "Kenya", PK: "Pakistan", BD: "Bangladesh", ID: "Indonesia", PH: "Philippines",
    VN: "Vietnam", MX: "Mexico", BR: "Brazil", RU: "Russia"
  };
  var ALIASES = { KR: ["south korea", "republic of korea", "korea, republic of"],
    US: ["united states", "united states of america", "usa"],
    GB: ["united kingdom", "great britain"], RU: ["russia", "russian federation"], BR: ["brazil"] };

  function normaliseCountry(value) {
    return String(value || "").toLowerCase().replace(/[^a-z, ]+/g, " ").replace(/\s+/g, " ").trim();
  }

  function countryExcluded(item, code) {
    var list = item.excluded_countries || [];
    if (!list.length) return null;
    var names = [COUNTRY_NAMES[code]].concat(ALIASES[code] || []).map(normaliseCountry);
    for (var i = 0; i < list.length; i++) {
      var entry = normaliseCountry(list[i]);
      /* whole-name comparison: "North Korea" must never match "South Korea". */
      if (names.indexOf(entry) !== -1) return list[i];
    }
    return null;
  }

  function matchFor(item) {
    var p = state.profile;
    var tags = (item.eligibility && item.eligibility.tags) || [];
    var reasons = [];
    var excluded = countryExcluded(item, p.country);

    if (item.custom) {
      reasons.push({ kind: "ok", text: "You added this one, so there is nothing for the radar to verify." });
      return { state: "open", reasons: reasons };
    }

    if (excluded) {
      reasons.push({ kind: "no", text: "The rules for this hackathon exclude " + excluded + "." });
      return { state: "excluded", reasons: reasons };
    }

    if (item.region === "us") {
      if (p.country === "US") {
        reasons.push({ kind: "ok", text: "U.S. federal program, and your profile is in the United States." });
      } else {
        reasons.push({ kind: "warn", text: "U.S. federal program: applicants usually need U.S. residency or a U.S. institution. Read the eligibility section before you start." });
      }
    }
    if (tags.indexOf("individuals") !== -1) {
      reasons.push({ kind: "ok", text: "The agency accepts applications from individuals." });
    } else if (tags.indexOf("unrestricted") !== -1) {
      reasons.push({ kind: "ok", text: "The agency lists this as unrestricted — no applicant type is shut out." });
    }

    var ageMin = item.eligibility && item.eligibility.age_min;
    var blocked = false;
    if (ageMin) {
      if (p.age < ageMin) {
        blocked = true;
        reasons.push({ kind: "no", text: "Requires age " + ageMin + " or older; your profile says " + p.age + "." });
      } else {
        reasons.push({ kind: "ok", text: "You clear the " + ageMin + "+ age rule." });
      }
    }
    if (tags.indexOf("students_only") !== -1) {
      if (p.student) reasons.push({ kind: "ok", text: "Students only, and you are a student." });
      else { blocked = true; reasons.push({ kind: "no", text: "Students only, and your profile is not a student." }); }
    }
    if (tags.indexOf("no_companies") !== -1 && p.student) {
      reasons.push({ kind: "ok", text: "Companies are excluded, so a student entry is the intended shape." });
    }
    if (tags.indexOf("invite_only") !== -1) {
      reasons.push({ kind: "warn", text: "Invite only: you need an invitation from the organizer before the deadline means anything." });
    }
    if (tags.indexOf("worldwide") !== -1) {
      reasons.push({ kind: "ok", text: "Open to all countries" + (item.excluded_countries && item.excluded_countries.length
        ? " except " + item.excluded_countries.length + " listed ones, and " + (COUNTRY_NAMES[p.country] || p.country) + " is not among them."
        : ".") });
    }
    if (!tags.length && !ageMin) {
      reasons.push({ kind: "warn", text: "The source publishes no eligibility rules on its page, so this one is a check, not a yes." });
      return { state: "check", reasons: reasons };
    }
    if (blocked) return { state: "excluded", reasons: reasons };
    if (item.region === "us" && p.country !== "US") return { state: "check", reasons: reasons };
    if (tags.indexOf("invite_only") !== -1) return { state: "check", reasons: reasons };
    if (!reasons.some(function (r) { return r.kind === "ok"; })) {
      reasons.push({ kind: "warn", text: "Nothing on the page settles it for your profile." });
      return { state: "check", reasons: reasons };
    }
    return { state: "open", reasons: reasons };
  }

  var MATCH_TEXT = { open: "Open to you", check: "Needs a check", excluded: "Out of reach" };

  /* ---------- filtering ---------- */
  function searchBlob(item) {
    if (!item._blob) {
      item._blob = [item.title, item.organizer, item.location, item.summary]
        .concat(item.themes || [])
        .concat((item.eligibility && item.eligibility.text) || [])
        .join(" ").toLowerCase();
    }
    return item._blob;
  }

  function passes(item) {
    if (state.savedOnly && !state.saved.has(item.id)) return false;
    if (state.kinds.size && !state.kinds.has(item.kind)) return false;
    if (state.q) {
      var tokens = state.q.toLowerCase().split(/\s+/).filter(Boolean);
      for (var t = 0; t < tokens.length; t++) {
        if (searchBlob(item).indexOf(tokens[t]) === -1) return false;
      }
    }
    var m = matchFor(item).state;
    if (state.match === "open" && m !== "open") return false;
    if (state.match === "check" && m !== "check") return false;
    var amount = item.prize && item.prize.amount_usd;
    var ptype = item.prize && item.prize.type;
    if (state.prize === "cash" && !(ptype === "cash" || ptype === "mixed")) return false;
    if (state.prize === "1000" && !(amount >= 1000)) return false;
    if (state.prize === "10000" && !(amount >= 10000)) return false;
    if (state.prize === "none" && ptype !== "none") return false;
    if (state.urgency !== "any") {
      var days = daysLeft(item, state.now);
      if (hoursLeft(item, state.now) < 0) return false;
      if (days > Number(state.urgency)) return false;
    }
    return true;
  }

  function visibleItems() {
    var list = state.items.filter(passes);
    var sort = state.sort;
    list.sort(function (a, b) {
      if (sort === "prize") {
        var pa = (a.prize && a.prize.amount_usd) || 0;
        var pb = (b.prize && b.prize.amount_usd) || 0;
        if (pb !== pa) return pb - pa;
      }
      if (sort === "title") return a.title.localeCompare(b.title);
      return new Date(a.deadline) - new Date(b.deadline);
    });
    return list;
  }

  /* ---------- render: header + stats ---------- */
  function setText(id, text) {
    var el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  function renderProvenance() {
    var d = state.data;
    if (!d) return;
    var generated = new Date(d.generated_at);
    var hoursOld = (state.now - generated) / 3600000;
    var live = document.getElementById("live");
    var okSources = (d.sources || []).filter(function (s) { return s.status === "ok"; });
    var failed = (d.sources || []).filter(function (s) { return s.status !== "ok"; });

    live.classList.toggle("is-stale", hoursOld > 36 && hoursOld <= 72);
    live.classList.toggle("is-down", hoursOld > 72 || okSources.length === 0);
    setText("liveText", okSources.length + " source" + (okSources.length === 1 ? "" : "s") +
      " · collected " + (hoursOld < 1 ? "just now" : hoursOld < 24
        ? Math.round(hoursOld) + (Math.round(hoursOld) === 1 ? " hour ago" : " hours ago")
        : Math.round(hoursOld / 24) + (Math.round(hoursOld / 24) === 1 ? " day ago" : " days ago")));

    var parts = okSources.map(function (s) { return s.name + " (" + s.items + ")"; });
    var text = "Data from " + parts.join(" and ") + ", collected " +
      generated.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) + " · " +
      d.counts.instant_precision + " deadlines publish an exact time, " +
      d.counts.day_precision + " publish only a date." +
      (failed.length ? " Unavailable this build: " + failed.map(function (s) { return s.name; }).join(", ") + "." : "");
    setText("provenance", text);
  }

  function renderStats() {
    var now = state.now;
    var alive = state.items.filter(function (i) { return hoursLeft(i, now) >= 0; });
    var week = alive.filter(function (i) { return daysLeft(i, now) <= 7; });
    var three = alive.filter(function (i) { return daysLeft(i, now) <= 3; });
    setText("statTotal", alive.length);
    setText("statTotalNote", (state.data ? (state.data.sources || []).filter(function (s) { return s.status === "ok"; }).length : 0) +
      " public sources + yours");
    setText("statWeek", week.length);
    setText("statWeekNote", week.length ? "next: " + week[0].title.slice(0, 28) : "nothing this week");
    setText("statThree", three.length);
    setText("statThreeNote", three.length ? "act before the weekend" : "clear for now");
    setText("statSaved", state.saved.size);
    setText("statSavedNote", state.saved.size ? "one .ics file, two reminders each" : "star a row to start");
    setText("savedCount", state.saved.size);

    var counts = { open: 0, check: 0, excluded: 0 };
    alive.forEach(function (i) { counts[matchFor(i).state] += 1; });
    var verdict = document.getElementById("profileVerdict");
    verdict.innerHTML = "<b>" + alive.length + "</b> deadlines: <span class='v-open'>" + counts.open +
      " open to you</span>, <span class='v-check'>" + counts.check + " need a check</span>, <span class='v-excluded'>" +
      counts.excluded + " out of reach</span>";
  }

  function renderKindChips() {
    var host = document.getElementById("kindChips");
    var counts = {};
    state.items.forEach(function (i) { counts[i.kind] = (counts[i.kind] || 0) + 1; });
    var kinds = [
      { id: "hackathon", label: "Hackathon" },
      { id: "grant", label: "Grant" },
      { id: "scholarship", label: "Scholarship" },
      { id: "other", label: "Other" }
    ].filter(function (k) { return counts[k.id]; });
    host.innerHTML = "";
    kinds.forEach(function (k) {
      var b = document.createElement("button");
      b.type = "button";
      b.dataset.kind = k.id;
      b.className = state.kinds.has(k.id) ? "on" : "";
      b.innerHTML = k.label + " <small>" + counts[k.id] + "</small>";
      b.setAttribute("aria-pressed", state.kinds.has(k.id) ? "true" : "false");
      b.addEventListener("click", function () {
        if (state.kinds.has(k.id)) state.kinds.delete(k.id); else state.kinds.add(k.id);
        render();
      });
      host.appendChild(b);
    });
  }

  /* ---------- render: list ---------- */
  function precisionNote(item) {
    if (item.precision === "instant") return "exact time";
    return "date only";
  }

  function clashMap(list) {
    var clashes = {};
    for (var i = 0; i < list.length; i++) {
      for (var j = i + 1; j < list.length; j++) {
        var a = new Date(list[i].deadline).getTime();
        var b = new Date(list[j].deadline).getTime();
        if (Math.abs(a - b) <= 48 * 3600000) {
          clashes[list[i].id] = (clashes[list[i].id] || []).concat(list[j].title);
          clashes[list[j].id] = (clashes[list[j].id] || []).concat(list[i].title);
        }
      }
    }
    return clashes;
  }

  function rowFor(item, clashes) {
    var now = state.now;
    var match = matchFor(item);
    var li = document.createElement("li");
    li.className = "row" + (match.state === "excluded" ? " is-out" : "");
    li.dataset.id = item.id;
    li.dataset.testid = "item-row";
    li.dataset.match = match.state;
    li.dataset.kind = item.kind;
    li.tabIndex = 0;
    li.setAttribute("role", "button");
    li.setAttribute("aria-label", item.title + ", " + ddayLabel(item, now) + ", " + MATCH_TEXT[match.state]);

    var prizeText = (item.prize && item.prize.amount_usd) ? money(item.prize.amount_usd)
      : (item.prize && item.prize.text ? item.prize.text : "—");
    var prizeNote = item.prize && item.prize.type === "other" ? "non-cash" :
      item.prize && item.prize.amount_usd ? "" : (item.prize && item.prize.type === "none" ? "no prize listed" : "");
    var themeText = (item.themes || []).slice(0, 2).join(" · ");
    var clash = clashes[item.id];
    li.innerHTML =
      '<span class="dday ' + urgencyState(item, now) + '">' + ddayLabel(item, now) + "</span>" +
      '<div class="what"><h3></h3><p class="meta"></p></div>' +
      '<div class="when"><span class="date"></span><span class="prec ' + (item.precision === "instant" ? "exact" : "") + '">' +
        precisionNote(item) + "</span></div>" +
      '<div class="prize"></div>' +
      '<div><span class="match ' + match.state + '">' + MATCH_TEXT[match.state] + "</span></div>" +
      '<div class="row-actions">' +
        '<button class="icon-btn star" type="button" aria-label="Save for later" aria-pressed="' +
          (state.saved.has(item.id) ? "true" : "false") + '">' + (state.saved.has(item.id) ? "★" : "☆") + "</button>" +
      "</div>";

    li.querySelector("h3").textContent = item.title;
    var metaBits = [item.organizer || "Unknown organizer"];
    if (themeText) metaBits.push(themeText);
    if (clash) metaBits.push("⚠ collides with " + clash[0]);
    li.querySelector(".meta").textContent = metaBits.join(" · ");
    li.querySelector(".date").textContent = item.label;
    li.querySelector(".prize").textContent = prizeText;
    if (prizeNote) {
      var small = document.createElement("small");
      small.textContent = prizeNote;
      li.querySelector(".prize").appendChild(small);
    }

    li.querySelector(".star").addEventListener("click", function (ev) {
      ev.stopPropagation();
      toggleSave(item.id);
    });
    li.addEventListener("click", function () { openDrawer(item); });
    li.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); openDrawer(item); }
    });
    return li;
  }

  function renderList(list) {
    var host = document.getElementById("list");
    host.innerHTML = "";
    /* A collision only matters between deadlines you have actually committed to,
       so the check runs over the saved list, not the whole board. */
    var savedItems = state.items.filter(function (i) { return state.saved.has(i.id); });
    var clashes = clashMap(savedItems);
    list.forEach(function (item) { host.appendChild(rowFor(item, clashes)); });

    var empty = document.getElementById("empty");
    empty.hidden = list.length > 0;

    var clashKeys = Object.keys(clashes);
    var note = document.getElementById("clashNote");
    if (clashKeys.length) {
      var pair = clashes[clashKeys[0]];
      note.hidden = false;
      note.innerHTML = "<b>" + clashKeys.length + "</b> of your saved deadlines land within 48 hours of another one" +
        (pair && pair.length ? " — for example “" + escapeXml(pair[0]) + "”." : ".") +
        " Plan the week, not the deadline.";
    } else {
      note.hidden = true;
    }

    setText("resultCount", list.length);
    var alive = state.items.filter(function (i) { return hoursLeft(i, state.now) >= 0; }).length;
    setText("resultSub", list.length === state.items.length
      ? "showing everything on the radar"
      : "filtered from " + alive + " open deadlines");
    setText("exportNote", "Exports carry the source link and two reminders (7 days and 2 days before). " +
      "Filtered view: " + list.length + " items · saved: " + state.saved.size + " items.");
  }

  /* ---------- render: radar ---------- */
  function renderRadar() {
    var svg = document.getElementById("radarSvg");
    var plot = document.getElementById("plot");
    var width = Math.max(320, plot.clientWidth || 900);
    var height = width < 620 ? 176 : 236;
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("width", width);
    svg.setAttribute("height", height);

    var padL = 34, padR = 16, padTop = 24, padBottom = 34;
    var innerW = width - padL - padR;
    var innerH = height - padTop - padBottom;
    var totalDays = WEEKS * 7;
    var now = state.now;

    function x(day) { return padL + (Math.max(0, Math.min(totalDays, day)) / totalDays) * innerW; }

    var parts = [];
    /* urgency band: the next three days */
    parts.push('<rect x="' + x(0) + '" y="' + padTop + '" width="' + (x(3) - x(0)) + '" height="' + innerH +
      '" fill="#d92d20" opacity=".10"/>');
    parts.push('<rect x="' + x(3) + '" y="' + padTop + '" width="' + (x(7) - x(3)) + '" height="' + innerH +
      '" fill="#f79009" opacity=".08"/>');

    for (var w = 0; w <= WEEKS; w++) {
      var day = w * 7;
      var d = new Date(now.getTime() + day * DAY);
      var label = d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
      var xx = x(day);
      parts.push('<line x1="' + xx + '" y1="' + padTop + '" x2="' + xx + '" y2="' + (padTop + innerH) +
        '" stroke="#e4dfd4" stroke-width="1"/>');
      if (w < WEEKS) {
        parts.push('<text x="' + (xx + 4) + '" y="' + (height - 12) +
          '" font-size="10.5" fill="#7d858c" font-family="Inter, sans-serif">' + label + "</text>");
      }
    }
    /* months across the top */
    var lastMonth = -1;
    for (var w2 = 0; w2 < WEEKS; w2++) {
      var dd = new Date(now.getTime() + (w2 * 7 + 3) * DAY);
      if (dd.getMonth() !== lastMonth) {
        lastMonth = dd.getMonth();
        parts.push('<text x="' + x(w2 * 7) + '" y="' + (padTop - 8) +
          '" font-size="10" letter-spacing="1.2" fill="#4b5359" font-family="Inter, sans-serif">' +
          dd.toLocaleDateString("en-GB", { month: "long" }).toUpperCase() + "</text>");
      }
    }
    parts.push('<line x1="' + x(0) + '" y1="' + padTop + '" x2="' + x(0) + '" y2="' + (padTop + innerH) +
      '" stroke="#14181c" stroke-width="1.4"/>');
    parts.push('<text x="' + (x(0) + 5) + '" y="' + (padTop + 10) +
      '" font-size="10" fill="#14181c" font-family="Inter, sans-serif" font-weight="600">TODAY</text>');

    /* one column per day, dots stacked from the baseline: a deadline-density strip */
    var baseY = padTop + innerH - 10;
    var step = Math.max(12, (innerH - 26) / 7);
    var mark = state.items
      .filter(function (item) {
        var dl = daysLeft(item, now);
        return dl >= 0 && dl <= totalDays && hoursLeft(item, now) >= 0;
      })
      .sort(function (a, b) { return new Date(a.deadline) - new Date(b.deadline); });

    var byDay = {};
    mark.forEach(function (item) {
      var dl = daysLeft(item, now);
      (byDay[dl] = byDay[dl] || []).push(item);
    });

    var dots = [];
    Object.keys(byDay).forEach(function (key) {
      var dl = Number(key);
      var column = byDay[key].slice().sort(function (a, b) {
        return ((b.prize && b.prize.amount_usd) || 0) - ((a.prize && a.prize.amount_usd) || 0);
      });
      var shown = column.slice(0, 7);
      shown.forEach(function (item, k) {
        var match = matchFor(item).state;
        var visible = passes(item);
        var amount = (item.prize && item.prize.amount_usd) || 0;
        var r = Math.max(3.4, Math.min(7.6, 3.2 + Math.log10(amount + 10) * 1.35)) * (k > 3 ? 0.82 : 1);
        var color = item.custom ? "#8a6d3b" : item.kind === "grant" ? "#6e56cf" : "#06aed4";
        var opacity = !visible ? 0.16 : match === "excluded" ? 0.3 : 1;
        dots.push({
          item: item, cx: x(dl + 0.5), cy: baseY - k * step, r: r, color: color, opacity: opacity,
          ring: match === "check", hollow: match === "excluded"
        });
      });
      if (column.length > 7) {
        parts.push('<text x="' + x(dl + 0.5) + '" y="' + (baseY - 7 * step - 2) +
          '" text-anchor="middle" font-size="9.5" fill="#7d858c" font-family="Inter, sans-serif">+' +
          (column.length - 7) + "</text>");
      }
    });

    dots.forEach(function (d) {
      parts.push('<circle class="dot" data-id="' + d.item.id + '" cx="' + d.cx + '" cy="' + d.cy + '" r="' + d.r +
        '" fill="' + (d.hollow ? "none" : d.color) + '" stroke="' + (d.hollow ? d.color : (d.ring ? "#14181c" : "none")) +
        '" stroke-width="' + (d.hollow ? 1.5 : (d.ring ? 1.4 : 0)) + '" opacity="' + d.opacity +
        '" style="cursor:pointer">' +
        "<title>" + escapeXml(d.item.title) + " — " + escapeXml(d.item.label) + "</title></circle>");
    });

    svg.innerHTML = parts.join("");
    svg.querySelectorAll(".dot").forEach(function (node, idx) {
      var dot = dots[idx];
      node.addEventListener("mouseenter", function (ev) {
        var tip = document.getElementById("tip");
        tip.innerHTML = "<b>" + escapeXml(dot.item.title) + "</b>" + escapeXml(dot.item.label) +
          " · " + ddayLabel(dot.item, now);
        var rect = plot.getBoundingClientRect();
        tip.style.left = (dot.cx / width) * rect.width + "px";
        tip.style.top = (dot.cy / height) * rect.height + "px";
        tip.hidden = false;
      });
      node.addEventListener("mouseleave", function () {
        document.getElementById("tip").hidden = true;
      });
      node.addEventListener("click", function () { openDrawer(dot.item); });
    });
  }

  function escapeXml(s) {
    return String(s == null ? "" : s).replace(/[<>&'"]/g, function (c) {
      return { "<": "&lt;", ">": "&gt;", "&": "&amp;", "'": "&apos;", '"': "&quot;" }[c];
    });
  }

  /* ---------- drawer ---------- */
  function openDrawer(item) {
    state.active = item.id;
    var drawer = document.getElementById("drawer");
    var body = document.getElementById("drawerBody");
    var match = matchFor(item);
    var now = state.now;
    var saved = state.saved.has(item.id);
    var prize = item.prize || {};
    var eligText = (item.eligibility && item.eligibility.text) || [];

    var reasons = match.reasons.map(function (r) {
      var icon = r.kind === "ok" ? "✓" : r.kind === "warn" ? "!" : "×";
      return '<div class="reason ' + r.kind + '"><i>' + icon + "</i><span>" + escapeXml(r.text) + "</span></div>";
    }).join("");

    body.innerHTML =
      '<p class="d-tag">' + escapeXml(item.kind) + " · from " + escapeXml(item.source === "devpost" ? "Devpost" :
        item.source === "grantsgov" ? "Grants.gov" : "your own list") + "</p>" +
      '<h2 class="d-title" id="drawerTitle">' + escapeXml(item.title) + "</h2>" +
      '<p class="d-org">' + escapeXml(item.organizer || "Unknown organizer") +
        (item.location ? " · " + escapeXml(item.location) : "") + "</p>" +
      '<div class="d-grid">' +
        '<div class="d-cell"><span>Deadline</span><b>' + escapeXml(item.label) + "</b><small>" +
          escapeXml(item.precision === "instant" ? "exact time, as published" : "date only, as published") + "</small></div>" +
        '<div class="d-cell"><span>Days left</span><b>' + ddayLabel(item, now) + "</b><small>" +
          (hoursLeft(item, now) >= 0 ? Math.round(hoursLeft(item, now)) + " hours, counted in the publisher's zone" : "closed") +
          "</small></div>" +
        '<div class="d-cell"><span>Prize</span><b>' + escapeXml(prize.text || (prize.amount_usd ? money(prize.amount_usd) : "Not listed")) +
          "</b><small>" + escapeXml(prize.type === "mixed" ? "cash and non-cash" : prize.type === "cash" ? "cash" :
            prize.type === "other" ? "non-cash prizes" : "no prize published") + "</small></div>" +
        '<div class="d-cell"><span>Verdict</span><b>' + MATCH_TEXT[match.state] + "</b><small>" +
          escapeXml(item.region === "us" ? "U.S. federal program" : item.region === "worldwide" ? "open worldwide" : "your own entry") +
          "</small></div>" +
      "</div>" +
      '<div class="d-section"><h3>Why this verdict</h3>' + reasons + "</div>" +
      (eligText.length ? '<div class="d-section"><h3>What the source says about eligibility</h3><ul>' +
        eligText.map(function (t) { return "<li>" + escapeXml(t) + "</li>"; }).join("") + "</ul></div>" :
        '<div class="d-section"><h3>What the source says about eligibility</h3><p>Nothing on the page. That is why the row says check.</p></div>') +
      (item.summary ? '<div class="d-section"><h3>Summary from the source</h3><p>' + escapeXml(item.summary) + "</p></div>" : "") +
      (item.note ? '<div class="d-section"><h3>Your note</h3><p>' + escapeXml(item.note) + "</p></div>" : "") +
      (item.url ? '<div class="d-section"><h3>Source</h3><p><a href="' + escapeXml(item.url) + '" target="_blank" rel="noopener">' +
        escapeXml(item.url) + "</a></p></div>" : "") +
      '<div class="d-actions">' +
        '<button class="btn primary" type="button" id="drawerIcs">Add to calendar</button>' +
        '<button class="btn" type="button" id="drawerSave" aria-pressed="' + saved + '">' + (saved ? "★ Saved" : "☆ Save") + "</button>" +
        (item.url ? '<a class="btn ghost" href="' + escapeXml(item.url) + '" target="_blank" rel="noopener">Open source ↗</a>' : "") +
        (item.custom ? '<button class="btn ghost" type="button" id="drawerRemove">Remove</button>' : "") +
      "</div>";

    drawer.hidden = false;
    document.getElementById("drawerIcs").addEventListener("click", function () {
      DeadlineICS.download([item], { name: "Deadline Radar — " + item.title });
      toast("Calendar file for “" + item.title.slice(0, 40) + "” downloaded");
    });
    document.getElementById("drawerSave").addEventListener("click", function () {
      toggleSave(item.id);
      openDrawer(item);
    });
    var remove = document.getElementById("drawerRemove");
    if (remove) {
      remove.addEventListener("click", function () {
        state.custom = state.custom.filter(function (c) { return c.id !== item.id; });
        writeJSON(KEYS.custom, state.custom);
        closeDrawer();
        rebuild();
        toast("Removed from your list");
      });
    }
    document.getElementById("drawerClose").focus();
  }

  function closeDrawer() {
    document.getElementById("drawer").hidden = true;
    state.active = null;
  }

  /* ---------- actions ---------- */
  function toggleSave(id) {
    if (state.saved.has(id)) state.saved.delete(id); else state.saved.add(id);
    writeJSON(KEYS.saved, Array.from(state.saved));
    render();
    if (!document.getElementById("drawer").hidden && state.active === id) {
      var btn = document.getElementById("drawerSave");
      if (btn) {
        var saved = state.saved.has(id);
        btn.textContent = saved ? "★ Saved" : "☆ Save";
        btn.setAttribute("aria-pressed", String(saved));
      }
    }
  }

  function toast(message) {
    var el = document.getElementById("toast");
    el.textContent = message;
    el.classList.add("on");
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.classList.remove("on"); }, 2600);
  }

  function exportList(list, label) {
    if (!list.length) { toast("Nothing to export under these filters"); return; }
    var out = DeadlineICS.download(list, { name: "Deadline Radar — " + label });
    toast(out.count + " deadlines written to " + out.filename);
  }

  /* ---------- custom deadlines ---------- */
  function addCustom(form) {
    var title = document.getElementById("addTitleInput").value.trim();
    var dateStr = document.getElementById("addDate").value;
    var timeStr = document.getElementById("addTime").value;
    if (!title || !dateStr) return;
    var parts = dateStr.split("-").map(Number);
    var withTime = !!timeStr;
    var tparts = withTime ? timeStr.split(":").map(Number) : [23, 59];
    var dt = new Date(parts[0], parts[1] - 1, parts[2], tparts[0], tparts[1], 0);
    var item = {
      id: "custom:" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
      source: "you",
      kind: document.getElementById("addKind").value,
      title: title,
      organizer: "Added by you",
      url: document.getElementById("addUrl").value.trim(),
      opens: null,
      deadline: isoWithOffset(dt),
      precision: withTime ? "instant" : "day",
      zone: "local",
      label: prettyLabel(dt, withTime),
      prize: { amount_usd: null, text: "", cash_prizes: 0, other_prizes: 0, type: "none" },
      eligibility: { tags: [], age_min: null, text: [] },
      region: "any",
      region_note: "",
      participants: null,
      location: "",
      invite_only: false,
      custom: true,
      note: document.getElementById("addNote").value.trim()
    };
    state.custom.push(item);
    writeJSON(KEYS.custom, state.custom);
    return item;
  }

  function customToItems() {
    return state.custom.map(function (c) {
      return Object.assign({}, c, { _blob: null });
    });
  }

  /* ---------- boot ---------- */
  function rebuild() {
    state.items = (state.data ? state.data.items.slice() : []).concat(customToItems());
    state.items.forEach(function (i) { i._blob = null; });
    render();
  }

  function render() {
    renderProvenance();
    renderStats();
    renderKindChips();
    var list = visibleItems();
    renderList(list);
    renderRadar();
  }

  function wire() {
    var search = document.getElementById("search");
    search.addEventListener("input", function () { state.q = search.value.trim(); render(); });

    document.getElementById("profileFilter").addEventListener("click", function (ev) {
      var btn = ev.target.closest("button[data-f]");
      if (!btn) return;
      state.match = btn.dataset.f;
      Array.prototype.forEach.call(this.children, function (b) { b.classList.toggle("on", b === btn); });
      render();
    });

    document.getElementById("urgencyChips").addEventListener("click", function (ev) {
      var btn = ev.target.closest("button[data-u]");
      if (!btn) return;
      state.urgency = btn.dataset.u;
      Array.prototype.forEach.call(this.children, function (b) { b.classList.toggle("on", b === btn); });
      render();
    });

    document.getElementById("prizeSel").addEventListener("change", function () {
      state.prize = this.value; render();
    });
    document.getElementById("sortSel").addEventListener("change", function () {
      state.sort = this.value; render();
    });
    document.getElementById("btnSaved").addEventListener("click", function () {
      state.savedOnly = !state.savedOnly;
      this.setAttribute("aria-pressed", String(state.savedOnly));
      render();
    });

    var pStudent = document.getElementById("pStudent");
    var pAge = document.getElementById("pAge");
    var pCountry = document.getElementById("pCountry");
    pStudent.checked = state.profile.student;
    pAge.value = state.profile.age;
    pCountry.value = state.profile.country;
    pStudent.addEventListener("change", function () {
      state.profile.student = this.checked; saveProfile(); render();
    });
    pAge.addEventListener("change", function () {
      var v = Math.max(13, Math.min(99, Number(this.value) || 20));
      state.profile.age = v; this.value = v; saveProfile(); render();
    });
    pCountry.addEventListener("change", function () {
      state.profile.country = this.value; saveProfile(); render();
    });

    document.getElementById("btnExportTop").addEventListener("click", function () {
      exportList(visibleItems(), "filtered view");
    });
    document.getElementById("btnExportFiltered").addEventListener("click", function () {
      exportList(visibleItems(), "filtered view");
    });
    document.getElementById("btnExportSaved").addEventListener("click", function () {
      var saved = state.items.filter(function (i) { return state.saved.has(i.id); });
      if (!saved.length) { toast("Star a few rows first — the saved list is empty"); return; }
      exportList(saved, "saved list");
    });
    document.getElementById("btnSubscribe").addEventListener("click", function () {
      var url = new URL("data/feeds/deadlines.ics", window.location.href).href;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(function () {
          toast("Feed URL copied — add it to Google Calendar as “From URL”");
        }, function () { toast(url); });
      } else { toast(url); }
    });

    document.getElementById("drawerClose").addEventListener("click", closeDrawer);
    document.getElementById("drawer").addEventListener("click", function (ev) {
      if (ev.target === this) closeDrawer();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        closeDrawer();
        closeModal();
      }
      if (ev.key === "/" && document.activeElement !== search) {
        ev.preventDefault(); search.focus();
      }
    });

    var modal = document.getElementById("modal");
    function openModal() {
      modal.hidden = false;
      document.getElementById("addDate").value = new Date(Date.now() + 14 * DAY).toISOString().slice(0, 10);
      document.getElementById("addTitleInput").focus();
    }
    function closeModalInner() { modal.hidden = true; }
    window.__closeModal = closeModalInner;
    document.getElementById("btnAdd").addEventListener("click", openModal);
    document.getElementById("addCancel").addEventListener("click", closeModalInner);
    modal.addEventListener("click", function (ev) { if (ev.target === modal) closeModalInner(); });
    document.getElementById("addForm").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var item = addCustom();
      if (!item) return;
      closeModalInner();
      this.reset();
      rebuild();
      toast("Added “" + item.title.slice(0, 40) + "” to the radar");
    });

    document.getElementById("emptyReset").addEventListener("click", function () {
      state.q = ""; state.kinds.clear(); state.match = "all"; state.prize = "any";
      state.urgency = "any"; state.savedOnly = false;
      search.value = "";
      document.getElementById("prizeSel").value = "any";
      document.getElementById("btnSaved").setAttribute("aria-pressed", "false");
      Array.prototype.forEach.call(document.querySelectorAll("#profileFilter button"), function (b) {
        b.classList.toggle("on", b.dataset.f === "all");
      });
      Array.prototype.forEach.call(document.querySelectorAll("#urgencyChips button"), function (b) {
        b.classList.toggle("on", b.dataset.u === "any");
      });
      render();
    });

    var resizeTimer;
    window.addEventListener("resize", function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(renderRadar, 120);
    });
  }

  function closeModal() {
    var modal = document.getElementById("modal");
    if (modal && !modal.hidden && window.__closeModal) window.__closeModal();
  }

  function boot() {
    loadLocal();
    wire();
    fetch("data/deadlines.json", { cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (data) {
        state.data = data;
        state.now = new Date();
        rebuild();
        document.documentElement.dataset.ready = "1";
      })
      .catch(function (err) {
        setText("liveText", "Data unavailable — " + err.message);
        document.getElementById("live").classList.add("is-down");
        setText("provenance", "Could not read data/deadlines.json. Serve this folder over HTTP " +
          "(python3 -m http.server) rather than opening the file directly.");
        setText("resultSub", "No data loaded");
      })
      .finally(function () { state.now = new Date(); });
  }

  window.__radar = {
    state: state,
    matchFor: matchFor,
    visibleItems: visibleItems,
    daysLeft: daysLeft,
    render: render
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
