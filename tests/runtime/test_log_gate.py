"""The log gate must catch the class of defect that shipped in round 3."""
from __future__ import annotations
import importlib, json, subprocess, sys
from pathlib import Path

check = importlib.import_module("scripts.log_gate")
SCRIPT = Path("scripts/log_gate.py").resolve()


def _run(log: Path, *, marker: Path | None = None, min_age: float = 0) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT), "--log", str(log)]
    if marker: cmd += ["--window-marker", str(marker)]
    if min_age: cmd += ["--min-age-seconds", str(min_age)]
    return subprocess.run(cmd, capture_output=True, text=True)


def test_gate_fails_on_repeating_module_not_found(tmp_path: Path) -> None:
    log = tmp_path / "api.log"
    log.write_text("INFO: started\nERROR   deeptutor.runtime.background_leader - failed\n"
                   "Traceback (most recent call last):\nModuleNotFoundError: No module named 'x'\n")
    assert _run(log).returncode == 1


def test_gate_passes_on_benign_warnings(tmp_path: Path) -> None:
    log = tmp_path / "api.log"
    log.write_text("WARNING deeptutor.api.main - Failed to initialize LLM client at startup\n"
                   "WARNING deeptutor.agents.loop.pipeline - Context-window guard: sending it as-is\n")
    assert _run(log).returncode == 0


def test_gate_enforces_the_window(tmp_path: Path, monkeypatch) -> None:
    log = tmp_path / "api.log"; log.write_text("INFO: ok\n")
    marker = tmp_path / "marker"; marker.write_text("0")
    assert _run(log, marker=marker, min_age=300).returncode == 0
    assert _run(log, min_age=999999).returncode == 1
