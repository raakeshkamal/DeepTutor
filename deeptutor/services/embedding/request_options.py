"""Shared request-option decisions for embedding transports."""

from __future__ import annotations

from deeptutor.services.config.embedding_endpoint import canonical_embedding_provider_name


def should_send_embedding_dimensions(
    *,
    binding: str | None,
    model: str | None,
    dimension: int | None,
    send_dimensions: bool | None,
) -> bool:
    """Apply DeepTutor's tri-state `dimensions` request policy.

    Explicit user choices always win. In automatic mode, OpenAI-compatible
    transports send dimensions for the model families DeepTutor knows about.
    """
    del binding
    if not dimension:
        return False
    if send_dimensions is True:
        return True
    if send_dimensions is False:
        return False

    lowered = str(model or "").strip().lower()
    return (
        lowered.startswith("text-embedding-3")
        or "qwen3-embedding" in lowered
        or "qwen3-vl-embedding" in lowered
    )


__all__ = ["should_send_embedding_dimensions"]
