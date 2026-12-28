"""Adopt pre-isolation conversation history in the default workspace."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3

from deeptutor.services.path_service import get_path_service
from deeptutor.services.workspace.context import workspace_context


def migrate_legacy_bindings() -> int:
    """Adopt pre-isolation history in the default workspace, without moving files.

    The old binding selected a tool folder, not a data partition. Splitting it
    would sever learning references. Preserve the original binding for audit
    and normalize once; users can move complete bundles with migration preview.
    """
    from deeptutor.services.file_io import atomic_write_json, read_text
    from deeptutor.services.workspace.activity import data_activity
    from deeptutor.services.workspace.data_migration import (
        _journal_root,
        assert_no_pending_recovery,
    )

    marker = _journal_root() / "default-adoption-v1.json"
    if marker.exists():
        return 0
    with data_activity(exclusive=True), workspace_context():
        assert_no_pending_recovery(reject_unreadable=True)
        if marker.exists():
            return 0
        paths = get_path_service()
        original = []
        backup = marker.with_name("default-adoption-backup.json")

        def save_original(rows):
            # A retry must preserve entries already normalized by
            # the previous attempt, including their original preferences.
            previous = json.loads(read_text(backup)) if backup.exists() else []
            merged = {row["id"]: row for row in rows}
            merged.update({row["id"]: row for row in previous})
            atomic_write_json(backup, list(merged.values()))

        db = paths.get_chat_history_db()
        if db.exists():
            with closing(sqlite3.connect(db)) as conn, conn:
                for sid, raw in conn.execute("SELECT id,preferences_json FROM sessions"):
                    prefs = json.loads(raw or "{}")
                    if prefs.get("workspace_id"):
                        original.append({"id": sid, "preferences": prefs})
                save_original(original)
                for row in original:
                    prefs = row["preferences"]
                    conn.execute(
                        "UPDATE sessions SET preferences_json=? WHERE id=?",
                        (
                            json.dumps(
                                {
                                    **prefs,
                                    "legacy_workspace_id": prefs["workspace_id"],
                                    "workspace_id": "",
                                }
                            ),
                            row["id"],
                        ),
                    )
        atomic_write_json(marker, {"version": 1, "sessions": len(original)})
        return len(original)
