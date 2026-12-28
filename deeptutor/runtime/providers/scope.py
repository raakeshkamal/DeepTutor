"""What a turn needs to know to decide which provider tools it may use.

Deliberately a plain input record, not a protocol every provider must
implement: MCP and CLI apps differ in what their grants are keyed by (tool
names vs. app ids), in what "not ready" means, and in whether preloading is
even meaningful. Forcing one policy interface over both would buy a shared
type and pay for it with per-kind branches hidden inside it. The branches
live in :mod:`deeptutor.runtime.providers.authorize`, named and readable.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ToolScope:
    """Identity + per-turn policy inputs for external-provider tools."""

    #: Id of the **owning account** — an administrator resolves to the
    #: deployment id. Deliberately not "the current user id": owner-keyed
    #: state is addressed by this.
    owner_id: str = ""
    # None inherits the account surface; empty explicitly disables MCP.
    workspace_mcp: frozenset[str] | None = None
    session_id: str = ""
    #: The caller's own configured whitelist.
    #: ``None`` = the caller imposes no restriction.
    caller_whitelist: frozenset[str] | None = None
    #: An exclusive knowledge capability owns the turn and replaces the tool
    #: surface, so provider tools must not be advertised (see ``authorize``).
    exclusive_capability: bool = False


__all__ = ["ToolScope"]
