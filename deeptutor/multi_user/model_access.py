"""Single-user model access helpers.

There are no per-account grants: the local admin manages and sees the whole
model catalog.
"""

from __future__ import annotations

from typing import Any


def allowed_llm_options() -> dict[str, Any]:
    from deeptutor.services.config import get_model_catalog_service
    from deeptutor.services.model_selection import list_llm_options

    return list_llm_options(get_model_catalog_service().load())
