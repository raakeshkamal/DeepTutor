import pathlib, sqlite3, json, html, datetime, math, os

# Every path resolves from this file, so the build runs from any directory.
# Home starts from the live TopicAtlas grid (banner + path cards) and improves
# it: two-line titles, a waiting marker only where it is true, correct plurals.
HERE = pathlib.Path(__file__).resolve().parent      # mockups/frontend-redesign/render
MOCK = HERE.parent                                  # mockups/frontend-redesign
HOME = pathlib.Path(os.environ.get("DEEPTUTOR_HOME", "~/deeptutor")).expanduser()
MAST = f"file:{HOME}/data/user/workspace/learning/mastery/mastery.sqlite3?mode=ro"

ZE = "topic_1631e1c738ae4b23a8a5ec398ab1137a"  # the path session-real.html renders

con = sqlite3.connect(MAST, uri=True)
con.row_factory = sqlite3.Row
NOW = datetime.datetime.now().timestamp()


def _cut(text, n):
    text = (text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0]
    return (cut or text[:n]).rstrip(" ,;:") + "…"


def _relative(ts):
    """Port of formatRelativeTime (web/lib/relative-time.ts), English wording."""
    diff = round(ts - NOW)
    units = [(31536000, "year"), (2592000, "month"), (604800, "week"),
             (86400, "day"), (3600, "hour"), (60, "minute")]
    for size, name in units:
        if abs(diff) >= size:
            value = round(diff / size)
            if value == -1 and name in ("day", "week", "month", "year"):
                return {"day": "yesterday", "week": "last week",
                        "month": "last month", "year": "last year"}[name]
            return f"{abs(value)} {name}{'s' if value not in (-1, 1) else ''} ago"
    return "just now"


def _progress_ring(frac):
    """ProgressRing geometry: neutral track, ink arc, percent inside."""
    size, stroke = 34, 2.5
    radius = (size - stroke) / 2.0
    circ = 2 * math.pi * radius
    pct = round(frac * 100)
    arc = ""
    if frac >= 0.999:
        arc = (f'<circle class="pring-arc full" cx="17" cy="17" r="{radius:.1f}" '
               f'stroke-width="{stroke}"/>')
    elif frac > 0:
        arc = (f'<circle class="pring-arc" cx="17" cy="17" r="{radius:.1f}" '
               f'stroke-width="{stroke}" stroke-dasharray="{circ:.2f}" '
               f'stroke-dashoffset="{circ * (1 - frac):.2f}"/>')
    return (f'<span class="progress-ring" role="img" aria-label="{pct} percent complete">'
            f'<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}" aria-hidden="true">'
            f'<circle class="pring-track" cx="17" cy="17" r="{radius:.1f}" stroke-width="{stroke}"/>'
            f'{arc}</svg><span>{pct}%</span></span>')


ROUTE_ICON = ('<svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" '
              'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
              '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/>'
              '<circle cx="18" cy="5" r="3"/></svg>')
CHECK_ICON = ('<svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" '
              'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
              '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/></svg>')
SPARKLE_ICON = ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" '
                'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
                '<path d="M9.9 15.5A2 2 0 0 0 8.5 14.1L2.4 12.5a.5.5 0 0 1 0-1L8.5 9.9A2 2 0 0 0 9.9 8.5l1.6-6.1a.5.5 0 0 1 1 0l1.6 6.1a2 2 0 0 0 1.4 1.4l6.1 1.6a.5.5 0 0 1 0 1l-6.1 1.6a2 2 0 0 0-1.4 1.4l-1.6 6.1a.5.5 0 0 1-1 0z"/>'
                '<path d="M20 3v4"/><path d="M22 5h-4"/></svg>')
ARROW_ICON = ('<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" '
              'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
              '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>')
PLUS_ICON = ('<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" '
             'stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>')


# ---------- load topics exactly as the live atlas sees them ----------
meta = {}
for r in con.execute("SELECT path_id, goal, description, status FROM mastery_topic_meta"):
    meta[r["path_id"]] = dict(r)
sessions = {}
for r in con.execute("SELECT path_id, COUNT(*) c FROM mastery_path_sessions GROUP BY path_id"):
    sessions[r["path_id"]] = r["c"]

topics = []
for r in con.execute("SELECT path_id, state_json, updated_at FROM mastery_paths ORDER BY updated_at DESC"):
    pid = r["path_id"]
    if (meta.get(pid) or {}).get("status") not in (None, "active"):
        continue
    st = json.loads(r["state_json"])
    levels = st.get("mastery_levels") or {}
    reps = st.get("repetition_states") or {}
    mods = st.get("modules") or []
    total = sum(len(m.get("knowledge_points") or []) for m in mods)
    mastered = sum(1 for v in levels.values() if isinstance(v, (int, float)) and v >= 0.9)
    due = sum(1 for kid, v in reps.items()
              if isinstance(v, dict) and isinstance(v.get("next_review_at"), (int, float))
              and v["next_review_at"] <= NOW and float(levels.get(kid) or 0) >= 0.9)
    m = meta.get(pid) or {}
    topics.append({
        "id": pid, "name": st.get("name") or "Untitled topic",
        "desc": m.get("description") or m.get("goal") or "",
        "modules": len(mods), "total": total, "mastered": mastered,
        "complete": total > 0 and mastered >= total,
        "updated": r["updated_at"], "sessions": sessions.get(pid, 0),
        "due": due, "pending": bool(st.get("pending_question")),
    })

due_topics = [t for t in topics if t["due"] > 0]
due_total = sum(t["due"] for t in due_topics)
first_due = due_topics[0] if due_topics else None


# ---------- learning tracker: knowledge points completed per day ----------
CHAT = f"file:{HOME}/data/user/chat_history.db?mode=ro"
chat = sqlite3.connect(CHAT, uri=True)
chat.row_factory = sqlite3.Row

STREAK_GOAL, DAILY_GOAL, STRETCH_GOAL = 1, 3, 6

_names = {t["id"]: t["name"] for t in topics}
_evidence = {}
for _r in con.execute("SELECT path_id, timestamp FROM mastery_learning_evidence"):
    _d = datetime.datetime.fromtimestamp(_r["timestamp"]).strftime("%Y-%m-%d")
    _cell = _evidence.setdefault(_d, {"graded": 0, "paths": {}})
    _cell["graded"] += 1
    _pn = _names.get(_r["path_id"], "A path")
    _cell["paths"][_pn] = _cell["paths"].get(_pn, 0) + 1

_path_of_kp = {}
_first_correct = {}
_completed_paths = {}
for _r in chat.execute(
        "SELECT knowledge_point_id, created_at, mastery_path_id FROM notebook_entries "
        "WHERE result='correct' AND knowledge_point_id IS NOT NULL ORDER BY created_at"):
    _kp = _r["knowledge_point_id"]
    if _kp not in _first_correct:
        _first_correct[_kp] = _r["created_at"]
        _completed_paths[_kp] = _r["mastery_path_id"]

TODAY = datetime.date.today()
DAYS = {}
for _kp, _ts in _first_correct.items():
    _d = datetime.datetime.fromtimestamp(_ts).strftime("%Y-%m-%d")
    _cell = DAYS.setdefault(_d, {"completed": 0, "graded": 0, "paths": {}})
    _cell["completed"] += 1
    _pn = _names.get(_completed_paths.get(_kp) or "", "")
    if _pn:
        _cell["paths"][_pn] = _cell["paths"].get(_pn, 0) + 1
for _d, _ev in _evidence.items():
    _cell = DAYS.setdefault(_d, {"completed": 0, "graded": 0, "paths": {}})
    _cell["graded"] = _ev["graded"]
    for _pn, _n in _ev["paths"].items():
        _cell["paths"][_pn] = _n  # evidence counts are authoritative per path


def _streaks(days):
    longest = run = 0
    prev = None
    for dtext in sorted(days):
        d = datetime.date.fromisoformat(dtext)
        run = run + 1 if prev and (d - prev).days == 1 else 1
        longest = max(longest, run)
        prev = d
    current = 0
    cursor = TODAY
    if cursor.isoformat() not in days:
        cursor -= datetime.timedelta(days=1)
    while cursor.isoformat() in days:
        current += 1
        cursor -= datetime.timedelta(days=1)
    return longest, current


_completion_days = {d for d, v in DAYS.items() if v["completed"] >= 1}
LONGEST_STREAK, CURRENT_STREAK = _streaks(_completion_days)
STUDIED_DAYS = len(_evidence)
GOAL_DAYS = sum(1 for v in DAYS.values() if v["completed"] >= DAILY_GOAL)
TODAY_COMPLETED = DAYS.get(TODAY.isoformat(), {}).get("completed", 0)
_review_days = {}
for _r in con.execute(
        "SELECT timestamp FROM mastery_learning_evidence WHERE assessment_type='review'"):
    _d = datetime.datetime.fromtimestamp(_r["timestamp"]).strftime("%Y-%m-%d")
    _review_days[_d] = _review_days.get(_d, 0) + 1
for _d, _n in _review_days.items():
    DAYS.setdefault(_d, {"completed": 0, "graded": 0, "paths": {}})["reviews"] = _n
REVIEWS_TOTAL = sum(_review_days.values())
TOTAL_COMPLETED = len(_first_correct)
GRADED_TOTAL = sum(v["graded"] for v in DAYS.values())
WEEK_COMPLETED = sum(DAYS.get((TODAY - datetime.timedelta(days=b)).isoformat(), {}).get("completed", 0)
                     for b in range(7))


def _level(cell):
    if not cell or (cell["graded"] == 0 and cell["completed"] == 0):
        return 0
    if cell["completed"] >= STRETCH_GOAL:
        return 4
    if cell["completed"] >= DAILY_GOAL:
        return 3
    if cell["completed"] >= STREAK_GOAL:
        return 2
    return 1


_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

def _tracker_html():
    monday = TODAY - datetime.timedelta(days=TODAY.weekday())
    start = monday - datetime.timedelta(weeks=25)
    cells = []
    month_cells = []
    for week in range(26):
        first_of_week = start + datetime.timedelta(weeks=week)
        month_cells.append(first_of_week.strftime("%b") if first_of_week.day <= 7 else "")
        for offset in range(7):
            d = first_of_week + datetime.timedelta(days=offset)
            if d > TODAY:
                cells.append('<span class="heat-cell future"></span>')
                continue
            cell = DAYS.get(d.isoformat())
            lvl = _level(cell)
            completed = cell["completed"] if cell else 0
            title = f"{d.strftime('%a %-d %b')}: {completed} completed"
            today_cls = ' today' if d == TODAY else ''
            cells.append(f'<button type="button" class="heat-cell lvl{lvl}{today_cls}" data-day="{d.isoformat()}" '
                         f'title="{html.escape(title)}" aria-label="{html.escape(title)}"></button>')
    month_row = "".join(f'<span>{html.escape(m)}</span>' for m in month_cells)
    weekday_col = "".join(f'<span>{w[0]}</span>' for w in _WEEKDAYS)
    bars = []
    for back in range(6, -1, -1):
        d = TODAY - datetime.timedelta(days=back)
        cell = DAYS.get(d.isoformat())
        n = cell["completed"] if cell else 0
        h = max(6, min(100, n / STRETCH_GOAL * 100)) if n else 3
        flame = ""
        cls = "bar today" if back == 0 else "bar"
        bars.append(f'<button type="button" class="{cls}" data-day="{d.isoformat()}" '
                    f'aria-label="{d.strftime("%a %-d %b")}: {n} completed">'
                    f'<span class="bar-track"><span class="bar-fill lvl{_level(cell)}" style="height:{h:.0f}%">'
                    f'{flame}</span></span><span class="bar-day">{d.strftime("%a")[0]}</span>'
                    f'<span class="bar-num">{n if n else ""}</span></button>')
    days_json = {}
    cursor = start
    while cursor <= TODAY:
        iso = cursor.isoformat()
        cell = DAYS.get(iso) or {"completed": 0, "graded": 0, "paths": {}}
        days_json[iso] = {
            "label": cursor.strftime("%a %-d %b, %Y"),
            "completed": cell["completed"], "graded": cell["graded"],
            "reviews": cell.get("reviews", 0),
            "paths": cell["paths"],
        }
        cursor += datetime.timedelta(days=1)
    return f'''
<section class="card tracker" aria-label="Your learning progress">
  <div class="tracker-top">
    <div class="tracker-streak">
      <h2>Your progress</h2>
      <div class="streak-big">{WEEK_COMPLETED} <span>completed this week</span></div>
      <div class="streak-status">Across all your paths, in the last seven days.</div>
      <div class="goal-legend">
        <span><i class="dot lvl2"></i> Completed 1–2 a day</span>
        <span><i class="dot lvl3"></i> Completed 3–5 a day</span>
        <span><i class="dot lvl4"></i> Completed 6+ a day</span>
      </div>
    </div>
    <div class="tracker-week" role="group" aria-label="Knowledge points completed in the last seven days">
      {''.join(bars)}
    </div>
  </div>
  <div class="tracker-stats">
    <div><span class="tstat-label">Days studied</span><span class="tstat-value">{STUDIED_DAYS} <small>days</small></span></div>
    <div><span class="tstat-label">Knowledge points completed</span><span class="tstat-value">{TOTAL_COMPLETED} <small>points</small></span></div>
    <div><span class="tstat-label">Reviews completed</span><span class="tstat-value">{REVIEWS_TOTAL} <small>reviews</small></span></div>
    <div><span class="tstat-label">Answers graded</span><span class="tstat-value">{GRADED_TOTAL} <small>answers</small></span></div>
  </div>
  <div class="heat-wrap">
    <div class="heat-months">{month_row}</div>
    <div class="heat-body">
      <div class="heat-grid">{''.join(cells)}</div>
      <div class="heat-days">{weekday_col}</div>
    </div>
  </div>
  <div class="heat-legend">
    <span><i class="sw lvl1"></i> Studied</span>
    <span><i class="sw lvl2"></i> Completed 1–2</span>
    <span><i class="sw lvl3"></i> Completed 3–5</span>
    <span><i class="sw lvl4"></i> Completed 6+</span>
  </div>
  <p class="tracker-note">A knowledge point counts on the day you first answer it correctly. Click a day for its detail.</p>
  <div class="tracker-pop" hidden></div>
  <script type="application/json" id="trackerDays">{json.dumps(days_json)}</script>
</section>'''




def _card(t):
    frac = (t["mastered"] / t["total"]) if t["total"] else 0.0
    icon = CHECK_ICON if t["complete"] else ROUTE_ICON
    href = "session-real.html#study" if t["id"] == ZE else "#topics"
    due_chip = f'<span class="chip-due">{t["due"]} due</span>' if t["due"] else ""
    wait_chip = '<span class="chip-wait">Question waiting</span>' if t["pending"] else ""
    session_word = "session" if t["sessions"] == 1 else "sessions"
    return f'''
    <a class="path-card" href="{href}"
      aria-label="Open {html.escape(t['name'])}, {t['mastered']} of {t['total']} knowledge points complete">
      <div class="path-main">
        <span class="path-icon">{icon}</span>
        <div class="path-text">
          <h3>{html.escape(t["name"])}</h3>
          <p class="path-desc">{html.escape(_cut(t["desc"], 170))}</p>
        </div>
        <div class="path-side">
          {_progress_ring(frac)}
          <time datetime="{datetime.datetime.fromtimestamp(t['updated']).isoformat()}">{_relative(t["updated"])}</time>
        </div>
      </div>
      <div class="path-foot">
        <span>{t["modules"]} modules</span>
        <span>{t["mastered"]}/{t["total"]} knowledge points</span>
        <span>{t["sessions"]} {session_word}</span>
        {due_chip}{wait_chip}
      </div>
    </a>'''


CARDS = "".join(_card(t) for t in topics)

BANNER = ""
if due_total > 0 and first_due:
    btn_href = "session-real.html#review" if first_due["id"] == ZE else "#topics"
    BANNER = f'''
    <section class="review-banner">
      <span class="banner-icon">{SPARKLE_ICON}</span>
      <div class="banner-text">
        <div class="banner-title">{due_total} reviews are due across {len(due_topics)} topics</div>
        <div class="banner-sub">Open their maps for a short review without losing your main route.</div>
      </div>
      <a class="btn-primary banner-btn" href="{btn_href}">Start review: {html.escape(first_due["name"])} {ARROW_ICON}</a>
    </section>'''

page = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepTutor — Mastery Path</title>
<link rel="icon" href="../../web/public/brand/favicon-32x32.png">
__CSS__
</head>
<body data-theme="light">

<header class="thread-head">
  <div class="head-row">
  <a class="brand" href="home.html" aria-label="DeepTutor home"><img src="../../web/public/brand/color-logo.png" alt="DeepTutor"></a>
  <span class="thread-title">Mastery Path <span class="mod">/ __TOTAL__ topics</span></span>
  <nav class="head-actions" aria-label="Workspace">
    <a class="btn-primary" href="#new-topic" style="display:inline-flex;align-items:center;gap:7px;">__PLUS__ New topic</a>
  </nav>
  <button type="button" class="themebtn" id="themeBtn" aria-label="Switch to dark theme"
    aria-pressed="false" title="Dark theme">
    <svg class="ic-moon" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"
      fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"
      stroke-linejoin="round"><path d="M20.5 14.6A8.6 8.6 0 0 1 9.4 3.5a8.7 8.7 0 1 0 11.1 11.1z"/></svg>
    <svg class="ic-sun" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"
      fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"
      stroke-linejoin="round"><circle cx="12" cy="12" r="4.2"/>
      <path d="M12 2.6v2.2M12 19.2v2.2M4.4 4.4l1.6 1.6M18 18l1.6 1.6M2.6 12h2.2M19.2 12h2.2M4.4 19.6l1.6-1.6M18 6l1.6-1.6"/></svg>
  </button>
  </div>
</header>

<main class="atlas">
  <p class="atlas-sub">Work through each topic&rsquo;s knowledge points, then pick up any session where you left off.</p>
  __BANNER__
  __TRACKER__
  <section class="path-grid" id="topics" aria-label="Active learning topics">__CARDS__
  </section>
  <p class="home-foot">Built from your live path store. Rebuild with <code>uv run python render/build_home.py</code>.</p>
</main>

<script>
(function () {
  var KEY = "dt-mockup-theme";
  var btn = document.getElementById("themeBtn");
  function applyTheme(t) {
    document.body.setAttribute("data-theme", t);
    if (btn) {
      btn.setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
      btn.setAttribute("aria-pressed", t === "dark" ? "true" : "false");
      btn.title = t === "dark" ? "Light theme" : "Dark theme";
    }
  }
  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  var systemDark = false;
  try { systemDark = window.matchMedia("(prefers-color-scheme: dark)").matches; } catch (e) {}
  applyTheme(saved || (systemDark ? "dark" : "light"));
  if (btn) btn.addEventListener("click", function () {
    var next = document.body.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem(KEY, next); } catch (e) {}
  });
})();

(function () {
  var dataEl = document.getElementById("trackerDays");
  var pop = document.querySelector(".tracker-pop");
  var card = document.querySelector(".tracker");
  if (!dataEl || !pop || !card) return;
  var DAYS = JSON.parse(dataEl.textContent);

  function goalRow(label, goal, n) {
    var hit = n >= goal;
    var val = hit ? "✓ " + n : n + " / " + goal;
    return '<div class="pop-row' + (hit ? "" : " miss") + '"><span>' + label +
      '</span><span class="pop-val">' + val + "</span></div>";
  }

  function show(iso, anchor) {
    var d = DAYS[iso];
    if (!d) return;
    var pathNames = Object.keys(d.paths);
    var pathsHtml = "";
    if (pathNames.length) {
      pathsHtml = '<div class="pop-paths">You worked on ' + pathNames.length +
        (pathNames.length === 1 ? " path:" : " paths:") + "</div>" +
        pathNames.map(function (name) {
          return '<div class="pop-path"><span>' + name + "</span><b>" +
            d.paths[name] + " answers</b></div>";
        }).join("");
    }
    pop.innerHTML =
      '<span class="pop-date">' + d.label + "</span>" +
      '<div class="pop-count"><strong>' + d.completed + "</strong> knowledge point" +
      (d.completed === 1 ? "" : "s") + " completed · " + d.graded + " answers graded</div>" +
      '<div class="pop-rows">' +
      '<div class="pop-row"><span>Completed</span><span class="pop-val">' + d.completed + '</span></div>' +
      '<div class="pop-row"><span>Reviews completed</span><span class="pop-val">' + (d.reviews || 0) + '</span></div>' +
      '<div class="pop-row"><span>Answers graded</span><span class="pop-val">' + d.graded + '</span></div>' +
      "</div>" + pathsHtml;
    pop.hidden = false;
    var cr = card.getBoundingClientRect();
    var ar = anchor.getBoundingClientRect();
    var left = ar.left - cr.left + ar.width / 2 - pop.offsetWidth / 2;
    left = Math.max(8, Math.min(left, cr.width - pop.offsetWidth - 8));
    var top = ar.top - cr.top - pop.offsetHeight - 10;
    if (top < 8) top = ar.bottom - cr.top + 10;
    pop.style.left = left + "px";
    pop.style.top = top + "px";
  }

  function hide() { pop.hidden = true; }

  document.querySelectorAll("[data-day]").forEach(function (el) {
    el.addEventListener("mouseenter", function () { show(el.getAttribute("data-day"), el); });
    el.addEventListener("focus", function () { show(el.getAttribute("data-day"), el); });
    el.addEventListener("click", function (e) {
      e.stopPropagation();
      show(el.getAttribute("data-day"), el);
    });
  });
  document.addEventListener("mousedown", function (e) {
    if (!pop.hidden && !pop.contains(e.target)) hide();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") hide();
  });
})();

</script>

</body>
</html>
"""

page = (page.replace("__CSS__", "<style>\n" + (HERE / "chat.css").read_text() + "\n"
                               + (HERE / "chat-extra.css").read_text() + "\n"
                               + (HERE / "home-extra.css").read_text() + "\n</style>")
            .replace("__TOTAL__", str(len(topics)))
            .replace("__PLUS__", PLUS_ICON)
            .replace("__BANNER__", BANNER)
            .replace("__TRACKER__", _tracker_html())
            .replace("__CARDS__", CARDS))

out = MOCK / "home.html"
out.write_text(page)
print(f"WROTE {out} {len(page)} topics={len(topics)} due={due_total} across={len(due_topics)}")
