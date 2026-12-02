"""Keep uv's project dependencies aligned with module readiness checks.

``pyproject.toml`` and ``uv.lock`` own installation. The manifests keep the
smaller, module-scoped requirement lists used by ``deeptutor module list``.
Both surfaces are useful, but neither may silently drift from the other.
"""

from __future__ import annotations

import json
from pathlib import Path
import tomllib


ROOT = Path(__file__).resolve().parents[2]


def _project_requirements() -> set[str]:
    document = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return set(document["project"]["dependencies"])


def _manifest_requirements() -> set[str]:
    requirements: set[str] = set()
    for path in (ROOT / "deeptutor/modules/manifests").glob("*.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        requirements.update(manifest["requirements"])
    return requirements


def test_project_declares_every_module_requirement_exactly_once() -> None:
    project = _project_requirements()
    manifest = _manifest_requirements()
    assert project == manifest, (
        "Dependency declarations drifted. Edit pyproject.toml with `uv add`, "
        "update the owning module manifest, then run `uv lock`."
    )


def test_legacy_requirements_are_a_locked_uv_export() -> None:
    header = (ROOT / "requirements/full.txt").read_text(encoding="utf-8").splitlines()[:3]
    assert any("uv export" in line for line in header), (
        "Regenerate requirements/full.txt with the command in docs-for-dev/DEVELOPMENT.md."
    )
