"""Recovery-journal checks for workspace data transfers.

Only the journal precheck remains here; the interactive preview/export/
migration/recovery workflow lived in the removed workspace data-migration UI.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from deeptutor.multi_user.paths import get_account_path_service
from deeptutor.services.file_io import read_text
from deeptutor.services.workspace.models import WorkspaceError

logger = logging.getLogger(__name__)

_FEATURES = frozenset(
    {
        "chat",
        "book",
        "learning",
        "reading",
        "timed_media",
        "co-writer",
        "courses",
        "learning_journal",
        "files",
        "knowledge_bases",
        "parse_cache",
        "outputs",
        "presentations",
        "attachments",
        "historical_chat",
        "historical_agent",
        "historical_output",
        "historical_archive",
    }
)


def _journal_root() -> Path:
    root = get_account_path_service().get_runtime_state_dir() / "data-migrations"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _read_journal(path: Path) -> dict:
    """Validate recovery control data before it can authorize filesystem changes."""
    row = json.loads(read_text(path))
    terminal = {"completed", "exported", "recovered"}
    pending = {
        "preparing",
        "copying",
        "transferring",
        "committed",
        "cleanup_required",
        "recovery_required",
    }
    if not isinstance(row, dict) or row.get("id") != path.parent.name:
        raise ValueError("journal identity is missing or invalid")
    status = row.get("status")
    if not isinstance(status, str) or status not in terminal | pending | {"failed"}:
        raise ValueError("journal status is missing or invalid")
    if not isinstance(row.get("created_at", ""), str):
        raise ValueError("journal timestamp is invalid")
    if status not in terminal:
        plan = row.get("plan")
        if not isinstance(plan, dict) or any(
            not isinstance(plan.get(key), str)
            for key in ("source_workspace_id", "target_workspace_id")
        ):
            raise ValueError("journal recovery plan is missing or invalid")
        features = plan.get("features")
        if (
            not isinstance(features, list)
            or not features
            or any(not isinstance(feature, str) or feature not in _FEATURES for feature in features)
        ):
            raise ValueError("journal recovery features are missing or invalid")
    return row


def _journal_rows() -> list[tuple[Path, dict | None]]:
    """Read every migration journal. Corrupt entries yield ``(path, None)``."""
    rows: list[tuple[Path, dict | None]] = []
    for path in _journal_root().glob("*/operation.json"):
        try:
            row = _read_journal(path)
        except (OSError, ValueError):
            row = None
        rows.append((path, row))
    return rows


def assert_no_pending_recovery(*, reject_unreadable: bool = False) -> None:
    """Fail when a recovery may be pending.

    Readable journals with a pending status always fail. An unreadable
    journal cannot prove a pending recovery, and this precheck runs on every
    request, so only migration-class callers pass ``reject_unreadable``;
    failing every request would lock the whole app behind one corrupt file.
    """
    pending = {
        "preparing",
        "copying",
        "transferring",
        "committed",
        "cleanup_required",
        "recovery_required",
    }
    for path, row in _journal_rows():
        if row is None:
            if reject_unreadable:
                raise WorkspaceError(
                    "A migration journal is unreadable, so a pending recovery cannot be "
                    f"ruled out: {path}. Automatic recovery is unavailable; preserve the "
                    "journal and snapshots for manual repair before migrating data."
                )
            continue
        if row.get("status") in pending:
            raise WorkspaceError(
                "A data migration needs recovery. Open Settings → Data migration before changing learning data."
            )


__all__ = ["assert_no_pending_recovery"]
