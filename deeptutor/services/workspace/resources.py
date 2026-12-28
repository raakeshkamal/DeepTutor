"""Workspace resource selections. Missing/null selections preserve legacy access.

Selections reference account-owned catalogs; they never contain credentials or
grant access to another account. Runtime consumers apply them after user grants.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

from deeptutor.services.workspace.models import WorkspaceError


class WorkspaceResources(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_bases: list[StrictStr] | None = Field(default=None, max_length=1000)

    @field_validator("knowledge_bases")
    @classmethod
    def clean_ids(cls, values):
        if values is None:
            return None
        if any(not value.strip() or len(value) > 512 for value in values):
            raise ValueError("Resource IDs must contain 1 to 512 characters.")
        return list(dict.fromkeys(value.strip() for value in values))


def current_resources() -> WorkspaceResources:
    from deeptutor.services.workspace import get_content_workspace_service
    from deeptutor.services.workspace.context import get_workspace_scope

    scope = get_workspace_scope()
    if scope is None:
        return WorkspaceResources()
    service = get_content_workspace_service()
    workspace_id = scope.workspace_id or service._builtin_id("general")
    row = next((r for r in service._catalog() if r["workspace_id"] == workspace_id), None)
    # Old/default stores need no registration or migration to keep working.
    if row is None:
        if scope.workspace_id:
            raise WorkspaceError("Workspace not found.")
        return WorkspaceResources()
    return WorkspaceResources.model_validate(row.get("resources") or {})


def validate_resources(value, *, previous=None, workspace_id="") -> dict:
    policy = WorkspaceResources.model_validate(value or {}).model_dump()
    catalog = resource_catalog(workspace_id=workspace_id)
    for kind, selected in policy.items():
        if selected is None:
            continue
        known = {item["id"] for item in catalog[kind]}
        # Preserve stale references when editing unrelated settings. A missing
        # resource stays missing; its name must never bind to another origin.
        known.update((previous or {}).get(kind) or [])
        if set(selected) - known:
            raise WorkspaceError(f"Unknown or inaccessible {kind} resource.")
    return policy


def resource_catalog(*, workspace_id: str = "") -> dict:
    del workspace_id
    from deeptutor.services.workspace.knowledge import knowledge_catalog

    return {"knowledge_bases": knowledge_catalog()}


def resource_usage(kind: str, resource_id: str) -> list[dict]:
    """Account-local impact preview for library edits and deletion."""
    from deeptutor.services.workspace import get_content_workspace_service
    from deeptutor.services.workspace.knowledge import (
        canonical_kb_id,
        move_aliases,
        parse_kb_id,
    )

    if kind != "knowledge_bases":
        raise WorkspaceError("Unknown resource type.")
    rows = get_content_workspace_service().list_workspaces()
    result = []
    for row in rows:
        if row["kind"] == "system":
            continue
        selected = (row.get("resources") or {}).get(kind)
        uses = selected is None or resource_id in selected
        if selected is None:
            parsed = parse_kb_id(resource_id)
            origin = "" if row["kind"] == "general" else row["workspace_id"]
            uses = (
                parsed is None
                or parsed[0] == origin
                or any(
                    (old := parse_kb_id(previous_id)) is not None
                    and old[0] == origin
                    and canonical_kb_id(previous_id) == canonical_kb_id(resource_id)
                    for previous_id in move_aliases()
                )
            )
        if uses:
            result.append(
                {"workspace_id": row["workspace_id"], "display_name": row["display_name"]}
            )
    return result


def knowledge_migration_blockers(source_id: str) -> list[str]:
    """Folder moves preserve identity; aggregate KB moves need unbound references."""
    from deeptutor.services.workspace import get_content_workspace_service

    prefix = f"workspace:{source_id}:kb:" if source_id else "account:kb:"
    names = [
        row["display_name"]
        for row in get_content_workspace_service()._catalog()
        if any(
            rid.startswith(prefix)
            for rid in (row.get("resources") or {}).get("knowledge_bases") or []
        )
    ]
    if not names:
        return []
    return [
        "Knowledge bases are assigned to workspaces: "
        + ", ".join(names)
        + ". Remove these assignments before moving the catalog, or export a copy."
    ]
