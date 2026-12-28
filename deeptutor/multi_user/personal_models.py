"""Owner-side model catalog helpers (single-user: the local catalog)."""

from __future__ import annotations

from typing import Any

from deeptutor.services.config.model_catalog import ModelCatalogService

from .paths import get_owner_path_service


def owner_catalog_service() -> ModelCatalogService:
    """Model catalog for the local workspace owner (the deployment catalog)."""
    return ModelCatalogService.get_instance(
        get_owner_path_service().get_settings_file("model_catalog")
    )


def merge_personal_llm_profiles(catalog: dict[str, Any]) -> dict[str, Any]:
    """Single-user: no per-user profiles to merge; return the catalog as-is."""
    return catalog


def personal_llm_rows() -> list[dict[str, Any]]:
    return []


__all__ = ["merge_personal_llm_profiles", "owner_catalog_service", "personal_llm_rows"]
