"""Single-user model access helpers.

There are no per-account grants: the local admin manages and sees the whole
model catalog.
"""

from __future__ import annotations

from typing import Any


def redacted_model_access(user_id: str | None = None) -> dict[str, list[dict[str, Any]]]:
    del user_id
    return {"llm": []}


def has_capability_access(capability: str, user_id: str | None = None) -> bool:
    del capability, user_id
    return True


def apply_allowed_llm_selection(
    selection: dict[str, Any] | None,
) -> dict[str, Any] | None:
    return selection


def allowed_llm_options() -> dict[str, Any]:
    from deeptutor.services.config import get_model_catalog_service
    from deeptutor.services.model_selection import list_llm_options

    return list_llm_options(get_model_catalog_service().load())
