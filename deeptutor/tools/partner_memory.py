"""Partner-only memory + history tools.

A partner has a *split* memory model that the product chat does not:

* relationship memory for an assigned user lives below
  ``data/partners/<id>/users/<uid>/workspace/memory``; admin and IM turns keep
  the legacy Partner workspace for backward compatibility;
* the authenticated human's L3 is read-only context. Admin and IM turns retain
  the legacy admin L3. ``partner_read`` returns both layers concatenated.

These three tools replace the product chat's ``read_memory`` / ``write_memory``
for partners (which are suppressed on partner turns) and add a keyword search
over the partner's own conversation history. They are force-mounted by the
partner runtime and never available in product chat, so — unlike the chat
memory tools — they don't gate on ``user_has_memory`` and aren't configurable.
"""

from __future__ import annotations

from typing import Any

from deeptutor.core.tool_protocol import BaseTool, ToolDefinition, ToolParameter, ToolResult

# Force-mounted on every partner turn (see ``compose_enabled_tools`` /
# ``agentic_pipeline``). Single source of truth for the partner memory surface.
PARTNER_BUILTIN_TOOL_NAMES: tuple[str, ...] = (
    "partner_read",
    "partner_memorize",
    "partner_search",
)

_SNIPPET_WIDTH = 140
_MAX_SCAN_MATCHES = 300


def _concat_l3() -> str:
    """Concatenate the active scope's L3 docs, or ``""`` when empty.

    Resolves through ``memory_root()`` like the chat ``read_memory`` tool, so a
    ``memory_path_service_override`` around the call decides whose memory this
    reads. Unlike ``MemoryStore.read_l3_concat`` it returns an empty string
    (not the chat placeholder) when nothing is stored, so the caller can label
    the empty layer cleanly.
    """
    from deeptutor.services.memory import get_memory_store, paths

    store = get_memory_store()
    parts: list[str] = []
    for slot in paths.L3_SLOTS:
        body = store.read_raw("L3", slot).strip()
        if body:
            parts.append(body)
    return "\n\n---\n\n".join(parts)


def _resolve_partner_id() -> str | None:
    """The active partner id, or ``None`` when not inside a partner scope."""
    from deeptutor.core.identities import PARTNER_USER_PREFIX
    from deeptutor.multi_user.context import get_current_user_or_none

    user = get_current_user_or_none()
    user_id = user.scope.user_id if user and user.scope else ""
    if not user_id.startswith(PARTNER_USER_PREFIX):
        return None
    return user_id[len(PARTNER_USER_PREFIX) :]


def _snippet_around(content: str, needle_lower: str) -> str:
    """A one-line window of *content* centred on the first match of *needle*."""
    low = content.lower()
    idx = low.find(needle_lower)
    flat = " ".join(content.split())
    if idx < 0:
        return flat[:_SNIPPET_WIDTH]
    # Re-find in the flattened text so offsets line up with what we slice.
    flat_idx = flat.lower().find(needle_lower)
    if flat_idx < 0:
        return flat[:_SNIPPET_WIDTH]
    half = _SNIPPET_WIDTH // 2
    start = max(0, flat_idx - half)
    end = min(len(flat), flat_idx + len(needle_lower) + half)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(flat) else ""
    return f"{prefix}{flat[start:end].strip()}{suffix}"


class PartnerReadTool(BaseTool):
    """Read the partner's combined memory: the owner's shared L3 + the
    partner's own L3. Partner-only; force-mounted by the partner runtime."""

    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="partner_read",
            description=(
                "Read your memory: the owner's shared long-term memory plus your "
                "own accumulated notes about this person. Use it to personalise "
                "tone, depth, and examples — not on every turn, and not for "
                "purely factual questions."
            ),
            parameters=[],
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        # mastery-only: deeptutor.services.partners.interaction was removed
        return None


class PartnerMemorizeTool(BaseTool):
    """Persist a note into the partner's OWN ``preferences`` doc. Never touches
    the owner's memory. Partner-only; force-mounted by the partner runtime."""

    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="partner_memorize",
            description=(
                "Save something worth remembering about this person to your own "
                "long-term memory — a lasting preference, a recurring need, a "
                "durable fact. Writes ONLY to your own memory, never the owner's. "
                "Call when the user clearly states a preference or you learn "
                "something durable — never speculate."
            ),
            parameters=[
                ToolParameter(
                    name="op",
                    type="string",
                    description="`add` for a new note, `edit` to revise an existing one.",
                    enum=["add", "edit"],
                    required=True,
                ),
                ToolParameter(
                    name="text",
                    type="string",
                    description="The note, in the user's own words where possible. ≤ 240 chars.",
                    required=True,
                ),
                ToolParameter(
                    name="target_id",
                    type="string",
                    description="Existing entry id (form `m_xxx`). Required for `edit`.",
                    required=False,
                ),
                ToolParameter(
                    name="reason",
                    type="string",
                    description="Optional one-line note recorded in the memory log.",
                    required=False,
                ),
            ],
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        # mastery-only: deeptutor.services.partners.interaction was removed
        return None


class PartnerSearchTool(BaseTool):
    """Keyword-search the partner's own past conversations (all sessions).
    Partner-only; force-mounted by the partner runtime."""

    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="partner_search",
            description=(
                "Search your past conversations with this person by keyword. "
                "Returns matching message snippets with their session and time. "
                "Use it to recall what you discussed before when memory isn't enough."
            ),
            parameters=[
                ToolParameter(
                    name="query",
                    type="string",
                    description="Keyword or phrase to search for (case-insensitive).",
                    required=True,
                ),
                ToolParameter(
                    name="limit",
                    type="integer",
                    description="Max snippets to return (default 30, max 100).",
                    required=False,
                ),
            ],
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        # mastery-only: deeptutor.services.partners.sessions was removed
        return None


__all__ = [
    "PARTNER_BUILTIN_TOOL_NAMES",
    "PartnerMemorizeTool",
    "PartnerReadTool",
    "PartnerSearchTool",
]
