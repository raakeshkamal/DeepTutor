"""Path resolution for the single local workspace.

Everything lives under ``<runtime-home>/data`` so a deployment has one tree
to mount and back up:

* ``data/user``   — the workspace (admin scope root is ``data/``)
* ``data/system`` — deployment state and the per-owner secrets of
  :func:`get_owner_secrets_dir`. Never mounted into the sandbox runner.

Deployment-wide paths are read per call so a monkey-patched root (tests) or a
``--home`` switch after import is honoured.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
import stat
from pathlib import Path
from typing import Iterator

from deeptutor.runtime.home import get_runtime_home
from deeptutor.services.path_service import PathService

from .models import LOCAL_ADMIN_ID, LOCAL_ADMIN_USERNAME, CurrentUser, UserScope

PROJECT_ROOT = get_runtime_home()
ADMIN_WORKSPACE_ROOT = PROJECT_ROOT / "data"
SYSTEM_ROOT = ADMIN_WORKSPACE_ROOT / "system"
USER_SECRETS_DIRNAME = "user-secrets"

_path_services: dict[str, PathService] = {}


def admin_scope() -> UserScope:
    return UserScope(
        kind="admin", user_id=LOCAL_ADMIN_ID, root=ADMIN_WORKSPACE_ROOT.resolve()
    )


def local_admin_user() -> CurrentUser:
    return CurrentUser(
        id=LOCAL_ADMIN_ID,
        username=LOCAL_ADMIN_USERNAME,
        role="admin",
        scope=admin_scope(),
    )


def get_path_service_for_scope(scope: UserScope) -> PathService:
    key = scope.cache_key
    service = _path_services.get(key)
    if service is None:
        service = PathService(workspace_root=scope.root)
        _path_services[key] = service
    return service


def get_admin_path_service() -> PathService:
    return get_path_service_for_scope(admin_scope())


def get_account_path_service() -> PathService:
    return get_admin_path_service()


def get_current_path_service() -> PathService:
    from deeptutor.services.workspace.context import scoped_path_service

    return scoped_path_service(get_account_path_service())


def _resolve_owner() -> tuple[str, PathService]:
    return LOCAL_ADMIN_ID, get_admin_path_service()


def get_owner_path_service() -> PathService:
    """Resolve to the root of the human account that owns the current scope."""
    return _resolve_owner()[1]


def current_owner_id() -> str:
    """Id of the account owning the current scope."""
    return LOCAL_ADMIN_ID


