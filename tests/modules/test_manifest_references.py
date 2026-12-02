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


def test_only_the_review_worker_is_registered() -> None:
    from deeptutor.modules.catalog import manifests

    assert {
        (module, service["id"])
        for module, manifest in manifests().items()
        for service in manifest["services"]
    } == {("mastery", "review-cards")}
