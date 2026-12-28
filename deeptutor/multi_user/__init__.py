"""Single-user workspace identity, paths, and knowledge-base access shims.

Consolidated from the old multi_user package (models, paths, context,
tool/model access, knowledge access, personal models) into one module.
"""

from __future__ import annotations

# --- models ---
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

ScopeKind = Literal["admin"]

LOCAL_ADMIN_ID = "local-admin"
LOCAL_ADMIN_USERNAME = "local"


@dataclass(frozen=True, slots=True)
class UserScope:
    kind: ScopeKind
    user_id: str
    root: Path

    @property
    def cache_key(self) -> str:
        return f"{self.kind}:{self.user_id}:{self.root.resolve()}"


@dataclass(frozen=True, slots=True)
class CurrentUser:
    id: str
    username: str
    role: str
    scope: UserScope

    @property
    def is_admin(self) -> bool:
        return True

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "role": self.role,
            "is_admin": self.is_admin,
        }


@dataclass(frozen=True, slots=True)
class KnowledgeResource:
    id: str
    name: str
    base_dir: Path
    source: Literal["admin", "user"]
    assigned: bool = False
    read_only: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def physical_name(self) -> str:
        return self.name

# --- paths ---
from contextlib import contextmanager
import os
import stat
from pathlib import Path
from typing import Iterator

from deeptutor.runtime.home import get_runtime_home
from deeptutor.services.path_service import PathService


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

# --- context ---
from typing import Any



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

# --- tool_access ---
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

# --- knowledge_access ---
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from deeptutor.knowledge.manager import KnowledgeBaseManager

from deeptutor.core.errors import AccessError
from deeptutor.knowledge.kb_types import SUBAGENT_KB_TYPE
from deeptutor.knowledge.manifest import (
    MANIFEST_NOTE_LIMIT,
    KbManifest,
    build_manifest,
    document_root,
)


ADMIN_PREFIX = "admin:kb:"
USER_PREFIX = "user:kb:"
DEFAULT_KB_ALIASES = {"", "default", "current", "selected"}


@lru_cache(maxsize=128)
def _manager_for(base_dir: str) -> KnowledgeBaseManager:
    from deeptutor.modules.catalog import require_module

    require_module("knowledge")
    from deeptutor.knowledge.manager import KnowledgeBaseManager

    return KnowledgeBaseManager(base_dir=base_dir)


def current_kb_base_dir() -> Path:
    from deeptutor.services.workspace.knowledge import library_request

    paths = get_account_path_service() if library_request.get() else get_current_path_service()
    return paths.get_knowledge_bases_root()


def admin_kb_base_dir() -> Path:
    return get_admin_path_service().get_knowledge_bases_root()


def current_kb_manager() -> KnowledgeBaseManager:
    return _manager_for(str(current_kb_base_dir().resolve()))


def account_kb_manager() -> KnowledgeBaseManager:
    """The account library, even when the request is workspace-scoped."""
    paths = get_account_path_service()
    return _manager_for(str(paths.get_knowledge_bases_root().resolve()))


def _strip_resource_prefix(value: str) -> tuple[str | None, str]:
    raw = str(value or "").strip()
    if raw.startswith(ADMIN_PREFIX):
        return "admin", raw[len(ADMIN_PREFIX) :]
    if raw.startswith(USER_PREFIX):
        return "user", raw[len(USER_PREFIX) :]
    return None, raw


def resolve_kb(kb_ref: str, *, require_write: bool = False) -> KnowledgeResource:
    from deeptutor.services.workspace.context import current_workspace_id
    from deeptutor.services.workspace.knowledge import (
        canonical_kb_id,
        learning_source_kbs,
        library_request,
        parse_kb_id,
        qualified_kb_id,
        resolve_qualified,
        resolve_selected,
    )
    from deeptutor.services.workspace.resources import current_resources

    if not require_write and kb_ref in learning_source_kbs.get():
        return resolve_qualified(kb_ref)
    selected = None if library_request.get() else current_resources().knowledge_bases
    if selected is not None:
        return resolve_selected(kb_ref, selected, require_write=require_write)
    if parse_kb_id(kb_ref) is not None or canonical_kb_id(kb_ref) != kb_ref:
        return resolve_qualified(kb_ref, require_write=require_write)
    if kb_ref and not kb_ref.startswith((ADMIN_PREFIX, USER_PREFIX)):
        previous_id = qualified_kb_id(kb_ref, current_workspace_id())
        if canonical_kb_id(previous_id) != previous_id:
            return resolve_qualified(previous_id, require_write=require_write)
    return _resolve_kb(kb_ref, require_write=require_write)


def _resolve_kb(kb_ref: str, *, require_write: bool = False) -> KnowledgeResource:
    del require_write
    _requested_source, name = _strip_resource_prefix(kb_ref)
    manager = current_kb_manager()
    resolved = _resolve_default_or_name(manager, name)
    return KnowledgeResource(
        id=f"admin:kb:{resolved}",
        name=resolved,
        base_dir=current_kb_base_dir(),
        source="admin",
        assigned=False,
        read_only=False,
    )


def _resolve_default_or_name(manager: KnowledgeBaseManager, name: str) -> str:
    requested = str(name or "").strip()
    names = manager.list_knowledge_bases()
    if requested and requested in names:
        return requested
    if requested.lower() in DEFAULT_KB_ALIASES:
        default_kb = manager.get_default()
        if default_kb and default_kb in names:
            return default_kb
        raise AccessError(status_code=404, detail="No default knowledge base is configured")
    raise AccessError(status_code=404, detail=f"Knowledge base '{requested}' not found")


def manager_for_resource(resource: KnowledgeResource) -> KnowledgeBaseManager:
    return _manager_for(str(resource.base_dir.resolve()))


def list_visible_knowledge_bases() -> list[dict[str, Any]]:
    from deeptutor.services.workspace.context import current_workspace_id
    from deeptutor.services.workspace.knowledge import (
        canonical_kb_id,
        knowledge_catalog,
        library_request,
        library_viewer,
        move_aliases,
        parse_kb_id,
    )
    from deeptutor.services.workspace.resources import current_resources

    if library_request.get():
        viewer = library_viewer.get()
        catalog_rows = knowledge_catalog()
        if viewer is None:
            return catalog_rows
        return [item for item in catalog_rows if item["workspace_id"] == viewer]
    selected = current_resources().knowledge_bases
    if selected is None:
        own = _list_visible_knowledge_bases()
        origin = current_workspace_id()
        moved_refs = {
            canonical_kb_id(old_id)
            for old_id in move_aliases()
            if (parsed := parse_kb_id(old_id)) is not None and parsed[0] == origin
        }
        if not moved_refs:
            return _with_account_subagents(own, origin=origin)
        catalog = {item["id"]: item for item in knowledge_catalog()}
        existing = {item["id"] for item in own}
        return _with_account_subagents(
            own + [catalog[rid] for rid in sorted(moved_refs - existing) if rid in catalog],
            origin=origin,
        )
    catalog = {item["id"]: item for item in knowledge_catalog()}
    return [
        catalog[rid]
        for rid in dict.fromkeys(canonical_kb_id(ref) for ref in selected)
        if rid in catalog
    ]


def _with_account_subagents(items: list[dict[str, Any]], *, origin: str) -> list[dict[str, Any]]:
    """Add account-level agent connectors while preserving KB isolation."""
    if not origin:
        return items
    existing = {item["id"] for item in items}
    result = list(items)
    manager = account_kb_manager()
    for name in manager.list_knowledge_bases():
        meta = manager.get_metadata(name)
        if not isinstance(meta, dict) or meta.get("type") != SUBAGENT_KB_TYPE:
            continue
        rid = f"account:kb:{name}"
        if rid in existing:
            continue
        result.append(
            {
                "id": rid,
                "name": name,
                "source": "admin",
                "assigned": False,
                "read_only": False,
                "provenance_label": "Account library",
            }
        )
    return result


def _list_visible_knowledge_bases() -> list[dict[str, Any]]:
    manager = current_kb_manager()
    return [
        {
            "id": f"admin:kb:{name}",
            "name": name,
            "source": "admin",
            "assigned": False,
            "read_only": False,
            "provenance_label": "Admin workspace",
        }
        for name in manager.list_knowledge_bases()
    ]


def assert_writable(kb_ref: str) -> KnowledgeResource:
    return resolve_kb(kb_ref, require_write=True)


def resolve_for_rag(kb_ref: str | None) -> KnowledgeResource | None:
    if not kb_ref:
        return None
    return resolve_kb(kb_ref, require_write=False)


def resolve_kb_manifest(
    kb_ref: str | None,
    *,
    limit: int = MANIFEST_NOTE_LIMIT,
    pattern: str = "",
) -> KbManifest | None:
    """Access-checked document inventory for kb_ref (None if inaccessible)."""
    if not kb_ref:
        return None
    try:
        resource = resolve_kb(str(kb_ref), require_write=False)
    except AccessError:
        return None
    manager = _manager_for(str(resource.base_dir.resolve()))
    entry = manager.get_kb_entry(resource.name)
    if entry is None:
        return None
    return build_manifest(
        name=resource.name,
        kb_dir=resource.base_dir / resource.name,
        entry=entry,
        limit=limit,
        pattern=pattern,
    )


def resolve_kb_document_path(kb_ref: str | None, rel_path: str) -> Path | None:
    """Access-checked path to one document inside kb_ref."""
    if not kb_ref or not str(rel_path or "").strip():
        return None
    try:
        resource = resolve_kb(str(kb_ref), require_write=False)
    except AccessError:
        return None
    manager = _manager_for(str(resource.base_dir.resolve()))
    entry = manager.get_kb_entry(resource.name)
    if entry is None:
        return None
    root = document_root(resource.base_dir / resource.name, entry)
    if root is None or not root.is_dir():
        return None
    try:
        resolved_root = root.resolve()
        candidate = (root / str(rel_path).strip()).resolve()
    except OSError:
        return None
    if not candidate.is_relative_to(resolved_root) or not candidate.is_file():
        return None
    return candidate

# --- model_access ---
from typing import Any


def allowed_llm_options() -> dict[str, Any]:
    from deeptutor.services.config import get_model_catalog_service
    from deeptutor.services.model_selection import list_llm_options

    return list_llm_options(get_model_catalog_service().load())

# --- personal_models ---
from typing import Any

from deeptutor.services.config.model_catalog import ModelCatalogService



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
