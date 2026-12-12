/* Interactions for the ported features. Loaded after the page scripts. */
(function () {
  "use strict";

  /* ---------------- 6. theme ---------------- */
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

  if (btn) {
    btn.addEventListener("click", function () {
      var next = document.body.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      try { localStorage.setItem(KEY, next); } catch (e) {}
    });
  }

  /* ---------------- 1. activity footer ---------------- */
  document.querySelectorAll(".actbtn").forEach(function (b) {
    var list = b.parentElement.querySelector(".actlist");
    if (!list) return;
    b.addEventListener("click", function () {
      var open = b.getAttribute("aria-expanded") === "true";
      b.setAttribute("aria-expanded", String(!open));
      list.hidden = open;
    });
  });

  /* ---------------- 5. copy, edit, branches ---------------- */
  function plain(node) {
    return (node ? node.innerText : "").trim();
  }

  var CHECK_ICON = '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" ' +
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" ' +
    'stroke-linejoin="round" aria-hidden="true"><path d="M3 8.6l3.1 3.1L13 4.8"/></svg>';

  document.querySelectorAll(".msg").forEach(function (m) {
    var acts = m.querySelector(".msgacts");
    if (!acts) return;
    var copy = acts.querySelector("[data-copy]");
    var edit = acts.querySelector("[data-edit]");
    var src = m.querySelector(".prose") || m.querySelector(".owncard") || m.querySelector(".ububble");

    if (copy && src) {
      copy.addEventListener("click", function () {
        var text = plain(src);
        var back = function () {
          if (copy.classList.contains("copied")) return;
          var icon = copy.innerHTML;
          copy.innerHTML = CHECK_ICON;
          copy.classList.add("copied");
          setTimeout(function () {
            copy.innerHTML = icon;
            copy.classList.remove("copied");
          }, 1400);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(back, back);
        } else { back(); }
      });
    }

    if (edit && src) {
      edit.addEventListener("click", function () {
        if (m.querySelector(".editwrap")) return;
        var before = plain(src);
        acts.classList.add("show");
        var wrap = document.createElement("div");
        wrap.className = "editwrap";
        var ta = document.createElement("textarea");
        ta.rows = 3;
        ta.value = before.length > 400 ? before.slice(0, 400) : before;
        var row = document.createElement("div");
        row.className = "editrow";
        var save = document.createElement("button");
        save.type = "button";
        save.className = "msgact";
        save.textContent = "Save";
        var cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "msgact";
        cancel.textContent = "Cancel";
        row.appendChild(save);
        row.appendChild(cancel);
        wrap.appendChild(ta);
        wrap.appendChild(row);
        src.parentElement.insertBefore(wrap, src);
        ta.focus();

        cancel.addEventListener("click", function () { wrap.remove(); });
        save.addEventListener("click", function () {
          var v = ta.value.trim();
          if (v) {
            if (src.classList.contains("prose")) { src.textContent = v; }
            else { src.textContent = v; }
            if (!src.parentElement.querySelector(".editedstamp")) {
              var s = document.createElement("span");
              s.className = "editedstamp";
              s.textContent = "edited in this render only";
              src.parentElement.appendChild(s);
            }
          }
          wrap.remove();
        });
      });
    }
  });

  /* branch navigation: walks the real attempts of one answer.
     Every bar for the same target shares one position, so they cannot disagree. */
  (function () {
    var groups = {};
    document.querySelectorAll(".branchbar").forEach(function (bar) {
      var t = bar.getAttribute("data-target");
      (groups[t] = groups[t] || []).push(bar);
    });
    Object.keys(groups).forEach(function (t) {
      var bars = groups[t];
      var list = Array.prototype.slice.call(document.querySelectorAll('[data-branch="' + t + '"]'));
      if (!list.length) return;
      var i = parseInt(bars[0].getAttribute("data-at") || "0", 10);
      i = Math.max(0, Math.min(list.length - 1, i));

      function render() {
        bars.forEach(function (b) {
          var lab = b.querySelector(".branchnow");
          if (lab) lab.textContent = "Branch " + (i + 1) + " of " + list.length;
          var p = b.querySelector("[data-prev]");
          var n = b.querySelector("[data-next]");
          if (p) p.disabled = i === 0;
          if (n) n.disabled = i === list.length - 1;
        });
      }
      function go(n) {
        i = Math.max(0, Math.min(list.length - 1, n));
        render();
        list[i].scrollIntoView({ behavior: "smooth", block: "center" });
      }
      bars.forEach(function (b) {
        var p = b.querySelector("[data-prev]");
        var n = b.querySelector("[data-next]");
        if (p) p.addEventListener("click", function () { go(i - 1); });
        if (n) n.addEventListener("click", function () { go(i + 1); });
      });
      render();
    });
  


})();

  /* ---------------- 2 and 3. question states ---------------- */
  function say(box, kind, text, extra) {
    if (!box) return;
    box.className = "qstate " + kind;
    box.hidden = false;
    box.innerHTML = (kind === "sending" ? '<span class="spin"></span>' : "") +
      "<span>" + text + (extra ? " " + extra : "") + "</span>";
  }

  /* grouped free-text question with one submit */
  var group = document.querySelector("[data-group]");
  if (group) {
    var parts = Array.prototype.slice.call(group.querySelectorAll(".qwrite"));
    var submit = group.querySelector(".qsubmit");
    var hint = group.querySelector(".qhint");
    var state = group.querySelector(".qstate");
    var skip = group.querySelector(".qskip");

    function refresh() {
      var done = parts.filter(function (p) { return p.value.trim().length >= 12; }).length;
      if (submit) submit.disabled = done < parts.length;
      if (!hint) return;
      if (done === parts.length) { hint.textContent = "All four answered. Send them together."; return; }
      var left = parts.length - done;
      hint.textContent = (done ? left + (left === 1 ? " part" : " parts") + " still empty. " : "") +
        "Write your answer to continue.";
    }

    parts.forEach(function (p) { p.addEventListener("input", refresh); });
    refresh();

    if (submit) {
      submit.addEventListener("click", function () {
        var short = parts.filter(function (p) { return p.value.trim().length < 12; });
        if (short.length) {
          say(state, "err", "Every part needs a sentence before it can be graded. Add to part " +
            (parts.indexOf(short[0]) + 1) + " and send again.");
          short[0].focus();
          return;
        }
        say(state, "sending", "Sending your answers…");
        parts.forEach(function (p) { p.disabled = true; });
        submit.disabled = true;
        if (skip) skip.disabled = true;
        setTimeout(function () {
          say(state, "ok", "Answer submitted — your tutor is checking it.");
          if (hint) hint.textContent = "Sent. The tutor replies above with a grade for each part.";
        }, 1500);
      });
    }

    if (skip) {
      skip.addEventListener("click", function () {
        say(state, "ungraded", "Skipped — this objective stays due, and nothing was recorded.");
        parts.forEach(function (p) { p.disabled = true; });
        if (submit) submit.disabled = true;
        skip.disabled = true;
        if (hint) hint.textContent = "This question comes back on the next session.";
      });
    }
  }

  /* review card: pick an option or write, then submit */
  document.querySelectorAll("[data-review]").forEach(function (card) {
    var modes = Array.prototype.slice.call(card.querySelectorAll(".qmode"));
    var panes = Array.prototype.slice.call(card.querySelectorAll(".rmode"));
    var opts = Array.prototype.slice.call(card.querySelectorAll(".ropt"));
    var write = card.querySelector("[data-pane='write'] textarea");
    var submit = card.querySelector(".rsubmit");
    var hint = card.querySelector(".qhint");
    var state = card.querySelector(".qstate");
    var reveal = card.querySelector(".rreveal");
    var answer = card.querySelector(".ranswer");
    var expected = (card.querySelector(".ropts") || {}).dataset ?
      (card.querySelector(".ropts").getAttribute("data-answer") || "") : "";
    var mode = "pick";
    var sent = false;

    /* The store keeps the expected answer as text, not as a letter, so match both. */
    function isRight(o) {
      if (!o || !expected) return false;
      if (o.getAttribute("data-k") === expected) return true;
      var body = o.querySelector(".obody");
      return !!body && body.textContent.trim() === expected.trim();
    }

    function picked() {
      var one = card.querySelector(".ropt.picked");
      return one ? one.getAttribute("data-k") : null;
    }
    function refresh() {
      if (!submit) return;
      submit.disabled = sent || (mode === "pick" ? !picked() : (write.value.trim().length < 12));
    }
    function setMode(next) {
      mode = next;
      modes.forEach(function (m) { m.classList.toggle("active", m.getAttribute("data-mode") === next); });
      panes.forEach(function (p) { p.hidden = p.getAttribute("data-pane") !== next; });
      if (hint && !sent) {
        hint.textContent = next === "pick"
          ? "Pick the option that answers the question."
          : "Write the answer in your own words.";
      }
      refresh();
    }

    modes.forEach(function (m) {
      m.addEventListener("click", function () { if (!sent) setMode(m.getAttribute("data-mode")); });
    });

    opts.forEach(function (o) {
      o.addEventListener("click", function () {
        if (sent) return;
        opts.forEach(function (x) { x.classList.remove("picked"); });
        o.classList.add("picked");
        refresh();
      });
    });

    if (write) {
      write.addEventListener("input", refresh);
    }

    if (reveal) {
      reveal.addEventListener("click", function () {
        if (!answer) return;
        answer.hidden = !answer.hidden;
        reveal.textContent = answer.hidden ? "Show answer" : "Hide answer";
        if (!answer.hidden) {
          opts.forEach(function (o) { if (isRight(o)) o.classList.add("right"); });
        }
      });
    }

    if (submit) {
      submit.addEventListener("click", function () {
        var mine = picked();
        sent = true;
        refresh();
        say(state, "sending", "Sending your answer…");
        setTimeout(function () {
          var chosen = card.querySelector(".ropt.picked");
          if (mode === "write") {
            say(state, "ungraded", "Recorded as a self-check. Ungraded — mastery unchanged.");
            opts.forEach(function (o) { if (isRight(o)) o.classList.add("right"); });
            if (hint) hint.textContent = "Self-check recorded. Review cards never move mastery.";
            return;
          }
          var ok = isRight(chosen);
          if (ok) {
            say(state, "ok", "Correct. The card moves to its next review date.");
          } else {
            say(state, "err", "Not this one. The right option is marked, and the card stays due.");
            opts.forEach(function (o) { if (isRight(o)) o.classList.add("right"); });
          }
          if (hint) hint.textContent = ok
            ? "Marked correct against the stored answer."
            : "Compare your pick with the marked option, then try the next card.";
        }, 1400);
      });
    }

    var keep = card.querySelector("[data-keepdue]");
    if (keep) {
      keep.addEventListener("click", function () {
        say(state, "ungraded", "Kept due — it comes back at the next review date.");
        sent = true;
        refresh();
      });
    }

    setMode("pick");
  });

  /* ---------------- objective cards dock and fold ---------------- */
  var gates = Array.prototype.slice.call(document.querySelectorAll(".gatehead"));
  var head = document.querySelector(".thread-head");

  function setHeadHeight() {
    if (head) document.documentElement.style.setProperty("--head-h", head.offsetHeight + "px");
  }

  function foldGates() {
    var v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--head-h"));
    var dock = isNaN(v) ? 71 : v;
    gates.forEach(function (g) {
      /* Stuck means its top has reached the dock. No sentinel element needed. */
      var slim = g.getBoundingClientRect().top <= dock + 1;
      if (g.classList.contains("slim") !== slim) g.classList.toggle("slim", slim);
    });
  }

  window.addEventListener("scroll", foldGates, { passive: true });
  window.addEventListener("hashchange", foldGates);
  window.addEventListener("resize", function () { setHeadHeight(); foldGates(); });
  setHeadHeight();
  foldGates();

  /* ---------------- composer: arrow, spinner, stop ---------------- */
  var reply = document.querySelector(".composer .reply");
  if (reply) {
    var growReply = function () {
      reply.style.height = "auto";
      reply.style.height = Math.min(reply.scrollHeight, 132) + "px";
    };
    reply.addEventListener("input", growReply);
    window.addEventListener("resize", growReply);
    growReply();

    var send = document.querySelector(".composer .sendbtn");
    var hint = document.querySelector(".composer .hint");
    var hintText = hint ? hint.textContent : "";
    var hintTimer = null;
    var workTimer = null;

    function showHint(text, holdMs) {
      if (!hint) return;
      clearTimeout(hintTimer);
      hint.textContent = text;
      hint.classList.add("changed");
      if (holdMs) {
        hintTimer = setTimeout(function () {
          hint.textContent = hintText;
          hint.classList.remove("changed");
        }, holdMs);
      }
    }

    function paintSend() {
      if (!send) return;
      var state = send.getAttribute("data-state");
      var streaming = state === "streaming";
      send.disabled = state === "idle";
      var label = streaming ? "Stop generating" : "Send message";
      send.setAttribute("aria-label", label);
      send.title = streaming ? "Stop generating" : "Send";
    }

    function restState() {
      return reply.value.trim() ? "ready" : "idle";
    }

    reply.addEventListener("input", function () {
      if (send && send.getAttribute("data-state") !== "streaming") {
        send.setAttribute("data-state", restState());
        paintSend();
      }
    });

    reply.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (send && send.getAttribute("data-state") === "ready") send.click();
      }
    });

    if (send) {
      send.addEventListener("click", function () {
        if (send.getAttribute("data-state") === "streaming") {
          clearTimeout(workTimer);
          send.setAttribute("data-state", restState());
          paintSend();
          showHint("Stopped. Nothing was sent from this stored conversation.", 2600);
          return;
        }
        if (send.getAttribute("data-state") !== "ready") return;
        send.setAttribute("data-state", "streaming");
        paintSend();
        showHint("Generating…", 0);
        workTimer = setTimeout(function () {
          reply.value = "";
          growReply();
          send.setAttribute("data-state", "idle");
          paintSend();
          showHint("Nothing is sent: this page is a stored conversation, not a live one.", 2600);
        }, 6000);
      });
      paintSend();
    }
  }

  /* ---------------- context budget popover ---------------- */
  (function () {
    var chip = document.querySelector(".budget-chip");
    var pop = document.querySelector(".budget-pop");
    if (!chip || !pop) return;
    function close() {
      pop.hidden = true;
      chip.setAttribute("aria-expanded", "false");
    }
    chip.addEventListener("click", function (e) {
      e.stopPropagation();
      var open = pop.hidden;
      pop.hidden = !open;
      chip.setAttribute("aria-expanded", String(open));
    });
    pop.addEventListener("click", function (e) { e.stopPropagation(); });
    document.addEventListener("mousedown", function (e) {
      if (!pop.hidden && !pop.contains(e.target)) close();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") close();
    });
  })();

  /* ---------------- 4. minimap: one dash per turn, at its real place ---------------- */
  var mini = document.querySelector(".minimap");
  var thumb = mini ? mini.querySelector(".minimap-thumb") : null;
  var dashBox = null;
  var turns = [];
  var studyView = document.querySelector('.view[data-view="study"]');

  if (mini) {
    turns = Array.prototype.slice.call(
      document.querySelectorAll('.view[data-view="study"] .msg'));
    if (turns.length > 3) {
      dashBox = document.createElement("div");
      dashBox.className = "minimap-dashes";
      turns.forEach(function () { dashBox.appendChild(document.createElement("i")); });
      mini.appendChild(dashBox);
      mini.classList.add("has-dashes");
    }
  }

  /* Each dash sits where its turn really is, so the column maps the thread.
     Only laid out while the study view is on screen: hidden views measure zero. */
  function layoutDashes() {
    if (!dashBox || !turns.length) return;
    if (!studyView || !studyView.classList.contains("active")) return;
    var track = mini.clientHeight;
    var docH = document.documentElement.scrollHeight || 1;
    var dashes = dashBox.children;
    var last = -99;
    for (var i = 0; i < turns.length && i < dashes.length; i++) {
      var docTop = turns[i].getBoundingClientRect().top + window.scrollY;
      var y = Math.round((docTop / docH) * track);
      y = Math.max(y, last + 3);       /* never stack two dashes on each other */
      y = Math.min(y, track - 2);
      last = y;
      dashes[i].style.top = y + "px";
    }
  }

  function drawMini() {
    if (!mini) return;
    if (thumb && !dashBox) {
      var doc = document.documentElement;
      var h = mini.clientHeight;
      var total = doc.scrollHeight;
      var view = window.innerHeight;
      var frac = Math.min(1, view / total);
      var band = Math.max(18, h * frac);
      var top = (window.scrollY / Math.max(1, total - view)) * (h - band);
      thumb.style.height = band + "px";
      thumb.style.top = Math.max(0, Math.min(h - band, top)) + "px";
    }
    if (dashBox) {
      var dashes = dashBox.children;
      for (var i = 0; i < turns.length && i < dashes.length; i++) {
        var r = turns[i].getBoundingClientRect();
        var on = r.bottom > 0 && r.top < window.innerHeight;
        if (dashes[i].classList.contains("on") !== on) dashes[i].classList.toggle("on", on);
      }
    }
  }

  if (mini) {
    var miniTick = false;
    var queueMini = function () {
      if (miniTick) return;
      miniTick = true;
      requestAnimationFrame(function () { drawMini(); miniTick = false; });
    };
    window.addEventListener("scroll", queueMini, { passive: true });
    window.addEventListener("resize", function () { layoutDashes(); drawMini(); });
    window.addEventListener("hashchange", function () {
      requestAnimationFrame(function () { layoutDashes(); drawMini(); });
    });
    window.addEventListener("load", function () { layoutDashes(); drawMini(); });
    layoutDashes();
    drawMini();
    mini.addEventListener("click", function (e) {
      var r = mini.getBoundingClientRect();
      var at = (e.clientY - r.top) / r.height;
      window.scrollTo({ top: at * (document.documentElement.scrollHeight - window.innerHeight), behavior: "smooth" });
    });
  }

  /* ---------------- turn navigator (TurnNavigator.tsx port) ---------------- */
  (function () {
    var nav = document.querySelector(".tnav");
    var rows = Array.prototype.slice.call(document.querySelectorAll(".tnav-row"));
    if (!nav || rows.length < 3) return;

    var track = nav.querySelector(".tnav-track");
    var card = nav.querySelector(".tnav-card");
    var count = rows.length;
    var weights = rows.map(function (r) {
      return parseFloat(r.getAttribute("data-weight")) || 0;
    });
    var activeKey = null;
    var hoverKey = null;

    /* The rail hugs the transcript column's left edge, like the real one. */
    function placeNav() {
      var view = document.querySelector('.view[data-view="study"]');
      if (!view) return;
      nav.style.left = Math.round(view.getBoundingClientRect().left + 16) + "px";
    }

    function hot() { return nav.classList.contains("hot"); }
    function rowH(h) { return count > 40 ? (h ? 11 : 7) : count > 24 ? (h ? 14 : 9) : (h ? 18 : 11); }
    function tickW(w, h, emph) {
      var base = h ? 9 + w * 14 : 5 + w * 7;
      return Math.round(base + (emph ? (h ? 5 : 3) : 0));
    }
    function elFor(key) {
      return document.querySelector('[data-turn-key="' + key + '"]');
    }

    function paint() {
      var h = hot();
      rows.forEach(function (row, i) {
        var key = row.getAttribute("data-tick");
        var emph = key === activeKey || key === hoverKey;
        row.style.height = rowH(h) + "px";
        var tick = row.querySelector(".tnav-tick");
        if (tick) tick.style.width = tickW(weights[i], h, emph) + "px";
        row.classList.toggle("active", key === activeKey);
        row.classList.toggle("hovered", key === hoverKey);
      });
    }

    function updateActive() {
      var current = null;
      for (var i = 0; i < count; i++) {
        var el = elFor(rows[i].getAttribute("data-tick"));
        if (!el) continue;
        if (el.getBoundingClientRect().top <= 140) current = rows[i].getAttribute("data-tick");
        else break;
      }
      var next = current || rows[0].getAttribute("data-tick");
      if (next !== activeKey) { activeKey = next; paint(); }
    }

    function showCard(row) {
      if (!card) return;
      var tpl = nav.querySelector('template[data-card="' + row.getAttribute("data-tick") + '"]');
      if (!tpl) return;
      card.innerHTML = tpl.innerHTML;
      card.hidden = false;
      var rr = row.getBoundingClientRect();
      var nr = nav.getBoundingClientRect();
      var y = rr.top + rr.height / 2 - nr.top;
      var half = 62;
      var h = track.clientHeight || nav.clientHeight;
      y = Math.max(half, Math.min(Math.max(h - half, half), y));
      card.style.top = y + "px";
    }

    function hideCard() { if (card) card.hidden = true; }

    rows.forEach(function (row) {
      row.addEventListener("mouseenter", function () {
        hoverKey = row.getAttribute("data-tick"); paint(); showCard(row);
      });
      row.addEventListener("focus", function () {
        hoverKey = row.getAttribute("data-tick"); paint(); showCard(row);
      });
      row.addEventListener("blur", function () { hoverKey = null; paint(); hideCard(); });
      row.addEventListener("click", function () {
        var el = elFor(row.getAttribute("data-tick"));
        if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });

    nav.addEventListener("mouseenter", function () { nav.classList.add("hot"); paint(); });
    nav.addEventListener("mouseleave", function () {
      nav.classList.remove("hot"); hoverKey = null; paint(); hideCard();
    });

    /* Alt + arrows walk the learner's own questions. */
    window.addEventListener("keydown", function (e) {
      if (!e.altKey || e.metaKey || e.ctrlKey) return;
      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
      var t = e.target;
      if (t && (t.isContentEditable || t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
      e.preventDefault();
      var at = -1;
      rows.forEach(function (r, i) { if (r.getAttribute("data-tick") === activeKey) at = i; });
      var from = at === -1 ? count : at;
      var next = e.key === "ArrowUp" ? Math.max(0, from - 1) : Math.min(count - 1, from + 1);
      var el = elFor(rows[next].getAttribute("data-tick"));
      if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    });

    var ticking = false;
    window.addEventListener("scroll", function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(function () { updateActive(); ticking = false; });
    }, { passive: true });

    window.addEventListener("resize", placeNav);
    window.addEventListener("load", placeNav);
    placeNav();
    updateActive();
    paint();
  


})();




  /* ---------------- side panel toggles ---------------- */
  (function () {
    var layout = document.querySelector(".layout");
    if (!layout) return;
    var buttons = Array.prototype.slice.call(document.querySelectorAll(".panelbtn"));

    function placeNavAfterToggle() {
      var view = document.querySelector('.view[data-view="study"]');
      var nav = document.querySelector(".tnav");
      if (view && nav) nav.style.left = Math.round(view.getBoundingClientRect().left + 16) + "px";
    }

    function setPanel(side, open) {
      layout.classList.toggle(side === "left" ? "rail-hidden" : "side-hidden", !open);
      buttons.forEach(function (b) {
        if (b.getAttribute("data-panel") !== side) return;
        b.setAttribute("aria-pressed", open ? "true" : "false");
        var label = side === "left" ? "outline" : "session panel";
        b.title = (open ? "Hide the " : "Show the ") + label;
        b.setAttribute("aria-label", b.title);
      });
      try { localStorage.setItem("dt-panel-" + side, open ? "1" : "0"); } catch (e) {}
      requestAnimationFrame(placeNavAfterToggle);
    }

    buttons.forEach(function (b) {
      var side = b.getAttribute("data-panel");
      var open = true;
      try { open = localStorage.getItem("dt-panel-" + side) !== "0"; } catch (e) {}
      setPanel(side, open);
      b.addEventListener("click", function () {
        setPanel(side, b.getAttribute("aria-pressed") === "false");
      });
    });
  })();

  /* Deep links to a turn ("home -> the waiting question") must survive the
     objective cards folding after load, which shifts everything upward. */
  (function () {
    function target() {
      var id = (location.hash || "").slice(1);
      if (!id || id === "study" || id === "review" || id === "outline") return null;
      return document.getElementById(id);
    }
    function nudge() {
      var el = target();
      if (el) el.scrollIntoView({ block: "start" });
    }
    window.addEventListener("load", nudge);
    setTimeout(nudge, 400);
  })();

})();
