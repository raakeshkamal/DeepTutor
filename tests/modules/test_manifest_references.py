"""Every string-declared reference in the six manifests must resolve.

Guards the class of bug that shipped in round 2: lifecycle hooks pointing at a
deleted module. An import-only reachability model cannot see these.
"""
from __future__ import annotations

import importlib

check = importlib.import_module("scripts.check_references")


def test_every_string_declared_reference_resolves() -> None:
    rows = check.collect()
    missing = [r for r in rows if r["status"] == "MISSING"]
    assert not missing, "\n".join(
        f"{r['source']}: {r['kind']} -> {r['reference']}" for r in missing
    )
    assert len(rows) >= 100


def test_manifest_services_are_empty_on_mastery_only_build() -> None:
    import json
    from pathlib import Path

    for p in sorted(Path("deeptutor/modules/manifests").glob("*.json")):
        assert json.loads(p.read_text()).get("services", []) == [], p
