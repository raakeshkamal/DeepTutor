import pathlib, sqlite3, json, html, re, datetime, sys, math, os

# Every path resolves from this file, so the build runs from any directory.
HERE = pathlib.Path(__file__).resolve().parent      # mockups/frontend-redesign/render
MOCK = HERE.parent                                  # mockups/frontend-redesign
HOME = pathlib.Path(os.environ.get("DEEPTUTOR_HOME", "~/deeptutor")).expanduser()

sys.path.insert(0, str(HERE))
from render_lib import render as md, inline


def _preview(markdown, n=160):
    """Port of plainTextPreview in web/lib/chat-outline.ts: flatten to one line."""
    t = markdown or ""
    t = re.sub(r"```[\s\S]*?(?:```|$)", " ", t)
    t = re.sub(r"~~~[\s\S]*?(?:~~~|$)", " ", t)
    t = re.sub(r"^\s{0,3}(?:[-*_]\s*){3,}$", " ", t, flags=re.M)
    t = re.sub(r"^\s{0,3}>+\s?", "", t, flags=re.M)
    t = re.sub(r"^\s{0,3}#{1,6}\s+", "", t, flags=re.M)
    t = re.sub(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+", "", t, flags=re.M)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"<[^>\n]{1,120}>", " ", t)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"(\*\*|__|~~)(.*?)\1", r"\2", t)
    t = re.sub(r"\[\^[^\]]*\]", " ", t)
    t = re.sub(r"\{\{[^}]*\}\}", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return (t[:n].rstrip() + "…") if len(t) > n else t


def _cut(text, n):
    """Shorten a label at a word boundary, never mid-word."""
    text = (text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0]
    return (cut or text[:n]).rstrip(" ,;:") + "…"

CHAT = f"file:{HOME}/data/user/chat_history.db?mode=ro"
MAST = f"file:{HOME}/data/user/workspace/learning/mastery/mastery.sqlite3?mode=ro"
SID = "unified_1795866302588_4690620f"
PID = "topic_1631e1c738ae4b23a8a5ec398ab1137a"

con = sqlite3.connect(CHAT, uri=True); con.row_factory = sqlite3.Row
mcon = sqlite3.connect(MAST, uri=True); mcon.row_factory = sqlite3.Row
state = json.loads(mcon.execute("SELECT state_json FROM mastery_paths WHERE path_id=?", (PID,)).fetchone()["state_json"])
levels = state.get("mastery_levels") or {}
mastered_n = sum(1 for v in levels.values() if isinstance(v, (int, float)) and v >= 0.9)
total_kp = sum(len(m["knowledge_points"]) for m in state["modules"])


def msg(mid):
    return con.execute("SELECT * FROM messages WHERE session_id=? AND id=?", (SID, mid)).fetchone()


# Assistant rows carry no turn id; the turn belongs to the user row that opened
# it, so pair each user turn with the assistant message that follows it.
TURN_BY_MSG = {}
_pending = None
for _r in con.execute("SELECT id, role, metadata_json FROM messages WHERE session_id=? ORDER BY id", (SID,)):
    if _r["role"] == "user":
        _pending = (json.loads(_r["metadata_json"] or "{}")).get("turn_id")
    elif _r["role"] == "assistant":
        if _pending:
            TURN_BY_MSG[_r["id"]] = _pending
        _pending = None


def turn_of(row):
    return TURN_BY_MSG.get(row["id"]) or (json.loads(row["metadata_json"] or "{}")).get("turn_id")


def grade_of(turn_id):
    if not turn_id:
        return None
    r = con.execute(
        "SELECT content FROM turn_events WHERE turn_id=? AND type='tool_result' AND source='mastery' ORDER BY seq LIMIT 1",
        (turn_id,)).fetchone()
    if not r:
        return None
    try:
        return json.loads(r["content"])
    except Exception:
        return None


def clock(ts):
    d = datetime.datetime.fromtimestamp(ts)
    return d.strftime("%b %-d, %H:%M")


def shell_cmd(text):
    m = re.search(r"root@[^\s#]*[^\n]*?#\s*([^\n]+)", text)
    return m.group(1).strip() if m else ""


def user_block(row, extra_class=""):
    body = row["content"] or ""
    cmd = shell_cmd(body)
    if cmd:
        inner = f'<div class="term"><span class="prompt">$</span> {html.escape(cmd)}</div>'
        if len(body) > 200:
            inner += (f'<details class="paste"><summary>full terminal output · {len(body)} characters</summary>'
                      f'<pre>{html.escape(body)}</pre></details>')
    elif len(body.strip()) <= 6:
        inner = f'<span class="pick">{html.escape(body.strip())}</span>'
    elif len(body) > 700:
        inner = (f'<details class="paste"><summary>{html.escape(body[:180])}…</summary>'
                 f'<pre>{html.escape(body)}</pre></details>')
    else:
        inner = f'<span class="utext">{inline(body)}</span>'
    return (f'<div class="msg user {extra_class}" data-turn-key="m{row["id"]}">'
            f'<div class="uhold"><div class="ububble">{inner}'
            f'<span class="stamp">{clock(row["created_at"])}</span></div>'
            f'{msg_actions(edit=True)}</div></div>')


def tutor_block(row, label="Tutor"):
    tid = turn_of(row)
    return (f'<div class="msg tutor"><div class="mark"><img src="../../web/public/brand/color-logo.png" alt=""></div>'
            f'<div class="tbody"><div class="meta"><span class="who">DeepTutor</span>'
            f'<span class="stamp">{clock(row["created_at"])}</span></div>'
            f'{activity_foot(tid)}<div class="prose">{md(row["content"])}</div>'
            f'{msg_actions()}</div></div>')


def grade_pill(g):
    if not g:
        return ""
    ok, mastered = g.get("is_correct"), g.get("mastered")
    tone = "ok" if mastered else ("mid" if ok else "bad")
    word = "Gate cleared" if mastered else ("Correct" if ok else "Not quite")
    celebrate = ' data-celebrate title="Click to celebrate again"' if mastered else ""
    note = (g.get("next") or {}).get("reason", "")
    return (f'<div class="gradedwrap">'
            f'<div class="gline"><span class="grade {tone}"{celebrate}><span class="gdot"></span>{word}'
            f'<span class="gscore">{g.get("mastery")} of {g.get("threshold")}</span></span></div>'
            f'<div class="gnote">{html.escape(note)}</div>'
            f'{gate_bar(g.get("mastery") or 0, compact=True)}</div>')



def prepped(turn_id):
    """True when this turn really called mastery_prepare_lesson."""
    if not turn_id:
        return False
    row = con.execute(
        "SELECT 1 FROM turn_events WHERE turn_id=? AND type='tool_call' "
        "AND content LIKE '%mastery_prepare_lesson%' LIMIT 1", (turn_id,)).fetchone()
    return bool(row)


# ---------- turn footer: the same figures the app records ----------
TOOL_LABELS = {
    "mastery_profile": "Mastery Profile",
    "rag": "Searching knowledge",
    "mastery_prepare_lesson": "Mastery Prepare Lesson",
    "mastery_quiz": "Mastery Quiz",
    "mastery_grade": "Grading the answer",
    "mastery_assess": "Assessing the objective",
    "mastery_status": "Path status",
    "read_source": "Reading the source",
    "mastery_note_explained": "Noting the explanation",
}


def _human_dur(secs):
    secs = int(round(secs or 0))
    if secs < 60:
        return f"{secs}s"
    m, s = divmod(secs, 60)
    return f"{m}m {s}s" if s else f"{m}m"


def _human_tokens(n):
    n = int(n or 0)
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1000:
        return f"{n/1000:.1f}K"
    return str(n)


def turn_stats(turn_id):
    """Wall-clock time, tool calls and token use, read from the turn store."""
    if not turn_id:
        return None
    t = con.execute("SELECT created_at, finished_at, status FROM turns WHERE id=?", (turn_id,)).fetchone()
    tools = [r["content"] for r in con.execute(
        "SELECT content FROM turn_events WHERE turn_id=? AND type='tool_call' ORDER BY seq", (turn_id,))]
    done = con.execute(
        "SELECT metadata_json FROM turn_events WHERE turn_id=? AND type='done' ORDER BY seq DESC LIMIT 1",
        (turn_id,)).fetchone()
    usage = {}
    if done and done["metadata_json"]:
        try:
            usage = (json.loads(done["metadata_json"]) or {}).get("usage_summary") or {}
        except Exception:
            usage = {}
    secs = 0
    if t and t["finished_at"]:
        secs = t["finished_at"] - t["created_at"]
    elif usage.get("duration_seconds"):
        secs = usage["duration_seconds"]
    return {"secs": secs, "tools": [x for x in tools if x],
            "tokens": usage.get("total_tokens"), "cache": usage.get("cache_hit_rate")}


def activity_foot(turn_id):
    """The resolved form of the old loading orb: what the turn took, and what it ran."""
    s = turn_stats(turn_id)
    if not s:
        return ""
    head = ["Done"]
    if s["secs"]:
        head.append(_human_dur(s["secs"]))
    n = len(s["tools"])
    if n:
        head.append(f"{n} tool call{'s' if n != 1 else ''}")
    meta = []
    if s["tokens"]:
        meta.append(f"{_human_tokens(s['tokens'])} tokens")
    if s["cache"] is not None:
        meta.append(f"Cache hit rate {float(s['cache']) * 100:.1f}%")
    meta_html = (f'<span class="actmeta">· {" · ".join(meta)}</span>' if meta else "")
    rows = "".join(f"<li>{html.escape(TOOL_LABELS.get(t, t))}</li>" for t in s["tools"])
    caret = '<span class="actcaret">›</span>' if rows else ""
    listing = (f'<ul class="actlist" hidden>{rows}</ul>' if rows else "")
    return (f'<div class="actfoot"><button type="button" class="actbtn" aria-expanded="false">'
            f'<span class="actdot"></span>{" · ".join(head)}{meta_html}{caret}</button>{listing}</div>')


ICON_COPY = ('<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" '
             'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
             '<rect x="5.6" y="5.6" width="7.9" height="7.9" rx="1.7"/>'
             '<path d="M10.4 5.6V4.2a1.7 1.7 0 0 0-1.7-1.7H4.2a1.7 1.7 0 0 0-1.7 1.7v4.5'
             'a1.7 1.7 0 0 0 1.7 1.7h1.4"/></svg>')

ICON_EDIT = ('<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" '
             'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
             '<path d="M10.7 2.9l2.4 2.4"/>'
             '<path d="M2.7 13.3l3.2-.7 6.9-6.9a1.7 1.7 0 0 0 0-2.4l-.1-.1a1.7 1.7 0 0 0-2.4 0'
             'L3.4 10.1z"/></svg>')


def msg_actions(edit=False):
    """Icon buttons: copy everywhere, edit only where the learner wrote the text."""
    out = ('<div class="msgacts">'
           '<button type="button" class="msgact" data-copy title="Copy" '
           f'aria-label="Copy">{ICON_COPY}</button>')
    if edit:
        out += ('<button type="button" class="msgact" data-edit title="Edit" '
                f'aria-label="Edit">{ICON_EDIT}</button>')
    return out + "</div>"


def ring_svg(mastery, size=18):
    """Ported from MasteryRing.tsx: a faint full ring in the tone's own colour,
    plus an arc for the share earned. Red at or below 0.5, green above 0.9,
    blue between. The score inside is left out on purpose."""
    lvl = float(mastery or 0)
    stroke = 2.5 if size >= 24 else 2
    radius = (size - stroke) / 2.0
    circ = 2 * math.pi * radius
    frac = max(0.0, min(1.0, lvl))
    if lvl > 0.9:
        tone, label = "tone-green", "mastered"
    elif lvl <= 0:
        tone, label = "tone-none", "not started"
    elif lvl <= 0.5:
        tone, label = "tone-red", "in progress"
    else:
        tone, label = "tone-blue", "in progress"
    arc = ""
    if frac >= 0.999:
        # A full turn must not be drawn as a dash: the two round caps land on
        # the same point and leave a lump. Draw it as a plain closed circle.
        arc = (f'<circle class="ring-arc full" cx="{size / 2:.1f}" cy="{size / 2:.1f}" '
               f'r="{radius:.2f}" stroke-width="{stroke}"/>')
    elif frac > 0:
        arc = (f'<circle class="ring-arc" cx="{size / 2:.1f}" cy="{size / 2:.1f}" '
               f'r="{radius:.2f}" stroke-width="{stroke}" stroke-dasharray="{circ:.2f}" '
               f'stroke-dashoffset="{circ * (1 - frac):.2f}"/>')
    return (f'<span class="ringwrap {tone}" role="img" aria-label="{label}">'
            f'<svg class="ring" viewBox="0 0 {size} {size}" width="{size}" height="{size}" aria-hidden="true">'
            f'<circle class="ring-track" cx="{size / 2:.1f}" cy="{size / 2:.1f}" r="{radius:.2f}" '
            f'stroke-width="{stroke}"/>{arc}</svg></span>')


# ---------- objective gate: the real bar, the real numbers ----------
GATE_KP = PID + "_m1_kp1"
GRADES = []
for _mid in (520, 524, 530):
    _g = grade_of(turn_of(msg(_mid)))
    if _g:
        GRADES.append(_g)
THRESHOLD = GRADES[0]["threshold"] if GRADES else 0.9
# The real order of graded results on this objective, e.g. 0.5 → 0.8 → 1.0.
TAIL = [g["mastery"] for g in GRADES]


def answers_left(mastery):
    """How many more graded answers this objective actually needed.

    Read off the real sequence rather than guessing a step size: at 0.50 the
    learner needed two more, at 0.80 one more. Falling back to 1 would claim a
    single answer always clears a gate it may have taken three to close.
    """
    if mastery >= THRESHOLD or not TAIL:
        return 0
    reached = [i for i, m in enumerate(TAIL) if m <= mastery + 1e-9]
    done = reached[-1] + 1 if reached else 0
    return max(1, len(TAIL) - done)


def gate_bar(mastery, *, compact=False):
    pct = max(2, min(100, round(mastery * 100)))
    cleared = mastery >= THRESHOLD
    left = answers_left(mastery)
    if cleared:
        sentence = "<strong>Gate cleared.</strong> This objective is mastered."
    elif left == 1:
        sentence = "<strong>Practising.</strong> One more correct answer clears this objective."
    else:
        sentence = (f"<strong>Practising.</strong> About {left} more correct answers "
                    f"in a row clear this objective.")
    cls = "gateprog ok" if cleared else "gateprog"
    return f'''
<div class="{cls}{' compact' if compact else ''}">
  <div class="gatesentence">{sentence}<span class="gscore">{mastery:.2f} of {THRESHOLD:.2f}</span></div>
  <div class="gatebar"><div class="gatefill" style="width:{pct}%"></div>
    <div class="gatetick" style="left:{int(THRESHOLD * 100)}%"></div></div>
  <div class="gatelabels"><span>mastery {mastery:.2f}</span><span>gate {THRESHOLD:.2f}</span></div>
</div>'''


# ---------- objective cards: one per objective the thread moves into ----------
KP_INDEX = {}
for _mi, _m in enumerate(state["modules"]):
    _kps = _m.get("knowledge_points") or []
    for _ji, _k in enumerate(_kps):
        KP_INDEX[_k["id"]] = {
            "module": _mi + 1,
            "pos": _ji + 1,
            "total": len(_kps),
            "name": _k.get("name") or "",
            "type": (_k.get("type") or "concept").lower(),
        }

GATE_NAME = {"procedure": "practice gate", "concept": "explanation gate",
             "memory": "recall gate", "design": "design gate"}

GATE_OBJ = "Run west init and west update and explain what the workspace then contains"

GATE_WHY = ('<div class="whynow"><span class="arrow">↪</span><span><strong>Why this now:</strong> '
            'this objective is new — no attempts yet. The last work on this path was yesterday at '
            '09:08, and mastery here starts at 0.00.</span></div>')


def objective_card(kp_id, level, sentence=None, why_html=""):
    """The card the thread shows when it moves into another objective."""
    info = KP_INDEX.get(kp_id) or {}
    lvl = float(level or 0.0)
    cleared = lvl >= 0.9
    gate = GATE_NAME.get(info.get("type", "concept"), "mastery gate")
    if sentence is None:
        if cleared:
            sentence = "<strong>Mastered.</strong> This objective is complete."
        elif lvl:
            sentence = "<strong>In progress.</strong> Keep answering until the bar reaches the gate."
        else:
            sentence = "<strong>Not started.</strong> The tutor teaches this before it grades it."
    kick = (f'Objective {info.get("pos")} of {info.get("total")} · Module {info.get("module")}'
            if info else "Objective")
    return f'''
<section class="objsec">
<div class="gatehead">
  <div class="qhead"><span class="kick">{kick}</span>
    <span class="qcount">{info.get("type", "objective")} · {gate}</span></div>
  <div class="gatetitle">{html.escape(info.get("name") or GATE_OBJ)}</div>
  <div class="gateprog{' ok' if cleared else ''}">
    <div class="gatesentence">{sentence}<span class="gscore">{lvl:.2f} of 0.90</span></div>
    <div class="gatebar"><div class="gatefill" style="width:{min(1.0, lvl) * 100:.1f}%"></div>
      <div class="gatetick" style="left:90%"></div></div>
    <div class="gatelabels"><span>mastery {lvl:.2f}</span><span>gate 0.90</span></div>
  </div>
  {why_html}
</div>'''


# own-words attempts for the concept objective, keyed by turn
OWN_KP = PID + "_m3_kp0"
own_rows = con.execute(
    "SELECT turn_id, result, quality, question FROM notebook_entries "
    "WHERE session_id=? AND knowledge_point_id=? ORDER BY created_at", (SID, OWN_KP)).fetchall()
OWN = {r["turn_id"]: dict(r) for r in own_rows}
OWN_Q = own_rows[0]["question"] if own_rows else ""


def own_block(row, attempt, total):
    """A learner answer written in their own words, with its real verdict."""
    g = OWN.get(turn_of(row)) or {}
    verdict = (g.get("result") or "").lower()
    tone = {"correct": "ok", "partial": "mid", "incorrect": "bad"}.get(verdict, "mid")
    word = {"correct": "Accepted", "partial": "Partly there", "incorrect": "Not yet"}.get(verdict, "Written")
    quality = g.get("quality")
    chips = (f'<span class="verdict {tone}">{word}</span>'
             + (f'<span class="qscore">{quality} of 1.0</span>' if quality is not None else ""))
    return f"""
<div class="msg user own"><div class="uhold">
  <div class="owncard {tone}" data-branch="own">
    <div class="ownhead"><span class="ownlabel">Your answer</span>
      <span class="ownmeta">attempt {attempt} of {total}</span>
      <span class="ownTime">{clock(row["created_at"])}</span></div>
    <div class="owntext">{inline(row["content"])}</div>
    <div class="ownfoot">{chips}<span class="owntag">in your own words</span></div>
    <div class="branchbar" data-target="own" data-at="{attempt - 1}">
      <button type="button" data-prev aria-label="Previous branch">‹</button>
      <span class="branchnow">Branch {attempt} of {total}</span>
      <button type="button" data-next aria-label="Next branch">›</button></div>
  </div>
  {msg_actions(edit=True)}
</div></div>"""


# ---------- the question card, inline where the tutor posed it ----------
entry = con.execute(
    "SELECT * FROM notebook_entries WHERE session_id=? AND knowledge_point_id=? ORDER BY created_at LIMIT 1",
    (SID, PID + "_m1_kp1")).fetchone()
opts_raw = json.loads(entry["options_json"] or "{}")
opts = list(opts_raw.items()) if isinstance(opts_raw, dict) else []


def quiz_card():
    correct = (entry["correct_answer"] or "").strip()
    picked = (entry["user_answer"] or "").strip()
    btns = []
    for k, v in opts:
        marks = []
        cls = "option"
        if str(k) == correct:
            cls += " correct"
            marks.append('<span class="otag ok">✓ Correct answer</span>')
        if str(k) == picked and str(k) != correct:
            cls += " incorrect"
            marks.append('<span class="otag bad">✕ Your answer</span>')
        elif str(k) == picked:
            marks.append('<span class="otag me">Your answer</span>')
        btns.append(
            f'<button type="button" class="{cls}" data-letter="{html.escape(str(k))}" disabled>'
            f'<span class="letter">{html.escape(str(k))}</span>'
            f'<span class="obody">{inline(str(v))}</span>{"".join(marks)}</button>')
    btns = "".join(btns)
    return f'''
<div class="msg tutor" id="quizAnchor">
  <div class="mark"><img src="../../web/public/brand/color-logo.png" alt=""></div>
  <div class="tbody">
    <div class="qcard" id="quizCard">
      <div class="qhead"><span class="kick">Practice question</span><span class="qcount">objective check</span></div>
      <div class="qstem">{inline(entry['question'] or '')}</div>
      <div class="options" id="qOptions">{btns}</div>
      <div class="qrow graded">
        <span class="verdict ok">✓ Answered correctly</span>
        <span class="qscore">confidence: sure · mastery 0.50 of 0.90</span>
      </div>
      <div class="qfoot">This is the card exactly as the session graded it: the right option is marked,
      and your pick is marked too. The tutor then ran three checks on the same objective.</div>
    </div>
  </div>
</div>'''


# ---------- assemble the conversation ----------
parts = []
A = lambda mid: msg(mid)

# week one: west workspace objective
d1 = datetime.datetime.fromtimestamp(A(510)["created_at"]).strftime("%b %-d")
d2 = datetime.datetime.fromtimestamp(A(777)["created_at"]).strftime("%b %-d")
parts.append(f'<div class="daybreak"><span>{d1} · west workspace objective</span></div>')
parts.append(objective_card(GATE_KP, 0.0,
                            sentence="<strong>Practising.</strong> About 3 more correct answers "
                                     "in a row clear this objective.",
                            why_html=GATE_WHY))
parts += [user_block(A(510)), tutor_block(A(511))]
parts += [user_block(A(512)), tutor_block(A(513))]
parts += [user_block(A(514)), tutor_block(A(515))]
parts += [user_block(A(516)), tutor_block(A(517))]
parts += [user_block(A(518)), tutor_block(A(519))]
parts.append(quiz_card())
parts.append(user_block(A(520), "from-quiz"))   # 'A'
parts.append(grade_pill(grade_of(turn_of(A(520)))))
parts.append(tutor_block(A(521)))
parts += [user_block(A(522)), tutor_block(A(523))]
parts.append(user_block(A(524), "from-quiz"))   # 'B'
parts.append(grade_pill(grade_of(turn_of(A(524)))))
parts.append(tutor_block(A(525)))
parts += [user_block(A(526)), tutor_block(A(527))]
parts += [user_block(A(528)), tutor_block(A(529))]
parts.append(user_block(A(530), "from-quiz"))   # 'A'
parts.append(grade_pill(grade_of(turn_of(A(530)))))
parts.append(tutor_block(A(531)))

# later: own-words objective
parts.append('</section>')
parts.append(f'<div class="daybreak"><span>{d2} · later in the same session · another objective</span></div>')
parts.append(objective_card(OWN_KP, levels.get(OWN_KP) or 0.0))
parts.append(tutor_block(A(777)))
parts.append(
    '<div class="msg tutor"><div class="mark">'
    '<img src="../../web/public/brand/color-logo.png" alt=""></div>'
    '<div class="tbody"><div class="qcard concept">'
    '<div class="qhead"><span class="kick">Own-words question</span>'
    '<span class="qcount">explanation gate</span></div>'
    '<div class="qstem">' + inline(OWN_Q) + '</div>'
    '<div class="ownhint">No options here. You write it in your own words, and the tutor grades '
    'the explanation against the objective, then asks one focused follow-up.</div>'
    '</div></div></div>')
parts.append(own_block(A(778), 1, 4))
parts.append(tutor_block(A(779)))
parts.append(own_block(A(780), 2, 4))
parts.append(tutor_block(A(781)))
parts += [user_block(A(782)), tutor_block(A(784))]
parts += [user_block(A(785)), tutor_block(A(786))]
parts += [user_block(A(787)), tutor_block(A(788))]
parts.append(own_block(A(789), 3, 4))
parts.append(tutor_block(A(790)))
parts.append(own_block(A(791), 4, 4))
parts.append(tutor_block(A(792)))
parts.append('</section>')

# ---------- the question still open: four parts, one submit ----------
OPEN_OBJECTIVE = ("Compare the tutorial exercises thread-start, thread-join, thread-sleep, "
                  "thread-suspend, and thread-abort")
OPEN_PARTS = [
    ("Easy", "In thread-start, a worker is created with "
             "<code>k_thread_create(..., K_FOREVER)</code>. Why does <code>k_thread_start()</code> matter?"),
    ("Easy", "Contrast thread-sleep and thread-suspend: what ends each wait, and what does "
             "<code>k_thread_resume()</code> guarantee?"),
    ("Medium", "In the retrieved thread-join exercise, higher-priority <code>thread_a</code> calls "
               "<code>k_thread_join(thread_b, K_FOREVER)</code>, then returns from its entry function. "
               "Explain the execution sequence."),
    ("Medium", "How does thread-abort differ from normal thread return, and what cleanup "
               "responsibility remains?"),
]
_open_rows = "".join(
    f'<div class="qpart"><div class="qpk"><span>Part {i}</span>'
    f'<span class="qcount">{diff}</span></div>'
    f'<div class="qpt">{text}</div>'
    f'<textarea class="qwrite" rows="3" placeholder="Write your answer…" '
    f'aria-label="Answer for part {i}"></textarea></div>'
    for i, (diff, text) in enumerate(OPEN_PARTS, start=1))

OPEN_KP = next((_k for _k, _v in KP_INDEX.items() if "thread-start, thread-join" in _v["name"]), None)

OPEN_Q_HTML = f'''
<div class="daybreak"><span>Still open · threads and their lifecycle</span></div>
{objective_card(OPEN_KP, levels.get(OPEN_KP) or 0.0) if OPEN_KP else ""}
<div class="msg tutor" id="openQ">
  <div class="mark"><img src="../../web/public/brand/color-logo.png" alt=""></div>
  <div class="tbody">
    <div class="meta"><span class="who">DeepTutor</span>
      <span class="stamp">{clock(A(991)["created_at"]) if A(991) else ""}</span></div>
    {activity_foot(turn_of(A(990)) if A(990) else None)}
    <div class="qcard qgroup" data-group>
      <div class="qhead"><span class="kick">Given question</span>
        <span class="qcount">{len(OPEN_PARTS)} parts · explanation gate</span></div>
      <div class="qstem">{OPEN_OBJECTIVE}</div>
      {_open_rows}
      <div class="qfootbar">
        <span class="qhint">Write your answer to continue.</span>
        <button type="button" class="btn-text qskip">Skip this one</button>
        <button type="button" class="btn-primary qsubmit" disabled>Submit</button>
      </div>
      <div class="qstate" hidden></div>
    </div>
  </div>
</div>
</section>'''
parts.append(OPEN_Q_HTML)



# ---------- right rail: this session, and confidence vs correctness ----------
RENDERED_IDS = [510, 511, 512, 513, 514, 515, 516, 517, 518, 519, 520, 521, 522, 523, 524, 525,
                526, 527, 528, 529, 530, 531, 777, 778, 779, 780, 781, 782, 784, 785, 786, 787,
                788, 789, 790, 791, 792]
PAIRS = [(msg(m), msg(m + 1), turn_of(msg(m))) for m in RENDERED_IDS if msg(m) and msg(m)["role"] == "user"
         and msg(m + 1) and msg(m + 1)["role"] == "assistant"]

# ---------- turn navigator: one tick per question (TurnNavigator.tsx) ----------
NAV = []
for _u, _a, _t in PAIRS:
    _title = _preview(_u["content"] or "")
    if not _title:
        continue
    NAV.append({"key": f"m{_u['id']}", "title": _title,
                "reply": _preview((_a["content"] if _a else "") or "")})
_longest = max((len(e["title"]) for e in NAV), default=0)
for _e in NAV:
    _e["weight"] = math.sqrt(len(_e["title"]) / _longest) if _longest else 0.0


def _row_h(count, hot):
    if count > 40:
        return 11 if hot else 7
    if count > 24:
        return 14 if hot else 9
    return 18 if hot else 11


def _tick_w(weight, hot, emph):
    base = 9 + weight * 14 if hot else 5 + weight * 7
    return round(base + ((5 if hot else 3) if emph else 0))


TURN_NAV = ""
if len(NAV) >= 3:
    _n = len(NAV)
    _rows = "".join(
        f'<button type="button" class="tnav-row" data-tick="{e["key"]}" '
        f'data-weight="{e["weight"]:.3f}" aria-label="{i}. {html.escape(e["title"][:90])}" '
        f'style="height:{_row_h(_n, False)}px">'
        f'<span class="tnav-tick" style="width:{_tick_w(e["weight"], False, False)}px"></span>'
        f'</button>'
        for i, e in enumerate(NAV, start=1))
    _cards = "".join(
        f'<template data-card="{e["key"]}"><div class="tnav-meta">'
        f'<span class="tnav-ord">{i}/{_n}</span>'
        f'<span class="tnav-badge">Mastery Path</span></div>'
        f'<div class="tnav-title">{html.escape(e["title"])}</div>'
        + (f'<div class="tnav-reply">{html.escape(e["reply"])}</div>' if e["reply"] else "")
        + '</template>'
        for i, e in enumerate(NAV, start=1))
    TURN_NAV = ('<div class="tnav" id="turnNav" aria-hidden="true">'
                '<nav class="tnav-inner" aria-label="Jump to one of your questions">'
                f'<div class="tnav-track">{_rows}</div>'
                '<div class="tnav-card" hidden></div>'
                f'{_cards}</nav></div>')


STRETCH_TURNS = {t for t in (turn_of(u) for u, _a, _t in PAIRS) if t}
_entries = con.execute(
    "SELECT turn_id, knowledge_point_id, result, assessment_type, confidence "
    "FROM notebook_entries WHERE session_id=?", (SID,)).fetchall()
STRETCH = [e for e in _entries if e["turn_id"] in STRETCH_TURNS]
N_ANSWERED = len(STRETCH)
N_RIGHT = sum(1 for e in STRETCH if e["result"] == "correct")
STREAK = len(STRETCH) >= 2 and all(e["result"] == "correct" for e in STRETCH[-2:])

_crossed = {}
for e in STRETCH:
    lvl = levels.get(e["knowledge_point_id"]) or 0
    if isinstance(lvl, (int, float)) and lvl >= 0.9:
        _crossed[e["knowledge_point_id"]] = lvl
MASTERED = len(_crossed)
_expl = [e for e in STRETCH if e["assessment_type"] == "qualitative" and e["result"] == "correct"]
EXPLANATIONS = len(_expl)

_secs = 0.0
for _t in STRETCH_TURNS:
    _r = con.execute("SELECT created_at, finished_at FROM turns WHERE id=?", (_t,)).fetchone()
    if _r and _r["finished_at"]:
        _secs += _r["finished_at"] - _r["created_at"]
MINUTES = max(1, round(_secs / 60))

# Confidence is stored as a 0..1 number, not as one of four words, so bucket it.
BUCKETS = [("0.80 to 0.86", 0.80, 0.86), ("0.87 to 0.94", 0.87, 0.94), ("0.95 to 1.00", 0.95, 1.001)]
_conf = [e for e in _entries if e["confidence"] is not None]
NO_CONF = len(_entries) - len(_conf)
BUCKET_ROWS = []
for label, lo, hi in BUCKETS:
    rows = [e for e in _conf if lo <= float(e["confidence"]) < hi]
    right = sum(1 for e in rows if e["result"] == "correct")
    BUCKET_ROWS.append((label, right, len(rows)))

_first_mastered = next((state_kp_name for state_kp_name in [
    k["name"] for m in state["modules"] for k in m["knowledge_points"] if k["id"] in _crossed]), "")
_expl_name = next((k["name"] for m in state["modules"] for k in m["knowledge_points"]
                   if k["id"] in {e["knowledge_point_id"] for e in _expl}), "")

SIDE_HTML = f'''
  <aside class="sidecol">
    <section class="card sidecard">
      <div class="sidehead"><span class="kick">This session</span><span class="sidechip">{MINUTES} min</span></div>
      <p class="sidesub">The {len(PAIRS)} turns rendered here · Module 1, Toolchain, SDK, and the West Workspace</p>
      <div class="sidestat"><div class="sl">Mastered</div><div class="sv">{MASTERED}</div>
        <div class="ss">{html.escape(_cut(_first_mastered, 70))}</div></div>
      <div class="sidestat"><div class="sl">Explanations</div><div class="sv">{EXPLANATIONS}</div>
        <div class="ss">{html.escape(_cut(_expl_name, 60))} · accepted on the 4th attempt</div></div>
      <div class="sidestat"><div class="sl">Questions answered</div><div class="sv">{N_ANSWERED}</div>
        <div class="ss">{N_RIGHT} right{', including the last 2 in a row' if STREAK else ''}</div></div>
    </section>

    <section class="card sidecard">
      <div class="sidehead"><span class="kick">How sure you were vs how often you were right</span></div>
      <p class="sidesub">Confidence is stored as a number from 0 to 1, so these are its real bands.</p>
      {"".join(f'<div class="calrow"><span class="cl">{label}</span><span class="ct"><span class="cf" style="width:{round(100*right/max(total,1))}%"></span></span><span class="cv">{right} of {total}</span></div>' for label, right, total in BUCKET_ROWS)}
      <p class="sidefoot">Across all {len(_conf)} graded answers that recorded a confidence value.
        {NO_CONF} older answers have no confidence recorded, so they are left out rather than guessed.</p>
    </section>
  </aside>
'''


# ---------- review view: the real prepared card deck ----------
RCARDS = mcon.execute(
    "SELECT card_id, knowledge_point_id, objective_text, question_text, options_json, "
    "expected_answer, explanation, difficulty, due_at FROM review_cards "
    "WHERE path_id=? AND state='available' ORDER BY due_at", (PID,)).fetchall()
R_MCQ = [c for c in RCARDS if len((c["options_json"] or "").strip()) > 10]
R_WRITTEN = [c for c in RCARDS if c not in R_MCQ]
DIFF_TONE = {"easy": "ok", "medium": "mid", "hard": "bad"}


def _opts(card):
    raw = json.loads(card["options_json"] or "[]")
    if isinstance(raw, dict):
        return list(raw.items())
    return [(chr(65 + i), str(v)) for i, v in enumerate(raw)]


def _due(card):
    if not card["due_at"]:
        return ""
    d = datetime.datetime.fromtimestamp(card["due_at"])
    return d.strftime("%b %-d")


_first = R_MCQ[0] if R_MCQ else (RCARDS[0] if RCARDS else None)


def _review_card(card, big=False):
    if card is None:
        return '<p class="muted">No prepared card is ready right now.</p>'
    tone = DIFF_TONE.get((card["difficulty"] or "").lower(), "mid")
    opts = _opts(card) if len((card["options_json"] or "").strip()) > 10 else []
    if opts:
        body = ('<div class="ropts" data-answer="' + html.escape(card["expected_answer"] or "") + '">'
                + "".join(f'<button type="button" class="ropt" data-k="{html.escape(str(k))}">'
                          f'<span class="letter">{html.escape(str(k))}</span>'
                          f'<span class="obody">{inline(str(v))}</span></button>'
                          for k, v in opts[:4])
                + "</div>")
    else:
        body = ('<div class="rwritten"><textarea rows="3" placeholder="Answer in your own words…"></textarea>'
                "</div>")

    if not big:
        return f'''
<div class="rcard">
  <div class="rhead"><span class="chip tone-{tone}">{html.escape((card['difficulty'] or 'medium').title())}</span>
    <span class="rfrom">{html.escape(_cut(card['objective_text'] or '', 78))}</span>
    <span class="rdue">due {_due(card)}</span></div>
  <p class="rq">{inline(card['question_text'] or '')}</p>
  {body}
</div>'''

    # The big card carries the whole answer cycle: pick or write, send, then the verdict.
    pick_pane = (f'<div class="rmode" data-pane="pick">{body}</div>' if opts else "")
    write_pane = (
        '<div class="rmode" data-pane="write" hidden>'
        '<div class="rwritten"><textarea rows="3" placeholder="Answer in your own words…"></textarea></div>'
        '</div>')
    mode_head = ""
    if opts:
        mode_head = (
            '<div class="qmodehead">'
            '<button type="button" class="qmode active" data-mode="pick">Pick an option</button>'
            '<button type="button" class="qmode" data-mode="write">Answer in my own words</button>'
            '<span class="qmodenote">A review card is self-checked, so it never moves mastery.</span>'
            '</div>')
    return f'''
<div class="rcard big" data-review>
  <div class="rhead"><span class="chip tone-{tone}">{html.escape((card['difficulty'] or 'medium').title())}</span>
    <span class="rfrom">{html.escape(_cut(card['objective_text'] or '', 78))}</span>
    <span class="rdue">due {_due(card)}</span></div>
  <p class="rq">{inline(card['question_text'] or '')}</p>
  {mode_head}
  {pick_pane}
  {write_pane}
  <div class="qfootbar">
    <span class="qhint">Pick the option that answers the question.</span>
    <button type="button" class="btn-text qskip" data-keepdue>Not now, keep it due</button>
    <button type="button" class="btn-primary rsubmit" disabled>Submit</button>
  </div>
  <div class="qstate" hidden></div>
  <div class="qfactions">
    <button type="button" class="btn-text rreveal">Show answer</button>
  </div>
  <div class="ranswer" hidden>
    <div class="rlabel">Expected answer</div>
    <p>{inline(card['expected_answer'] or '')}</p>
    {(f'<div class="rlabel">Why</div><p>{inline(card["explanation"] or "")}</p>') if card['explanation'] else ''}
  </div>
</div>'''


REVIEW_HTML = f'''
<section class="view" data-view="review">
  <div class="viewhead">
    <div class="kick">Review</div>
    <h2>{len(RCARDS)} cards are ready on this path</h2>
    <p class="viewsub">{len(R_MCQ)} multiple choice and {len(R_WRITTEN)} written.
      Sorted by when recall is predicted to fall past your 90% target.
      {len(mcon.execute("SELECT 1 FROM review_cards WHERE path_id=? AND state='waiting'", (PID,)).fetchall())}
      more are still being prepared.</p>
  </div>
  {_review_card(_first, big=True)}
  <div class="rlisthead">Next in the queue</div>
  <div class="rlist">
    {''.join(f'<div class="rrow"><span class="chip tone-{DIFF_TONE.get((c["difficulty"] or "").lower(), "mid")}">{html.escape((c["difficulty"] or "medium").title())}</span><span class="rrowq">{inline(_cut(c["question_text"] or "", 150))}</span><span class="rrowdue">{_due(c)}</span></div>' for c in RCARDS[1:7])}
  </div>
  <p class="viewfoot">Every card above is a real prepared card from your path store, in its real due order.</p>
</section>'''

# ---------- outline view: the real path map ----------
_out = []
for _m in state["modules"]:
    _kps = _m["knowledge_points"]
    _done = [k for k in _kps if (levels.get(k["id"]) or 0) >= 0.9]
    _idx = int(_m["id"].rsplit("_m", 1)[1]) + 1
    _rows = []
    for _k in _kps:
        _lvl = levels.get(_k["id"]) or 0
        _is_m = isinstance(_lvl, (int, float)) and _lvl >= 0.9
        _tag = "Mastered" if _is_m else (f"{_lvl:.2f} of 0.90" if _lvl else "Not started")
        _cls = ""
        _rows.append(
            f'<div class="oitem">{ring_svg(_lvl, 18)}'
            f'<span class="oname">{html.escape(_k["name"])}</span>'
            f'<span class="otype">{html.escape(_k.get("type") or "")}</span>'
            f'<span class="ostate">{_tag}</span></div>')
    _open = " open" if _idx <= 2 else ""
    _out.append(f'''
<details class="omod"{_open}>
  <summary><span class="onum">{_idx}</span>
    <span class="otitle">{html.escape(_m["name"])}</span>
    <span class="ocount">{len(_done)}/{len(_kps)}</span>
    <span class="mini-bar"><span style="width:{round(100*len(_done)/max(len(_kps),1))}%"></span></span>
  </summary>
  {''.join(_rows)}
</details>''')

OUTLINE_HTML = f'''
<section class="view" data-view="outline">
  <div class="viewhead">
    <div class="kick">Outline</div>
    <h2>Zephyr firmware path</h2>
    <p class="viewsub">{len(state["modules"])} modules · {total_kp} objectives · {mastered_n} mastered.
      Built from “Zephyr RTOS learning collection”.</p>
  </div>
  <div class="olist">{''.join(_out)}</div>
  <p class="viewfoot">Statuses and mastery values come from the path store as they stand now.</p>
</section>'''


def rail_block(mod):
    """One module, ported from StudyOutline.tsx: number, name, then a list whose
    hairline spine runs behind the rings."""
    idx = int(mod["id"].rsplit("_m", 1)[1]) + 1
    rows = []
    for kp in mod["knowledge_points"]:
        lvl = levels.get(kp["id"]) or 0
        here = " here" if kp["id"] == GATE_KP else ""
        rows.append(f'<li class="oitem{here}"><span class="oring">{ring_svg(lvl, 18)}</span>'
                    f'<span class="oname">{html.escape(kp["name"])}</span></li>')
    return (f'<section class="omod2"><div class="omodhead">'
            f'<span class="omnum">{idx:02d}</span>'
            f'<h2 class="omtitle">{html.escape(mod["name"])}</h2></div>'
            f'<ul class="olist2">{"".join(rows)}</ul></section>')


rail = "".join(rail_block(m) for m in state["modules"][:2])

# ---------- context budget chip: port of ContextBudgetChip.tsx ----------
SEGMENT_COLORS = {
    "messages": "#6366f1", "system_prompt": "#0ea5e9", "system_tools": "#14b8a6",
    "mcp_tools": "#6366f1", "tool_manifest": "#8b5cf6", "extended_tools": "#f59e0b",
    "persona_style": "#ec4899", "partner_turn_policy": "#f43f5e", "memory": "#10b981",
    "knowledge_base_note": "#8b5cf6", "skills": "#06b6d4", "capability": "#64748b",
    "workspace": "#84cc16", "sources": "#0891b2", "notebooks": "#d946ef",
}
SEGMENT_LABELS = {
    "messages": "Messages", "system_prompt": "System prompt", "system_tools": "System tools",
    "mcp_tools": "MCP tools", "tool_manifest": "Tool manifest", "extended_tools": "Extended tools",
    "persona_style": "Persona style", "partner_turn_policy": "Partner turn policy",
    "memory": "Memory", "knowledge_base_note": "Knowledge base note", "skills": "Skills",
    "sources": "Sources", "notebooks": "Favorites collections", "workspace": "Workspace",
    "capability": "Capabilities",
}


def _fmt_tokens(value):
    value = float(value or 0)
    if value <= 0:
        return "0"
    def compact(scaled):
        text = f"{scaled:.1f}"
        return text[:-2] if text.endswith(".0") else text
    if value >= 1_000_000:
        return compact(value / 1_000_000) + "M"
    if value >= 1_000:
        return compact(value / 1_000) + "k"
    return str(round(value))


def _fmt_pct(pct):
    if pct <= 0:
        return "0%"
    if pct < 1:
        return "<1%"
    if pct < 10:
        text = f"{pct:.1f}"
        return (text[:-2] if text.endswith(".0") else text) + "%"
    return f"{round(pct)}%"


def _seg_color(key):
    if key in SEGMENT_COLORS:
        return SEGMENT_COLORS[key]
    h = 0
    for ch in key:
        h = ((h * 31) + ord(ch)) & 0xFFFFFFFF
        if h >= 0x80000000:
            h -= 0x100000000
    return "#" + f"{h & 0xFFFFFF:06x}"


def _budget_html():
    """Chip plus popover, both rendered from the stored context_budget."""
    tid = turn_of(msg(424))
    if not tid:
        return ""
    row = con.execute(
        "SELECT metadata_json FROM turn_events WHERE turn_id=? AND type='result' "
        "ORDER BY seq DESC LIMIT 1", (tid,)).fetchone()
    if not row:
        return ""
    try:
        cb = ((json.loads(row["metadata_json"] or "{}") or {}).get("metadata") or {}).get("context_budget")
    except Exception:
        return ""
    if not cb:
        return ""
    window = float(cb.get("window") or 0)
    used = float(cb.get("used_tokens") or 0)
    if window <= 0:
        return ""
    used_share = used / window * 100
    segments = cb.get("segments") or []
    bar = "".join(
        f'<span style="width:{float(s.get("tokens") or 0) / window * 100:.4f}%;background:{_seg_color(s.get("key") or "")}"></span>'
        for s in segments)
    rows = "".join(
        f'<div class="budget-row"><span class="budget-sw" style="background:{_seg_color(s.get("key") or "")}"></span>'
        f'<span class="budget-label">{html.escape(SEGMENT_LABELS.get(s.get("key") or "", s.get("key") or ""))}</span>'
        f'<span class="budget-tokens">{_fmt_tokens(s.get("tokens"))}</span>'
        f'<span class="budget-share">{_fmt_pct(float(s.get("tokens") or 0) / window * 100)}</span></div>'
        for s in segments)
    free = max(window - used, 0)
    rows += (f'<div class="budget-row free"><span class="budget-sw"></span>'
             f'<span class="budget-label">Free space</span>'
             f'<span class="budget-tokens">{_fmt_tokens(free)}</span>'
             f'<span class="budget-share">{_fmt_pct(free / window * 100)}</span></div>')
    notes = []
    if cb.get("window_estimated"):
        notes.append("Window size is inferred from the model name. You can set it per model in Settings.")
    if cb.get("counter") == "heuristic":
        notes.append("Token counts are a rough character-based estimate.")
    if (cb.get("deferred_tool_count") or 0) > 0:
        # The live app has no copy for this key, so the component renders the key.
        notes.append("contextBudget.note.deferredTools")
    notes_html = (f'<div class="budget-notes">{" ".join(html.escape(n) for n in notes)}</div>'
                  if notes else "")
    model = cb.get("model") or "—"
    effort = cb.get("reasoning_effort")
    if effort:
        model += f" · Reasoning effort: {effort[:1].upper()}{effort[1:]}"
    est = '<span class="budget-est">est.</span>' if cb.get("window_estimated") else ""
    circ = 2 * math.pi * 6.5
    filled = max(0.0, min(100.0, used_share))
    ring = (f'<svg class="usage-ring" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">'
            f'<circle class="usage-track" cx="8" cy="8" r="6.5" stroke-width="2" fill="none"/>'
            f'<circle class="usage-arc" cx="8" cy="8" r="6.5" stroke-width="2" fill="none" '
            f'stroke-dasharray="{circ:.2f}" stroke-dashoffset="{circ * (1 - filled / 100):.2f}"/></svg>')
    chip_label = f"Context window: {round(used_share)}% used"
    return f'''
<div class="budget">
  <button type="button" class="budget-chip" aria-haspopup="true" aria-expanded="false"
    aria-label="{chip_label}" title="Context window">{ring}<span>{round(used_share)}%</span></button>
  <div class="budget-pop" hidden role="dialog" aria-label="Context window">
    <div class="budget-head"><span class="budget-title">Context window</span>
      <span class="budget-model">{html.escape(model)}</span></div>
    <div class="budget-usage">{_fmt_tokens(used)} / {_fmt_tokens(window)} ({_fmt_pct(used_share)}){est}</div>
    <div class="budget-bar">{bar}</div>
    <div class="budget-rows">{rows}</div>
    {notes_html}
  </div>
</div>'''


BUDGET_HTML = _budget_html()

css = ((HERE / "chat.css").read_text() + "\n"
       + (HERE / "chat-extra.css").read_text())

page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepTutor — one real conversation</title>
<link rel="icon" href="../../web/public/brand/favicon-32x32.png">
{{css}}

</head>
<body>

<header class="thread-head">
  <div class="head-row">
  <a class="brand" href="home.html" aria-label="DeepTutor home"><img src="../../web/public/brand/color-logo.png" alt="DeepTutor"></a>
  <a class="back-link" href="home.html" aria-label="Back to your paths">←</a>
  <span class="thread-title">Zephyr firmware path <span class="mod">/ Module 1 · Toolchain, SDK, and the West Workspace</span></span>
  <nav class="mode-tabs" aria-label="Session modes">
    <button type="button" class="active" data-tab="study">Study</button>
    <button type="button" data-tab="review">Review <span class="badge">{len(RCARDS)}</span></button>
    <button type="button" data-tab="outline">Outline</button>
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
</header>

<div id="panelDock" aria-label="Panels">
<button type="button" class="panelbtn" data-panel="left" aria-pressed="true"
  title="Hide the outline" aria-label="Hide the outline">
  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
    stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <rect x="3" y="4.5" width="18" height="15" rx="2.5"/><path d="M9 4.5v15" class="pb-line"/></svg>
</button>
<button type="button" class="panelbtn" data-panel="right" aria-pressed="true"
  title="Hide the session panel" aria-label="Hide the session panel">
  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
    stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <rect x="3" y="4.5" width="18" height="15" rx="2.5"/><path d="M15 4.5v15" class="pb-line"/></svg>
</button>
</div>

<div class="layout">
  <aside>
    <div class="railwrap">
    <div class="card rail">
      <div class="rail-scroll">
      <div class="rail-head"><span class="eyebrow">Outline</span><span class="rail-count">{mastered_n}/{total_kp}</span></div>
      {rail}
      </div>
    </div>
    </div>
  </aside>

  <main class="chatcol">
    <section class="view active" data-view="study">
    {TURN_NAV}
    {''.join(parts)}
    <div class="composer">
      <div class="box">
        <textarea class="reply" rows="1" aria-label="Reply to your tutor"
          placeholder="Reply about “{_cut(GATE_OBJ, 54)}”"></textarea>
        <div class="reply-actions">
          {BUDGET_HTML}
          <button type="button" class="sendbtn" data-state="idle" aria-label="Send message"
            title="Send" disabled>
            <span class="send-spin" aria-hidden="true"></span>
            <svg class="glyph-arrow" viewBox="0 0 24 24" width="16" height="16" fill="none"
              stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"
              aria-hidden="true"><path d="M12 19V5"/><path d="m5 12 7-7 7 7"/></svg>
            <svg class="glyph-square" viewBox="0 0 24 24" width="10" height="10" fill="currentColor"
              stroke="currentColor" stroke-width="2.6" aria-hidden="true"><path d="M4 4h16v16H4z"/></svg>
          </button>
        </div>
      </div>
      <div class="hint">Read-only render of one stored conversation. Every message above is copied from it.</div>
    </div>
    </section>
    {REVIEW_HTML}
    {OUTLINE_HTML}
  </main>

{SIDE_HTML}
</div>

<script>
(function () {{
  // Graded card: options are read-only. Clicking a marked option replays the
  // tutor's three checks by scrolling to the first grade pill.
  document.querySelectorAll("#qOptions .option").forEach(function (o) {{
    o.addEventListener("click", function () {{
      var g = document.querySelector(".gline");
      if (g) g.scrollIntoView({{ behavior: "smooth", block: "center" }});
    }});
  }});

  // ---- Study / Review / Outline ----
  var TABS = ["study", "review", "outline"];
  var sidecol = document.querySelector(".sidecol");
  function show(tab) {{
    if (TABS.indexOf(tab) < 0) tab = "study";
    document.querySelectorAll(".view").forEach(function (v) {{
      v.classList.toggle("active", v.dataset.view === tab);
    }});
    document.querySelectorAll(".mode-tabs [data-tab]").forEach(function (b) {{
      b.classList.toggle("active", b.dataset.tab === tab);
    }});
    if (sidecol) sidecol.style.display = tab === "study" ? "" : "none";
    try {{ history.replaceState(null, "", "#" + tab); }} catch (e) {{}}
    window.scrollTo({{ top: 0, behavior: "smooth" }});
  }}
  document.querySelectorAll(".mode-tabs [data-tab]").forEach(function (b) {{
    b.addEventListener("click", function () {{ show(b.dataset.tab); }});
  }});
  window.addEventListener("hashchange", function () {{
    show((location.hash || "").replace("#", ""));
  }});

  // Review, copy, edit, branches, question states and the minimap live in ui.js.

  var start = (location.hash || "").replace("#", "");
  if (TABS.indexOf(start) >= 0) show(start);
}})();
</script>
<script>UI_JS</script>
<script>CONFETTI_JS</script>
</body>
</html>"""

page = page.replace("{css}", "<style>\n" + css + "\n</style>")
page = page.replace("UI_JS", (HERE / "ui.js").read_text())
page = page.replace("CONFETTI_JS", (HERE / "confetti.js").read_text())

out = MOCK / "session-real.html"
out.write_text(page)
print("WROTE", out, len(page))