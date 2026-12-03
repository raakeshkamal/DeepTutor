"""Canonical workspace ownership stored on chat sessions.

Workspace ownership is durable session metadata; ``capability`` is only the
action selected for one turn. Mastery is the only workspace on this branch, so
older records are upgraded to it and any other stored value resolves to it.
"""

from __future__ import annotations

from typing import Any

WORKSPACE_MODE_MASTERY = "mastery_path"
WORKSPACE_MODES = frozenset({WORKSPACE_MODE_MASTERY})


def upgrade_workspace_preferences(value: Any) -> dict[str, Any]:
    """Return preferences with an unambiguous legacy workspace made explicit.

    Only records that do not yet contain ``workspace_mode`` are candidates.
    An explicit empty value means the user left the workspace and must not be
    reconstructed from stale ids. A reading workspace from an older release is
    not reconstructed: it no longer exists, and its turns now run as mastery.
    """

    preferences = dict(value) if isinstance(value, dict) else {}
    if "workspace_mode" in preferences:
        return preferences

    capability = str(preferences.get("capability") or "").strip()
    if capability == WORKSPACE_MODE_MASTERY:
        preferences["workspace_mode"] = WORKSPACE_MODE_MASTERY
    return preferences


__all__ = [
    "WORKSPACE_MODE_MASTERY",
    "WORKSPACE_MODES",
    "upgrade_workspace_preferences",
]
