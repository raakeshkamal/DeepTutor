"""Single-user context: every request acts as the local admin."""

from __future__ import annotations

from typing import Any

from .models import CurrentUser
from .paths import local_admin_user


def set_current_user(user: CurrentUser) -> None:
    """Retained for call sites that pin stored work to its owner."""
    del user
    return None


def reset_current_user(token: Any = None) -> None:
    del token
    return None


def get_current_user() -> CurrentUser:
    return local_admin_user()


def get_current_user_or_none() -> CurrentUser:
    return local_admin_user()
