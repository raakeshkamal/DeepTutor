"""Single-user tool and exec access: nothing is gated per account."""

from __future__ import annotations


def allowed_optional_tools() -> set[str] | None:
    return None


def exec_override() -> bool | None:
    return None


def combine_whitelists(caller: set[str] | None, user: set[str] | None) -> set[str] | None:
    """Intersect two optional whitelists; None = unrestricted."""
    if caller is None:
        return user
    if user is None:
        return caller
    return caller & user


__all__ = ["allowed_optional_tools", "combine_whitelists", "exec_override"]
