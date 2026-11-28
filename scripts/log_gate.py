#!/usr/bin/env python3
"""Fail if the backend log contains ERROR / CRITICAL / a traceback.

The round-3 shipped defect (dead lifecycle hooks) repeated a ModuleNotFoundError
every few seconds while every other gate passed. This gate watches the actual
backend log after the stack is up and a mastery turn has completed.

Usage: python scripts/log_gate.py --log PATH [--min-age-seconds N] [--json]
"""
from __future__ import annotations
import argparse, json, re, sys, time
from pathlib import Path

# Short, explicit allowlist of KNOWN-BENIGN lines. Nothing else is ignored.
# These two are WARNING-level in this stack (the gate only matches ERROR,
# CRITICAL and tracebacks); they are listed so any future loosening is
# deliberate and visible rather than a silent widening of the regex.
BENIGN = [
    r"Failed to initialize LLM client at startup",  # fixture LLM configured in settings
    r"Context-window guard:",                       # heuristic token estimate, sends as-is
]
BENIGN_RE = [re.compile(p) for p in BENIGN]
BAD = re.compile(r"(?:^|\s)(?:ERROR|CRITICAL)\b|Traceback \(most recent call last\)|"
                 r"ModuleNotFoundError|ImportError:|AttributeError:")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True); ap.add_argument("--min-age-seconds", type=float, default=0)
    ap.add_argument("--window-marker", help="file holding the epoch when the log window opened")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    p = Path(a.log)
    if not p.is_file():
        print(f"log missing: {p}", file=sys.stderr); return 2
    started = None
    if a.window_marker and Path(a.window_marker).is_file():
        try: started = float(Path(a.window_marker).read_text().strip())
        except ValueError: started = None
    age = time.time() - (started if started is not None else p.stat().st_mtime)
    window_ok = a.min_age_seconds <= 0 or age >= a.min_age_seconds
    text = p.read_text(encoding="utf-8", errors="replace")
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        if BAD.search(line) and not any(b.search(line) for b in BENIGN_RE):
            hits.append((i, line[:220]))
    result = {"log": str(p), "lines": len(text.splitlines()), "window_seconds": round(age, 1),
              "min_age_seconds": a.min_age_seconds, "window_ok": window_ok,
              "violations": len(hits), "samples": hits[:10]}
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['lines']} lines, {result['violations']} ERROR/CRITICAL/traceback violations")
        for i, line in hits[:10]: print(f"  {i}: {line}")
    return 1 if (hits or not window_ok) else 0


if __name__ == "__main__":
    raise SystemExit(main())
