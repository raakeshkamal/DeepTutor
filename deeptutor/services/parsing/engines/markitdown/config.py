"""markitdown engine config (read-side adapter over the v2 settings slice)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MarkItDownConfig:
    """No engine-specific knobs: the markitdown slice is reserved."""


def resolve_markitdown_config() -> MarkItDownConfig:
    return MarkItDownConfig()


__all__ = ["MarkItDownConfig", "resolve_markitdown_config"]
