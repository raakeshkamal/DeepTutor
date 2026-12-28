"""
Knowledge Base API Router
=========================

Handles knowledge base CRUD operations, file uploads, and initialization.
"""

import asyncio
from contextlib import contextmanager
from datetime import datetime
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import shutil
import traceback
from typing import Annotated, Any
from uuid import uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from deeptutor.api.utils.progress_broadcaster import ProgressBroadcaster
from deeptutor.api.utils.task_log_stream import capture_task_logs, get_task_stream_manager
from deeptutor.core.errors import AccessError
from deeptutor.knowledge.add_documents import (
    DocumentAdder,
    hashes_for_indexed_files,
    remove_raw_document,
)
from deeptutor.knowledge.initializer import KnowledgeBaseInitializer
from deeptutor.knowledge.kb_types import is_connected_kb, supports_local_raw_files
from deeptutor.knowledge.manager import KnowledgeBaseManager
from deeptutor.knowledge.naming import validate_knowledge_base_name
from deeptutor.knowledge.progress_tracker import ProgressStage, ProgressTracker
from deeptutor.logging import PROCESS_LOG_PRIVATE_ATTR
from deeptutor.multi_user.context import (
    get_current_user,
    get_current_user_or_none,
    reset_current_user,
    set_current_user,
)
from deeptutor.multi_user.knowledge_access import (
    assert_writable,
    current_kb_base_dir,
    current_kb_manager,
    manager_for_resource,
    resolve_kb,
)
from deeptutor.multi_user.knowledge_access import (
    list_visible_knowledge_bases as list_visible_kb_access,
)
from deeptutor.services.config import PROJECT_ROOT, load_config_with_main
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.rag.factory import (
    DEFAULT_PROVIDER,
    LIGHTRAG_PROVIDER,
    PAGEINDEX_OSS_PROVIDER,
    PAGEINDEX_PROVIDER,
    normalize_provider_name,
    provider_uses_embedding_versions,
)
from deeptutor.services.rag.linked_kb import (
    LINKABLE_PROVIDERS,
    assert_path_allowed,
)
from deeptutor.services.rag.visual_assets import VisualAssetStore
from deeptutor.services.workspace.knowledge import workspace_id_for_kb_base_dir
from deeptutor.services.workspace.models import WorkspaceError
from deeptutor.utils.document_extractor import (
    MAX_EXTRACTED_CHARS_PER_DOC,
    DocumentExtractionError,
    extract_text_from_path,
    extract_text_from_path_isolated,
)
from deeptutor.utils.document_validator import DocumentValidator
from deeptutor.utils.error_utils import format_exception_message
from deeptutor.utils.file_types import FileTypeRouter


# --- merged from deeptutor.api.utils.task_id_manager ---

from datetime import datetime, timedelta
import logging
import threading
from typing import Optional
import uuid



class TaskIDManager:
    """Singleton class for managing task IDs"""

    _MAX_COMPLETED_TASKS = 256

    _instance: Optional["TaskIDManager"] = None
    _lock = threading.Lock()
    _task_ids: dict[str, str] = {}  # task_key -> task_id
    _task_metadata: dict[str, dict] = {}  # task_id -> metadata

    @classmethod
    def get_instance(cls) -> "TaskIDManager":
        """Get singleton instance"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def generate_task_id(self, task_type: str, task_key: str) -> str:
        """
        Generate unique ID for task

        Args:
            task_type: Task type (e.g., 'kb_init', 'kb_upload', 'question_gen', 'solve', 'research')
            task_key: Task unique identifier (e.g., knowledge base name, question ID, etc.)

        Returns:
            Task ID (format: {task_type}_{timestamp}_{uuid})
        """
        self.cleanup_old_tasks()
        with self._lock:
            # If task already exists, return existing ID
            if task_key in self._task_ids:
                return self._task_ids[task_key]

            # Generate new ID
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            unique_id = str(uuid.uuid4())[:8]
            task_id = f"{task_type}_{timestamp}_{unique_id}"

            # Save mapping and metadata
            self._task_ids[task_key] = task_id
            self._task_metadata[task_id] = {
                "task_type": task_type,
                "task_key": task_key,
                "created_at": datetime.now().isoformat(),
                "status": "running",
            }

            return task_id

    def get_task_id(self, task_key: str) -> str | None:
        """Get task ID"""
        with self._lock:
            return self._task_ids.get(task_key)

    def update_task_status(self, task_id: str, status: str, **kwargs):
        """Update task status"""
        with self._lock:
            if task_id in self._task_metadata:
                self._task_metadata[task_id]["status"] = status
                self._task_metadata[task_id].update(kwargs)
                if status in ["completed", "error", "cancelled"]:
                    self._task_metadata[task_id]["finished_at"] = datetime.now().isoformat()

    def get_task_metadata(self, task_id: str) -> dict | None:
        """Get task metadata"""
        with self._lock:
            return self._task_metadata.get(task_id, {}).copy()

    def cleanup_old_tasks(self, max_age_hours: int = 24):
        """Clean up old tasks (completed tasks older than specified hours)"""
        with self._lock:
            cutoff = datetime.now() - timedelta(hours=max_age_hours)

            to_remove = []
            for task_id, metadata in self._task_metadata.items():
                if metadata.get("status") in ["completed", "error", "cancelled"]:
                    finished_at = metadata.get("finished_at")
                    if finished_at:
                        try:
                            finished_time = datetime.fromisoformat(finished_at)
                            if finished_time < cutoff:
                                to_remove.append(task_id)
                        except Exception:
                            logger.warning("Failed to parse finished_at for task %s", task_id)

            for task_id in to_remove:
                metadata = self._task_metadata.pop(task_id, {})
                task_key = metadata.get("task_key")
                if task_key:
                    self._task_ids.pop(task_key, None)

            completed = sorted(
                (
                    (str(metadata.get("finished_at") or ""), task_id)
                    for task_id, metadata in self._task_metadata.items()
                    if metadata.get("status") in ["completed", "error", "cancelled"]
                )
            )
            overflow = len(completed) - self._MAX_COMPLETED_TASKS
            for _, task_id in completed[: max(0, overflow)]:
                metadata = self._task_metadata.pop(task_id, {})
                task_key = metadata.get("task_key")
                if task_key:
                    self._task_ids.pop(task_key, None)

# Initialize logger with config
config = load_config_with_main("main.yaml", PROJECT_ROOT)
log_dir = config.get("paths", {}).get("user_log_dir") or config.get("logging", {}).get("log_dir")
logger = logging.getLogger(__name__)

router = APIRouter()

_DEFAULT_EXTRACT_TEXT_FROM_PATH = extract_text_from_path

# Constants for byte conversions
BYTES_PER_GB = 1024**3
BYTES_PER_MB = 1024**2


def format_bytes_human_readable(size_bytes: int) -> str:
    """Format bytes into human-readable string (GB, MB, or bytes)."""
    if size_bytes >= BYTES_PER_GB:
        return f"{size_bytes / BYTES_PER_GB:.1f} GB"
    elif size_bytes >= BYTES_PER_MB:
        return f"{size_bytes / BYTES_PER_MB:.1f} MB"
    else:
        return f"{size_bytes} bytes"


_kb_base_dir = PROJECT_ROOT / "data" / "knowledge_bases"
DEFAULT_KB_ALIASES = {"", "default", "current", "selected"}

# Lazy initialization
kb_manager = None


def get_kb_manager():
    """Get KnowledgeBaseManager instance (lazy init)"""
    if kb_manager is not None:
        return kb_manager
    return current_kb_manager()


def _overridden_kb_manager() -> KnowledgeBaseManager | None:
    """Return the legacy/test manager when the route-level getter is patched.

    Production multi-user access control goes through ``assert_writable`` and
    ``resolve_kb``. Older tests and single-module integrations patch
    ``get_kb_manager`` directly, so we keep that seam without weakening the
    normal write guard.
    """
    manager = get_kb_manager()
    if kb_manager is not None or manager is not current_kb_manager():
        return manager
    return None


def _current_kb_base_dir() -> Path:
    manager = _overridden_kb_manager()
    if manager is not None:
        return Path(manager.base_dir)
    return current_kb_base_dir()


def _writable_kb(kb_name: str) -> tuple[KnowledgeBaseManager, str, Path]:
    manager = _overridden_kb_manager()
    if manager is not None:
        resolved_name = _resolve_registered_kb_name(manager, kb_name)
        return manager, resolved_name, Path(manager.base_dir)
    resource = assert_writable(kb_name)
    return manager_for_resource(resource), resource.name, resource.base_dir


class KnowledgeBaseInfo(BaseModel):
    id: str | None = None
    name: str
    is_default: bool
    statistics: dict
    metadata: dict | None = None
    path: str | None = None
    status: str | None = None
    progress: dict | None = None
    source: str | None = None
    assigned: bool = False
    read_only: bool = False
    provenance_label: str | None = None
    available: bool = True


class SupportedFileTypesInfo(BaseModel):
    """Upload constraints exposed to the web client."""

    extensions: list[str]
    accept: str
    max_file_size_bytes: int
    allow_any_extension: bool = False


IMAGE_ACCEPT_MIME_TYPES = {
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
}


def _build_unique_task_id(task_type: str, task_key_prefix: str) -> str:
    task_manager = TaskIDManager.get_instance()
    task_key = f"{task_key_prefix}_{datetime.now().isoformat()}_{uuid4().hex[:8]}"
    return task_manager.generate_task_id(task_type, task_key)


def _mark_kb_queued_for_processing(
    manager: KnowledgeBaseManager,
    kb_name: str,
    task_id: str,
    message: str,
    *,
    status: str = "processing",
) -> None:
    """Flip an existing KB to a live processing status before its background task is dispatched.

    ``run_upload_processing_task`` only writes status once it starts running;
    without this pre-dispatch update the KB keeps reporting ``ready`` between
    the accepted upload/sync response and the task's first progress write.
    Mirrors the pre-dispatch update ``create_knowledge_base`` already does.
    ``stage`` must be a member of the frontend's ``LIVE_PROGRESS_STAGES`` set
    (web/lib/knowledge-helpers.ts).
    """
    manager.update_kb_status(
        name=kb_name,
        status=status,
        progress={
            "stage": "starting",
            "message": message,
            "percent": 0,
            "task_id": task_id,
            "timestamp": datetime.now().isoformat(),
        },
    )


def _save_zip_archive(
    file: UploadFile,
    sanitized_filename: str,
    target_dir: Path,
    allowed_extensions: set[str] | None,
) -> list[Path]:
    """Safely expand an uploaded ``.zip`` into ``target_dir``.

    The archive itself is never persisted; each member is validated and
    extracted via :func:`safe_extract_zip` (Zip Slip / zip-bomb / extension
    guards). Returns the list of written file paths.
    """
    import tempfile
    import zipfile

    from deeptutor.utils.archive_extractor import ArchiveTooLargeError, safe_extract_zip

    file.file.seek(0)
    max_size = DocumentValidator.MAX_FILE_SIZE
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            written = 0
            for chunk in iter(lambda: file.file.read(8192), b""):
                written += len(chunk)
                if written > max_size:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Archive '{sanitized_filename}' exceeds maximum size limit of "
                            f"{format_bytes_human_readable(max_size)}"
                        ),
                    )
                tmp.write(chunk)

        try:
            result = safe_extract_zip(
                tmp_path, target_dir, allowed_extensions=allowed_extensions or set()
            )
        except ArchiveTooLargeError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Rejected archive '{sanitized_filename}': {exc}",
            ) from exc
        except zipfile.BadZipFile as exc:
            raise HTTPException(
                status_code=400,
                detail=f"'{sanitized_filename}' is not a valid zip archive.",
            ) from exc
        except FileExistsError as exc:
            # The extractor refuses to replace a document the KB already holds.
            # Name the member only: the OS error carries the server's path.
            existing = Path(exc.filename or "").name or "a file"
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Archive '{sanitized_filename}' contains '{existing}', which is "
                    "already in this knowledge base. Rename it in the archive or "
                    "remove the existing document, then upload again."
                ),
            ) from exc

        if not result.extracted:
            raise HTTPException(
                status_code=400,
                detail=f"Archive '{sanitized_filename}' contained no supported files.",
            )
        return result.extracted
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


# Folder organization is purely a human-facing layout: folders are real
# subdirectories under ``raw/`` (no manifest, no retrieval effect). These
# helpers keep user-supplied relative paths safe before they touch the FS.
_BAD_PATH_CHARS = re.compile(r'[\\:*?"<>|\x00-\x1f]')


def _sanitize_path_segment(segment: str) -> str:
    """Sanitize a single folder/file path segment for safe FS use."""
    cleaned = _BAD_PATH_CHARS.sub("", segment).strip().strip(".")
    return cleaned[:128]


def _sanitize_rel_subdir(rel_path: str | None) -> str:
    """Return a safe POSIX relative subdir (folders only, no traversal).

    A leading/trailing or interior ``..``/absolute marker raises 400 so a
    crafted directory upload can never escape ``raw/``.
    """
    if not rel_path:
        return ""
    parts: list[str] = []
    for raw_seg in str(rel_path).replace("\\", "/").split("/"):
        seg = raw_seg.strip()
        if seg in ("", "."):
            continue
        if seg == "..":
            raise HTTPException(status_code=400, detail="Invalid folder path")
        safe = _sanitize_path_segment(seg)
        if safe:
            parts.append(safe)
    return "/".join(parts)


def _save_uploaded_files(
    files: list[UploadFile],
    target_dir: Path,
    allowed_extensions: set[str] | None = None,
    kb_name: str | None = None,
    rel_paths: list[str] | None = None,
    dest_subdir: str = "",
) -> tuple[list[str], list[str]]:
    """
    Save uploaded files to the local raw/ directory.

    """
    uploaded_files: list[str] = []
    uploaded_file_paths: list[str] = []
    written_file_paths: list[Path] = []

    try:
        for idx, file in enumerate(files):
            file_path = None
            original_filename = file.filename or "upload"
            try:
                sanitized_filename = DocumentValidator.validate_upload_safety(
                    original_filename,
                    _get_upload_file_size(file),
                    allowed_extensions=allowed_extensions,
                )
                file.filename = sanitized_filename

                # Directory uploads carry a relative path (folder/sub/file); the
                # folder portion is preserved under raw/ so nested structure is
                # kept verbatim. Single-file uploads have no rel path → root.
                rel = (
                    rel_paths[idx].replace("\\", "/")
                    if rel_paths and idx < len(rel_paths) and rel_paths[idx]
                    else ""
                )
                own_subdir = _sanitize_rel_subdir(rel.rsplit("/", 1)[0]) if "/" in rel else ""
                # A browser folder pick reports paths relative to the chosen
                # directory, so its ancestors are simply not in the payload.
                # dest_subdir is how the caller re-attaches the batch to the
                # place it belongs inside the KB (#866).
                subdir = "/".join(part for part in (dest_subdir, own_subdir) if part)
                dest_dir = target_dir / subdir if subdir else target_dir
                if subdir:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                rel_name = f"{subdir}/{sanitized_filename}" if subdir else sanitized_filename

                if Path(sanitized_filename).suffix.lower() == ".zip":
                    # Expand the archive in place; register each extracted
                    # member instead of the zip itself.
                    for dest in _save_zip_archive(
                        file, sanitized_filename, dest_dir, allowed_extensions
                    ):
                        written_file_paths.append(dest)
                        uploaded_files.append(dest.relative_to(target_dir).as_posix())
                        uploaded_file_paths.append(str(dest))
                    continue

                file_path = dest_dir / sanitized_filename
                max_size = DocumentValidator.MAX_FILE_SIZE
                written_bytes = 0

                file.file.seek(0)
                with open(file_path, "wb") as buffer:
                    for chunk in iter(lambda: file.file.read(8192), b""):
                        written_bytes += len(chunk)
                        if written_bytes > max_size:
                            size_str = format_bytes_human_readable(max_size)
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    f"File '{sanitized_filename}' exceeds maximum size "
                                    f"limit of {size_str}"
                                ),
                            )
                        buffer.write(chunk)

                DocumentValidator.validate_upload_safety(
                    sanitized_filename, written_bytes, allowed_extensions=allowed_extensions
                )
                written_file_paths.append(file_path)
                uploaded_files.append(rel_name)
                uploaded_file_paths.append(str(file_path))
            except Exception as e:
                if file_path and file_path.exists():
                    try:
                        os.unlink(file_path)
                    except OSError:
                        pass

                error_message = f"Validation failed for file '{original_filename}': {format_exception_message(e)}"
                logger.error(error_message, exc_info=True)
                raise HTTPException(status_code=400, detail=error_message) from e
    except Exception:
        for written_path in written_file_paths:
            if written_path.exists():
                try:
                    os.unlink(written_path)
                except OSError:
                    pass
        raise

    return uploaded_files, uploaded_file_paths


async def _save_uploaded_files_off_loop(
    files: list[UploadFile],
    target_dir: Path,
    allowed_extensions: set[str] | None = None,
    kb_name: str | None = None,
    rel_paths: list[str] | None = None,
    dest_subdir: str = "",
) -> tuple[list[str], list[str]]:
    """:func:`_save_uploaded_files` on a worker thread.

    That function blocks end to end — a chunked write of every uploaded byte
    and zip extraction for archive members. Called inline from an ``async def``
    route it held the event loop for the whole batch, so every other request
    — chat WebSockets included — stalled until the upload finished (#777).

    Safe to hand to a thread: it only touches ``UploadFile.file``, the plain
    ``SpooledTemporaryFile`` underneath, never the async ``UploadFile`` API.
    """
    return await asyncio.to_thread(
        _save_uploaded_files,
        files,
        target_dir,
        allowed_extensions=allowed_extensions,
        kb_name=kb_name,
        rel_paths=rel_paths,
        dest_subdir=dest_subdir,
    )


def _get_upload_file_size(file: UploadFile) -> int | None:
    """Best-effort byte size detection without consuming the uploaded stream."""
    try:
        current_position = file.file.tell()
        file.file.seek(0, os.SEEK_END)
        size = file.file.tell()
        file.file.seek(current_position)
        return size
    except Exception:
        return None


def _validate_upload_batch(
    files: list[UploadFile],
    allowed_extensions: set[str] | None = None,
    rel_paths: list[str] | None = None,
) -> list[dict[str, int | str | None]]:
    """Validate upload metadata before mutating KB state or writing any files."""
    validated: list[dict[str, int | str | None]] = []
    seen_names: set[str] = set()

    for idx, file in enumerate(files):
        original_filename = file.filename or "upload"
        size_bytes = _get_upload_file_size(file)
        try:
            sanitized_filename = DocumentValidator.validate_upload_safety(
                original_filename,
                size_bytes,
                allowed_extensions=allowed_extensions,
            )
        except Exception as e:
            error_message = (
                f"Validation failed for file '{original_filename}': {format_exception_message(e)}"
            )
            raise HTTPException(status_code=400, detail=error_message) from e

        rel = (
            rel_paths[idx].replace("\\", "/")
            if rel_paths and idx < len(rel_paths) and rel_paths[idx]
            else ""
        )
        subdir = _sanitize_rel_subdir(rel.rsplit("/", 1)[0]) if "/" in rel else ""
        duplicate_key = f"{subdir}/{sanitized_filename}" if subdir else sanitized_filename

        if duplicate_key in seen_names:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Duplicate filename after sanitization: '{duplicate_key}'. "
                    "Rename one of the files and try again."
                ),
            )

        seen_names.add(duplicate_key)
        validated.append(
            {
                "original_filename": original_filename,
                "sanitized_filename": sanitized_filename,
                "path": duplicate_key,
                "size_bytes": size_bytes,
            }
        )

    return validated


def _task_log(task_id: str, message: str, level: str = "info") -> None:
    manager = get_task_stream_manager()
    manager.ensure_task(task_id)
    manager.emit_log(task_id, message)

    log_method = getattr(logger, level, None)
    if callable(log_method):
        log_method(f"[{task_id}] {message}", extra={PROCESS_LOG_PRIVATE_ATTR: True})
    else:
        logger.info(f"[{task_id}] {message}", extra={PROCESS_LOG_PRIVATE_ATTR: True})


def _server_task_trace(task_id: str, trace: str) -> None:
    """Keep a traceback in server logs while excluding it from browser streams."""
    logger.error(
        "[%s] Stack trace:\n%s",
        task_id,
        trace,
        extra={PROCESS_LOG_PRIVATE_ATTR: True},
    )


def _exception_failure_metadata(exc: Exception) -> dict:
    """Extract stable, user-facing failure metadata from a typed exception."""
    metadata = {}
    error_code = getattr(exc, "code", None)
    retryable = getattr(exc, "retryable", None)
    if isinstance(error_code, str) and error_code:
        metadata["error_code"] = error_code
    if isinstance(retryable, bool):
        metadata["retryable"] = retryable
    return metadata


def _validate_registered_provider(raw_provider: str | None) -> str:
    """Resolve a requested provider to a known engine.

    Empty / legacy / unknown strings coerce to the default (so a stale config or
    a removed engine never selects a missing pipeline). Returning the real,
    canonical provider is what makes the per-KB lock meaningful: the upload route
    compares the requested provider against the KB's bound provider, so asking to
    add to a ``pageindex`` KB with ``llamaindex`` (or vice versa) is rejected.
    """
    return normalize_provider_name(raw_provider)


def _freeze_append_indexing(
    kb_name: str, base_dir: str | Path, provider: str, image_analysis: bool | None = None
) -> None:
    """Nothing to freeze: only the LlamaIndex engine remains."""
    return None


def _freeze_default_indexing_llm() -> None:
    """Nothing to freeze: only the LlamaIndex engine remains."""
    return None


def _assert_provider_ready(provider: str) -> None:
    """No engine needs credentials or optional packages on this branch."""
    return None


def _resolve_embedding_form(value, provider: str, entry: dict | None = None):
    from deeptutor.services.embedding.config import get_embedding_config
    from deeptutor.services.rag.embedding_binding import EMBEDDING_PROVIDERS, default_selection

    value = value if isinstance(value, str) else ""
    if provider not in EMBEDDING_PROVIDERS:
        if value:
            raise HTTPException(
                status_code=400,
                detail="This knowledge engine does not use a local embedding model.",
            )
        return None, None
    try:
        selection = (
            json.loads(value)
            if value
            else (entry or {}).get("embedding_selection") or default_selection()
        )
        if selection is None:
            return None, None  # Old clients keep the existing default behavior.
        if not isinstance(selection, dict) or not all(
            isinstance(selection.get(k), str) and selection[k] for k in ("profile_id", "model_id")
        ):
            raise ValueError("Select a configured embedding model.")
        selection = {k: selection[k] for k in ("profile_id", "model_id")}
        return selection, get_embedding_config(selection)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _resolve_registered_kb_name(manager: KnowledgeBaseManager, kb_name: str | None) -> str:
    """Resolve route-level default aliases to the configured default KB."""
    requested = str(kb_name or "").strip()
    kb_names = manager.list_knowledge_bases()
    if requested and requested in kb_names:
        return requested

    if requested.lower() in DEFAULT_KB_ALIASES:
        default_kb = manager.get_default()
        if default_kb and default_kb in kb_names:
            return default_kb
        raise HTTPException(status_code=404, detail="No default knowledge base is configured")

    raise HTTPException(status_code=404, detail=f"Knowledge base '{requested}' not found")


def _load_kb_entry_or_404(manager: KnowledgeBaseManager, kb_name: str) -> dict:
    manager.config = manager._load_config()
    kb_entry = manager.config.get("knowledge_bases", {}).get(kb_name)
    if kb_entry is None:
        raise HTTPException(status_code=404, detail=f"Knowledge base '{kb_name}' not found")
    return kb_entry


def _assert_not_connected_kb(kb_name: str, kb_entry: dict) -> None:
    """Block writes to connected KBs (Obsidian vaults, linked indexes).

    They are read-only pointers to the user's external files — we never write
    into or re-index them.
    """
    if is_connected_kb(kb_entry):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Knowledge base '{kb_name}' is connected to an external resource and is "
                "read-only. Local file operations and re-indexing are not available for it."
            ),
        )


def _assert_kb_writable_or_409(kb_name: str, kb_entry: dict) -> None:
    _assert_not_connected_kb(kb_name, kb_entry)
    if bool(kb_entry.get("needs_reindex", False)):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Knowledge base '{kb_name}' uses legacy index format and needs reindex "
                "before accepting incremental uploads."
            ),
        )


async def run_initialization_task(
    initializer: KnowledgeBaseInitializer,
    task_id: str,
    *,
    storage_workspace_id: str | None = None,
):
    """Background task for knowledge base initialization"""
    owner = getattr(initializer, "owner", None)
    if owner is not None and get_current_user_or_none() != owner:
        token = set_current_user(owner)
        try:
            return await run_initialization_task(
                initializer, task_id, storage_workspace_id=storage_workspace_id
            )
        finally:
            reset_current_user(token)

    # FastAPI runs BackgroundTasks after the create route has left its
    # workspace_context. Keep the selected storage scope for the parser,
    # indexer, config service, and final status write, including on failure.
    if storage_workspace_id is not None:
        from deeptutor.services.workspace.context import workspace_context
        from deeptutor.services.workspace.knowledge import library_request

        with workspace_context(storage_workspace_id):
            token = library_request.set(False)
            try:
                return await run_initialization_task(initializer, task_id)
            finally:
                library_request.reset(token)

    task_manager = TaskIDManager.get_instance()
    task_stream_manager = get_task_stream_manager()
    task_stream_manager.ensure_task(task_id)

    with capture_task_logs(task_id):
        try:
            if not initializer.progress_tracker:
                initializer.progress_tracker = ProgressTracker(
                    initializer.kb_name, initializer.base_dir
                )

            initializer.progress_tracker.task_id = task_id

            _task_log(task_id, f"Initializing knowledge base '{initializer.kb_name}'")

            await initializer.process_documents()
            _task_log(task_id, "Document processing complete")
            _task_log(task_id, "Finalizing initialization")
            indexed_count = len(
                FileTypeRouter.collect_supported_files(initializer.raw_dir, recursive=True)
            )
            from deeptutor.knowledge.indexing_run import load_run

            receipt = load_run(initializer.raw_dir.parent)
            if receipt and receipt.get("provider") == "llamaindex":
                indexed_count = sum(
                    doc.get("status") == "completed" for doc in receipt["documents"].values()
                )

            initializer.progress_tracker.update(
                ProgressStage.COMPLETED,
                message_key="Knowledge base initialization complete!",
                current=1,
                total=1,
                indexed_count=indexed_count,
                index_changed=True,
                index_action="create",
            )

            manager = get_kb_manager()
            manager.update_kb_status(
                name=initializer.kb_name,
                status="ready",
                progress={
                    "stage": "completed",
                    "message": "Knowledge base initialization complete!",
                    "percent": 100,
                    "current": 1,
                    "total": 1,
                    "task_id": task_id,
                    "timestamp": datetime.now().isoformat(),
                    "indexed_count": indexed_count,
                    "index_changed": True,
                    "index_action": "create",
                },
            )

            _task_log(
                task_id, f"Knowledge base '{initializer.kb_name}' initialized", level="success"
            )
            task_manager.update_task_status(task_id, "completed")
            task_stream_manager.emit_complete(
                task_id, f"Knowledge base '{initializer.kb_name}' initialization complete"
            )
        except Exception as e:
            import traceback as _tb

            error_msg = str(e)
            trace = _tb.format_exc()
            if getattr(initializer, "index_published", False):
                _task_log(
                    task_id,
                    "LightRAG index was published; final status bookkeeping will be reconciled.",
                    level="warning",
                )
                _server_task_trace(task_id, trace)
                task_manager.update_task_status(task_id, "completed")
                task_stream_manager.emit_complete(
                    task_id,
                    f"Knowledge base '{initializer.kb_name}' index published",
                )
                return
            failure_metadata = _exception_failure_metadata(e)

            _task_log(task_id, f"Initialization failed: {error_msg}", level="error")
            _server_task_trace(task_id, trace)

            task_manager.update_task_status(task_id, "error", error=error_msg)

            manager = get_kb_manager()
            manager.update_kb_status(
                name=initializer.kb_name,
                status="error",
                progress={
                    "stage": "error",
                    "message": f"Initialization failed: {error_msg}",
                    "percent": 0,
                    "error": error_msg,
                    **failure_metadata,
                    "task_id": task_id,
                    "timestamp": datetime.now().isoformat(),
                },
            )

            if initializer.progress_tracker:
                initializer.progress_tracker.update(
                    ProgressStage.ERROR,
                    message_key="Initialization failed: {{error}}",
                    message_params={"error": error_msg},
                    error=error_msg,
                    **failure_metadata,
                )
            task_stream_manager.emit_failed(task_id, error_msg, **failure_metadata)


async def run_upload_processing_task(
    kb_name: str,
    base_dir: str,
    uploaded_file_paths: list[str],
    task_id: str,
    rag_provider: str = None,
    owner=None,
    accepted_indexing_snapshot=None,
    storage_workspace_id: str | None = None,
):
    """Background task for processing uploaded files.

    Args:
        kb_name: Knowledge base name
        base_dir: Base directory for knowledge bases
        uploaded_file_paths: List of file paths to process
        rag_provider: RAG provider already matched against the KB binding
    """
    if owner is not None and get_current_user_or_none() != owner:
        token = set_current_user(owner)
        try:
            return await run_upload_processing_task(
                kb_name=kb_name,
                base_dir=base_dir,
                uploaded_file_paths=uploaded_file_paths,
                task_id=task_id,
                rag_provider=rag_provider,
                accepted_indexing_snapshot=accepted_indexing_snapshot,
                storage_workspace_id=storage_workspace_id,
            )
        finally:
            reset_current_user(token)

    if storage_workspace_id is not None:
        from deeptutor.services.workspace.context import workspace_context
        from deeptutor.services.workspace.knowledge import library_request

        with workspace_context(storage_workspace_id):
            token = library_request.set(False)
            try:
                return await run_upload_processing_task(
                    kb_name=kb_name,
                    base_dir=base_dir,
                    uploaded_file_paths=uploaded_file_paths,
                    task_id=task_id,
                    rag_provider=rag_provider,
                    accepted_indexing_snapshot=accepted_indexing_snapshot,
                )
            finally:
                library_request.reset(token)

    task_manager = TaskIDManager.get_instance()
    task_stream_manager = get_task_stream_manager()
    task_stream_manager.ensure_task(task_id)
    index_published = False

    progress_tracker = ProgressTracker(kb_name, Path(base_dir))
    progress_tracker.task_id = task_id

    with capture_task_logs(task_id):
        try:
            _task_log(task_id, f"Processing {len(uploaded_file_paths)} file(s) for KB '{kb_name}'")
            progress_tracker.update(
                ProgressStage.PROCESSING_DOCUMENTS,
                message_key="Validating {{count}} file(s)...",
                message_params={"count": len(uploaded_file_paths)},
                current=0,
                total=len(uploaded_file_paths),
            )

            adder = DocumentAdder(
                kb_name=kb_name,
                base_dir=base_dir,
                progress_tracker=progress_tracker,
                rag_provider=rag_provider,
                accepted_indexing_snapshot=accepted_indexing_snapshot,
            )

            # Staging blocks: a full-content hash per file, plus a copy for
            # anything not already under raw/. A BackgroundTasks entry declared
            # ``async def`` is awaited ON the event loop — starlette only routes
            # *sync* callables to its threadpool — so doing this inline stalled
            # every other request for the length of the batch (#777).
            staged_files = await asyncio.to_thread(
                adder.add_documents,
                uploaded_file_paths,
                allow_duplicates=False,
            )
            _task_log(task_id, f"Staged {len(staged_files)} new file(s)")
            progress_tracker.update(
                ProgressStage.PROCESSING_DOCUMENTS,
                message_key="Staged {{count}} new file(s)",
                message_params={"count": len(staged_files)},
                current=0,
                total=len(staged_files),
            )

            if not staged_files:
                _task_log(task_id, "No new files to process (all duplicates or invalid)")
                progress_tracker.update(
                    ProgressStage.COMPLETED,
                    message_key="No new files to process (all duplicates or invalid)",
                    current=0,
                    total=0,
                )
                task_manager.update_task_status(task_id, "completed")
                task_stream_manager.emit_complete(
                    task_id, "No new files to process (all duplicates or invalid)"
                )
                return

            index_result = await adder.process_new_documents(staged_files)
            _task_log(task_id, f"Indexed {index_result.processed_count} file(s)")

            if index_result.has_failures:
                failure_summary = index_result.failure_summary()
                error_msg = (
                    f"Indexed {index_result.processed_count}/{len(staged_files)} file(s); "
                    f"{index_result.failed_count} failed: {failure_summary}"
                )
                _task_log(task_id, error_msg, level="error")
                for failure in index_result.failures:
                    _task_log(
                        task_id,
                        f"Failed to index {failure.file_path.name}: {failure.error}",
                        level="error",
                    )
                progress_tracker.update(
                    ProgressStage.ERROR,
                    message_key="Processing failed: {{error}}",
                    message_params={"error": error_msg},
                    current=index_result.processed_count,
                    total=len(staged_files),
                    error=error_msg,
                    indexed_count=index_result.processed_count,
                    index_changed=index_result.processed_count > 0,
                    index_action="upload",
                )
                task_manager.update_task_status(task_id, "error", error=error_msg)
                task_stream_manager.emit_failed(
                    task_id,
                    error_msg,
                    details="\n".join(
                        f"{failure.file_path}: {failure.error}" for failure in index_result.failures
                    ),
                )
                return

            index_published = rag_provider == LIGHTRAG_PROVIDER and bool(
                index_result.processed_count
            )

            progress_tracker.update(
                ProgressStage.PROCESSING_DOCUMENTS,
                message_key="Saving metadata...",
                current=index_result.processed_count,
                total=len(staged_files),
            )
            adder.update_metadata(index_result.processed_count)

            num_processed = index_result.processed_count
            progress_tracker.update(
                ProgressStage.COMPLETED,
                message_key="Successfully processed {{count}} files!",
                message_params={"count": num_processed},
                current=num_processed,
                total=num_processed,
                indexed_count=num_processed,
                index_changed=num_processed > 0,
                index_action="upload",
            )

            _task_log(
                task_id, f"Processed {num_processed} file(s) for '{kb_name}'", level="success"
            )
            task_manager.update_task_status(task_id, "completed")
            task_stream_manager.emit_complete(
                task_id, f"Successfully processed {num_processed} files for '{kb_name}'"
            )
        except Exception as e:
            import traceback as _tb

            error_msg = f"Upload processing failed (KB '{kb_name}'): {e}"
            trace = _tb.format_exc()
            if index_published:
                _task_log(
                    task_id,
                    "LightRAG index changes were published; final upload bookkeeping "
                    "will be reconciled.",
                    level="warning",
                )
                _server_task_trace(task_id, trace)
                task_manager.update_task_status(task_id, "completed")
                task_stream_manager.emit_complete(
                    task_id, f"LightRAG changes for '{kb_name}' published"
                )
                return
            failure_metadata = _exception_failure_metadata(e)
            _task_log(task_id, error_msg, level="error")
            _server_task_trace(task_id, trace)

            task_manager.update_task_status(task_id, "error", error=error_msg)

            progress_tracker.update(
                ProgressStage.ERROR,
                message_key="Processing failed: {{error}}",
                message_params={"error": error_msg},
                error=error_msg,
                **failure_metadata,
            )
            task_stream_manager.emit_failed(task_id, error_msg, **failure_metadata)


@router.get("/knowledge-bases/health")
async def health_check():
    """Count registered KBs without constructing/probing the catalog (#1711)."""
    return await asyncio.to_thread(_knowledge_health)


def _knowledge_health():
    try:
        base_dir = current_kb_base_dir()
        config_file = base_dir / "kb_config.json"
        config_exists = config_file.exists()
        config = (
            json.loads(config_file.read_text(encoding="utf-8").strip() or "{}")
            if config_exists
            else {}
        )
        kb_count = len(config.get("knowledge_bases", {}))
        return {
            "status": "ok",
            "config_file": str(config_file),
            "config_exists": config_exists,
            "base_dir": str(base_dir),
            "base_dir_exists": base_dir.exists(),
            "knowledge_bases_count": kb_count,
        }
    except Exception as e:
        return {"status": "error", "error": str(e), "traceback": traceback.format_exc()}


# Model kinds an engine page is allowed to read/switch. ``vision`` is not a
# catalog service (it rides on the active chat model), so it is intentionally
# excluded here.
_ENGINE_MODEL_KINDS = ("llm", "embedding")


@router.get("/knowledge-bases/supported-file-types", response_model=SupportedFileTypesInfo)
async def get_supported_file_types():
    """Return the current upload policy so the web client stays in sync."""
    accepted = FileTypeRouter.accepted_upload_extensions()
    allow_any_extension = not accepted
    extensions = sorted(accepted)
    accept_items = (
        []
        if allow_any_extension
        else extensions
        + [
            mime
            for extension, mime in sorted(IMAGE_ACCEPT_MIME_TYPES.items())
            if extension in FileTypeRouter.IMAGE_EXTENSIONS
        ]
    )
    return SupportedFileTypesInfo(
        extensions=extensions,
        accept=",".join(dict.fromkeys(accept_items)),
        max_file_size_bytes=DocumentValidator.MAX_FILE_SIZE,
        allow_any_extension=allow_any_extension,
    )


def _resource_knowledge_bases() -> list[KnowledgeBaseInfo]:
    result = []
    for access in list_visible_kb_access():
        try:
            resource = resolve_kb(access["id"])
            info = manager_for_resource(resource).get_info(resource.name, refresh_config=False)
            result.append(
                KnowledgeBaseInfo(
                    **{
                        **info,
                        "id": resource.id,
                        "name": resource.name,
                        "is_default": info.get("is_default", False),
                        "statistics": info.get("statistics", {}),
                        "source": resource.source,
                        "assigned": resource.assigned,
                        "read_only": resource.read_only,
                        "provenance_label": access.get("provenance_label", ""),
                    }
                )
            )
        except (HTTPException, ValueError, OSError):
            result.append(
                KnowledgeBaseInfo(
                    id=access["id"],
                    name=access["name"],
                    is_default=False,
                    statistics={},
                    status="unavailable",
                    available=False,
                    read_only=access.get("read_only", False),
                    provenance_label=access.get("provenance_label", ""),
                )
            )
    return result


@router.get("/knowledge-bases", response_model=list[KnowledgeBaseInfo])
async def list_knowledge_bases():
    """Disk probes must not block the async worker or its other requests (#1711)."""
    return await asyncio.to_thread(_list_knowledge_bases)


def _list_knowledge_bases():
    """List all available knowledge bases with their details."""
    from deeptutor.services.workspace.context import current_workspace_id
    from deeptutor.services.workspace.knowledge import library_request
    from deeptutor.services.workspace.resources import current_resources

    if (
        library_request.get()
        or current_resources().knowledge_bases is not None
        or current_workspace_id()
    ):
        return _resource_knowledge_bases()
    try:
        manager = get_kb_manager()
        kb_names = manager.list_knowledge_bases()
        default_name = manager.get_default(available_names=kb_names)
        access_items = list_visible_kb_access()
        access_by_id = {str(item.get("id") or ""): item for item in access_items}
        own_prefix = "admin:kb:" if get_current_user().is_admin else "user:kb:"

        logger.debug(f"Found {len(kb_names)} knowledge bases: {kb_names}")

        result = []
        errors = []

        for name in kb_names:
            try:
                info = manager.get_info(
                    name,
                    refresh_config=False,
                    default_name=default_name,
                )
                logger.debug(f"Successfully got info for KB '{name}': {info.get('statistics', {})}")
                result.append(
                    KnowledgeBaseInfo(
                        id=f"{own_prefix}{info['name']}",
                        name=info["name"],
                        is_default=info["is_default"],
                        statistics=info.get("statistics", {}),
                        metadata=info.get("metadata"),
                        path=info.get("path"),
                        status=info.get("status"),
                        progress=info.get("progress"),
                        source="admin" if get_current_user().is_admin else "user",
                        assigned=False,
                        read_only=False,
                        provenance_label=access_by_id.get(f"{own_prefix}{info['name']}", {}).get(
                            "provenance_label"
                        ),
                    )
                )
            except Exception as e:
                error_msg = f"Error getting info for KB '{name}': {e}"
                errors.append(error_msg)
                logger.warning(f"{error_msg}\n{traceback.format_exc()}")
                try:
                    kb_dir = manager.base_dir / name
                    if kb_dir.exists():
                        logger.debug(f"KB '{name}' directory exists, creating error fallback info")
                        fallback_progress = {
                            "stage": "error",
                            "message": "Failed to load knowledge base info.",
                            "error": error_msg,
                        }
                        result.append(
                            KnowledgeBaseInfo(
                                id=f"{own_prefix}{name}",
                                name=name,
                                is_default=name == default_name,
                                statistics={
                                    "raw_documents": 0,
                                    "images": 0,
                                    "content_lists": 0,
                                    "rag_initialized": False,
                                },
                                metadata={"name": name, "last_error": error_msg},
                                path=str(kb_dir),
                                status="error",
                                progress=fallback_progress,
                                source="admin" if get_current_user().is_admin else "user",
                            )
                        )
                except Exception as fallback_err:
                    logger.error(f"Fallback also failed for KB '{name}': {fallback_err}")

        if errors and not result:
            error_detail = f"Failed to load knowledge bases. Errors: {'; '.join(errors)}"
            logger.error(error_detail)
            raise HTTPException(status_code=500, detail=error_detail)

        if errors:
            logger.warning(
                f"Some KBs had errors, returning {len(result)} results. Errors: {errors}"
            )

        logger.debug(f"Returning {len(result)} knowledge bases")
        if not get_current_user().is_admin:
            assigned_snapshots: dict[str, str | None] = {}
            own_ids = {item.id for item in result}
            for access in access_items:
                if access.get("source") != "admin" or access.get("id") in own_ids:
                    continue
                if not access.get("available", True):
                    result.append(
                        KnowledgeBaseInfo(
                            id=str(access.get("id") or ""),
                            name=str(access.get("name") or ""),
                            is_default=False,
                            statistics={},
                            metadata={},
                            path=None,
                            status="unavailable",
                            progress=None,
                            source="admin",
                            assigned=True,
                            read_only=True,
                            provenance_label=str(access.get("provenance_label") or ""),
                            available=False,
                        )
                    )
                    continue
                resource = resolve_kb(str(access.get("id") or access.get("name") or ""))
                assigned_manager = manager_for_resource(resource)
                try:
                    manager_key = str(assigned_manager.base_dir.resolve())
                    if manager_key not in assigned_snapshots:
                        assigned_names = assigned_manager.list_knowledge_bases()
                        assigned_snapshots[manager_key] = assigned_manager.get_default(
                            available_names=assigned_names
                        )
                    info = assigned_manager.get_info(
                        resource.name,
                        refresh_config=False,
                        default_name=assigned_snapshots[manager_key],
                    )
                    result.append(
                        KnowledgeBaseInfo(
                            id=resource.id,
                            name=info["name"],
                            is_default=False,
                            statistics=info.get("statistics", {}),
                            metadata=info.get("metadata"),
                            path=None,
                            status=info.get("status"),
                            progress=info.get("progress"),
                            source="admin",
                            assigned=True,
                            read_only=True,
                            provenance_label=str(access.get("provenance_label") or ""),
                        )
                    )
                except Exception as exc:
                    error_msg = f"Error getting assigned KB '{resource.name}': {exc}"
                    result.append(
                        KnowledgeBaseInfo(
                            id=resource.id,
                            name=resource.name,
                            is_default=False,
                            statistics={},
                            metadata={"name": resource.name, "last_error": error_msg},
                            status="error",
                            progress={
                                "stage": "error",
                                "message": "Failed to load assigned knowledge base info.",
                                "error": error_msg,
                            },
                            source="admin",
                            assigned=True,
                            read_only=True,
                            provenance_label=str(access.get("provenance_label") or ""),
                        )
                    )
        return result
    except (HTTPException, AccessError):
        raise
    except Exception as e:
        error_msg = f"Error listing knowledge bases: {e}"
        logger.error(f"{error_msg}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Failed to list knowledge bases: {e!s}")


@router.get(
    "/knowledge-bases/list",
    response_model=list[KnowledgeBaseInfo],
    include_in_schema=False,
)
async def list_knowledge_bases_proxy_alias():
    """Proxy-safe alias for the KB list.

    The collection URL is reserved by the frontend's streaming multipart
    create route, which bypasses Next's request-buffering proxy. Browser list
    requests use this path so GET traffic can use the normal backend rewrite.
    """
    return await list_knowledge_bases()


@router.get("/knowledge-bases/{kb_name}")
async def get_knowledge_base_details(kb_name: str):
    """Get detailed info for a specific KB."""
    try:
        resource = resolve_kb(kb_name)
        manager = manager_for_resource(resource)
        info = manager.get_info(resource.name)
        info.update(
            {
                "id": resource.id,
                "source": resource.source,
                "assigned": resource.assigned,
                "read_only": resource.read_only,
            }
        )
        if resource.assigned:
            info.pop("path", None)
        return info
    except (HTTPException, AccessError):
        raise
    except (HTTPException, AccessError):
        raise
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Knowledge base '{kb_name}' not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _resolve_kb_raw_dir(kb_name: str, *, allow_unsupported: bool = False) -> Path | None:
    """Resolve a KB's managed ``raw/`` directory without inventing one.

    Connected KBs are external-resource pointers and intentionally have no
    DeepTutor-managed raw directory.  File listing treats that as an empty
    collection for backwards compatibility; endpoints that require a local
    file receive an explicit conflict response.
    """
    manager = _overridden_kb_manager()
    if manager is not None:
        resolved_name = _resolve_registered_kb_name(manager, kb_name)
    else:
        resource = resolve_kb(kb_name)
        manager = manager_for_resource(resource)
        resolved_name = resource.name

    kb_entry = _load_kb_entry_or_404(manager, resolved_name)
    if not supports_local_raw_files(kb_entry):
        if allow_unsupported:
            return None
        raise HTTPException(
            status_code=409,
            detail=(
                f"Knowledge base '{resolved_name}' is connected to an external resource "
                "and has no local files."
            ),
        )

    kb_path = manager.get_knowledge_base_path(resolved_name)
    return kb_path / "raw"


def _resolve_raw_file_or_404(raw_dir: Path, filename: str) -> Path:
    """Resolve a raw KB file within ``raw_dir`` while preventing traversal outside it."""
    if not raw_dir.exists():
        raise HTTPException(status_code=404, detail="File not found")

    raw_resolved = raw_dir.resolve()
    target = (raw_dir / filename).resolve()
    try:
        target.relative_to(raw_resolved)
    except ValueError:
        raise HTTPException(status_code=403, detail="Access denied")

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return target


def _resolve_kb_raw_file_or_404(kb_name: str, filename: str) -> Path:
    """Resolve a raw KB file while preventing traversal outside raw/."""
    raw_dir = _resolve_kb_raw_dir(kb_name)
    assert raw_dir is not None  # allow_unsupported=False guarantees a path
    return _resolve_raw_file_or_404(raw_dir, filename)


@router.get("/knowledge-bases/{kb_name}/files")
async def list_kb_raw_files(kb_name: str):
    """List raw documents under <kb>/raw/, recursing into folders.

    ``name`` is the POSIX path relative to ``raw/`` so the web client can
    rebuild the folder tree. Folders (including empty ones) are returned as
    ``type: "folder"`` entries so user-created/uploaded structure shows even
    before it holds any files. Folders are purely organizational and have no
    effect on indexing or retrieval.
    """
    raw_dir = _resolve_kb_raw_dir(kb_name, allow_unsupported=True)
    if raw_dir is None:
        return {"files": []}
    if not raw_dir.exists() or not raw_dir.is_dir():
        return {"files": []}

    files = []
    for entry in sorted(raw_dir.rglob("*"), key=lambda p: str(p).lower()):
        rel = entry.relative_to(raw_dir).as_posix()
        if entry.is_dir():
            files.append({"name": rel, "type": "folder"})
            continue
        if not entry.is_file():
            continue
        try:
            stat = entry.stat()
        except OSError:
            continue
        media_type, _ = mimetypes.guess_type(entry.name)
        files.append(
            {
                "name": rel,
                "type": "file",
                "size": stat.st_size,
                "modified": stat.st_mtime,
                "mime_type": media_type,
            }
        )
    return {"files": files}


@router.get("/knowledge-bases/{kb_name}/file-preview-text/{filename:path}")
async def serve_kb_raw_file_text_preview(kb_name: str, filename: str):
    """Serve extracted plain text for a raw KB document preview."""
    target = _resolve_kb_raw_file_or_404(kb_name, filename)
    try:
        extraction_kwargs = {
            "max_bytes": DocumentValidator.MAX_FILE_SIZE,
            "max_chars": MAX_EXTRACTED_CHARS_PER_DOC,
        }
        if extract_text_from_path is _DEFAULT_EXTRACT_TEXT_FROM_PATH:
            text = await extract_text_from_path_isolated(target, **extraction_kwargs)
        else:
            # Preserve the router's long-standing monkeypatch/integration seam.
            text = await asyncio.to_thread(extract_text_from_path, target, **extraction_kwargs)
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=404, detail="File not found") from exc

    return PlainTextResponse(text, media_type="text/plain; charset=utf-8")


@router.get("/knowledge-bases/{kb_name}/files/{filename:path}")
async def serve_kb_raw_file(kb_name: str, filename: str):
    """Serve a single raw document for inline preview / download.

    Resolution is sandboxed to the KB's raw/ directory; any path that
    escapes via traversal yields 403.
    """
    target = _resolve_kb_raw_file_or_404(kb_name, filename)
    media_type, _ = mimetypes.guess_type(target.name)
    return FileResponse(
        target,
        media_type=media_type or "application/octet-stream",
        filename=target.name,
        content_disposition_type="inline",
    )


@router.get("/knowledge-bases/{kb_name}/visual-assets/{asset_id}")
async def serve_kb_visual_asset(kb_name: str, asset_id: str):
    """Serve a verified source image from an access checked local KB."""
    raw_dir = _resolve_kb_raw_dir(kb_name)
    assert raw_dir is not None
    loaded = VisualAssetStore(raw_dir.parent).read(asset_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Visual asset not found")
    record, data = loaded
    from deeptutor.services.rag.source_visuals import source_state

    if source_state(raw_dir.parent, record) in {"changed", "missing"}:
        raise HTTPException(
            status_code=409,
            detail="The referenced source changed or is missing. Select its current version explicitly.",
        )
    return Response(
        content=data,
        media_type=record["mime_type"],
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/knowledge-bases/{kb_name}/visual-coverage")
async def kb_visual_coverage(
    kb_name: str,
    source_path: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
):
    from deeptutor.services.rag.visual_coverage import coverage_overview

    raw_dir = _resolve_kb_raw_dir(kb_name)
    assert raw_dir is not None
    try:
        return await asyncio.to_thread(
            coverage_overview, raw_dir.parent, source_path=source_path, offset=offset, limit=limit
        )
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=409,
            detail="Visual coverage is unreadable; original evidence files have been preserved.",
        ) from exc


@router.get("/knowledge-bases/{kb_name}/source-page")
async def kb_source_page(
    kb_name: str,
    source_path: str,
    page: int = Query(..., ge=1),
    source_hash: str = "",
    region: str = "",
):
    from deeptutor.services.rag.source_visuals import page_image

    raw_dir = _resolve_kb_raw_dir(kb_name)
    assert raw_dir is not None
    try:
        crop = [float(value) for value in region.split(",")] if region else None
        record, image = await asyncio.to_thread(
            page_image, raw_dir.parent, source_path, page, expected_hash=source_hash, region=crop
        )
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(
        content=image,
        media_type=record["mime_type"],
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Source-Document-ID": record["source_document_id"],
        },
    )


@router.post("/knowledge-bases/{kb_name}/upload")
async def upload_files(
    kb_name: str,
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    rag_provider: str = Form(None),
    rel_paths: list[str] = Form(None),
    dest_subdir: str = Form(None),
    image_analysis: bool | None = Form(
        None,
        description="Require image analysis with the pinned VLM; false skips images, omitted follows the pinned policy.",
    ),
):
    """Upload files to a knowledge base and process them in background.

    ``dest_subdir`` places the whole batch under that folder inside the KB.
    A browser folder pick reports each file's path relative to the chosen
    directory, so the directory's own ancestors never reach the server; this
    is how a caller adding one subtree at a time re-attaches it where it
    belongs instead of piling every batch at the root (#866).
    """
    try:
        manager, kb_name, kb_base_dir = _writable_kb(kb_name)
        # Resolve the storage scope before copying anything or marking the KB
        # queued: this lookup walks the workspace catalog and may fail, and a
        # failure here must not leave a "queued" progress entry whose
        # background task was never registered.
        storage_workspace_id = workspace_id_for_kb_base_dir(kb_base_dir)
        requested_provider = None
        if rag_provider is not None and str(rag_provider).strip():
            requested_provider = _validate_registered_provider(rag_provider)

        kb_entry = _load_kb_entry_or_404(manager, kb_name)
        _assert_kb_writable_or_409(kb_name, kb_entry)
        kb_path = manager.get_knowledge_base_path(kb_name)
        raw_dir = kb_path / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        kb_provider = _validate_registered_provider(
            kb_entry.get("rag_provider") or DEFAULT_PROVIDER
        )
        if requested_provider and requested_provider != kb_provider:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Requested provider '{requested_provider}' does not match KB provider '{kb_provider}'. "
                    "A knowledge base is locked to the engine it was created with."
                ),
            )
        from contextlib import nullcontext

        from deeptutor.services.embedding.config import embedding_config_scope
        from deeptutor.services.rag.embedding_binding import binding_status

        binding_state, bound_config = binding_status(kb_entry)
        if binding_state in {"missing", "changed", "unconfigured"}:
            raise HTTPException(
                status_code=409,
                detail="The bound embedding model is unavailable or changed. Check the model settings or select a model to re-index this knowledge base.",
            )
        with embedding_config_scope(bound_config) if bound_config else nullcontext():
            _assert_provider_ready(kb_provider)
            accepted_snapshot = _freeze_append_indexing(
                kb_name, kb_base_dir, kb_provider, image_analysis
            )
        allowed_extensions = FileTypeRouter.accepted_upload_extensions()
        # ``.zip`` is accepted as an upload container; its members are
        # validated against ``allowed_extensions`` during extraction and the
        # archive itself is never indexed (``safe_extract_zip`` skips ``.zip``).
        upload_extensions = allowed_extensions | {".zip"} if allowed_extensions else set()
        _validate_upload_batch(files, allowed_extensions=upload_extensions, rel_paths=rel_paths)
        uploaded_files, uploaded_file_paths = await _save_uploaded_files_off_loop(
            files,
            raw_dir,
            allowed_extensions=upload_extensions,
            rel_paths=rel_paths,
            dest_subdir=_sanitize_rel_subdir(dest_subdir),
        )
        task_id = _build_unique_task_id("kb_upload", kb_name)
        get_task_stream_manager().ensure_task(task_id)

        logger.info(f"Uploading {len(uploaded_files)} files to KB '{kb_name}'")

        _mark_kb_queued_for_processing(
            manager,
            kb_name,
            task_id,
            f"Processing {len(uploaded_files)} uploaded file(s)...",
        )

        background_tasks.add_task(
            run_upload_processing_task,
            accepted_indexing_snapshot=accepted_snapshot,
            kb_name=kb_name,
            base_dir=str(kb_base_dir),
            uploaded_file_paths=uploaded_file_paths,
            task_id=task_id,
            rag_provider=kb_provider,
            owner=get_current_user(),
            storage_workspace_id=storage_workspace_id,
        )

        return {
            "message": f"Uploaded {len(uploaded_files)} files. Processing in background.",
            "files": uploaded_files,
            "task_id": task_id,
        }
    except (HTTPException, AccessError):
        raise
    except WorkspaceError as exc:
        # A workspace problem is not a missing knowledge base; keep the reason.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Knowledge base '{kb_name}' not found")
    except Exception as e:
        # Unexpected failure (Server error)
        formatted_error = format_exception_message(e)
        raise HTTPException(status_code=500, detail=formatted_error) from e


@router.post("/knowledge-bases")
async def create_knowledge_base(
    background_tasks: BackgroundTasks,
    name: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    rag_provider: str = Form(DEFAULT_PROVIDER),
    pageindex_mode: str = Form(""),
    search_mode: str = Form(""),
    rel_paths: list[str] = Form(None),
    indexing_llm: str = Form(""),
    embedding_model: str = Form(""),
    storage_workspace_id: str | None = Form(None),
):
    from contextlib import nullcontext

    from deeptutor.services.workspace.context import workspace_context
    from deeptutor.services.workspace.knowledge import (
        canonical_kb_id,
        library_request,
        qualified_kb_id,
    )
    from deeptutor.services.workspace.models import WorkspaceError

    # Direct SDK/test callers receive FastAPI's Form marker when this optional
    # field is omitted; only an actual submitted string selects a destination.
    if not isinstance(storage_workspace_id, str):
        storage_workspace_id = None
    try:
        valid_name = validate_knowledge_base_name(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        scope_manager = (
            workspace_context(storage_workspace_id)
            if storage_workspace_id is not None
            else nullcontext()
        )
        with scope_manager as selected_scope:
            token = library_request.set(False) if storage_workspace_id is not None else None
            try:
                if selected_scope is not None and selected_scope.archived:
                    raise WorkspaceError(
                        "Restore the storage workspace before creating a knowledge base."
                    )
                from deeptutor.services.workspace.context import current_workspace_id

                resource_id = qualified_kb_id(valid_name, current_workspace_id())
                if canonical_kb_id(resource_id) != resource_id:
                    raise WorkspaceError("This knowledge base ID is reserved by an earlier move.")
                result = await _create_knowledge_base_owned(
                    background_tasks,
                    name,
                    files,
                    rag_provider,
                    pageindex_mode,
                    search_mode,
                    rel_paths,
                    indexing_llm,
                    embedding_model,
                )
                result["id"] = resource_id
                return result
            finally:
                if token is not None:
                    library_request.reset(token)
    except WorkspaceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _create_knowledge_base_owned(
    background_tasks: BackgroundTasks,
    name: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    rag_provider: str = Form(DEFAULT_PROVIDER),
    pageindex_mode: str = Form(""),
    search_mode: str = Form(""),
    rel_paths: list[str] = Form(None),
    indexing_llm: str = Form(""),
    embedding_model: str = Form(""),
) -> dict[str, Any]:
    """Create a new knowledge base and initialize it with files."""
    try:
        try:
            name = validate_knowledge_base_name(name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        manager = get_kb_manager()
        kb_base_dir = _current_kb_base_dir()
        if name in manager.list_knowledge_bases():
            raise HTTPException(status_code=400, detail=f"Knowledge base '{name}' already exists")

        rag_provider = _validate_registered_provider(rag_provider)
        embedding_selection, embedding_config = _resolve_embedding_form(
            embedding_model, rag_provider
        )
        indexing_snapshot = None
        if indexing_llm:
            raise HTTPException(
                status_code=400,
                detail="Configure LightRAG models in Settings; per-knowledge-base overrides are no longer supported.",
            )
        if rag_provider == LIGHTRAG_PROVIDER:
            from deeptutor.services.embedding.config import embedding_config_scope

            with embedding_config_scope(embedding_config):
                indexing_snapshot = _freeze_default_indexing_llm()
        pageindex_mode = str(pageindex_mode or "").strip().lower()
        if rag_provider == PAGEINDEX_OSS_PROVIDER and pageindex_mode not in {
            "",
            "flash",
            "standard",
        }:
            raise HTTPException(
                status_code=400,
                detail="PageIndex OSS mode must be 'flash', 'standard', or omitted.",
            )
        from contextlib import nullcontext

        from deeptutor.services.embedding.config import embedding_config_scope

        with embedding_config_scope(embedding_config) if embedding_config else nullcontext():
            _assert_provider_ready(rag_provider)
        search_mode = str(search_mode or "").strip().lower()
        if search_mode:
            from deeptutor.services.rag.service import RAGService

            provider_entry = next(
                (item for item in RAGService.list_providers() if item["id"] == rag_provider),
                None,
            )
            supported_modes = (provider_entry or {}).get("modes") or []
            if search_mode not in supported_modes:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Invalid search mode '{search_mode}' for {rag_provider}. "
                        f"Choose one of: {', '.join(supported_modes)}."
                    ),
                )
        allowed_extensions = FileTypeRouter.accepted_upload_extensions()
        _validate_upload_batch(files, allowed_extensions=allowed_extensions, rel_paths=rel_paths)

        logger.info(f"Creating KB: {name} (provider={rag_provider})")
        task_id = _build_unique_task_id("kb_init", name)
        get_task_stream_manager().ensure_task(task_id)

        # Register KB to kb_config.json immediately with "initializing" status
        # This ensures the KB appears in the list right away
        manager.update_kb_status(
            name=name,
            status="initializing",
            progress={
                "stage": "initializing",
                "message": "Initializing knowledge base...",
                "percent": 0,
                "current": 0,
                "total": len(files),
                "task_id": task_id,
            },
        )
        # Also store rag_provider in config (reload and update)
        manager.config = manager._load_config()
        if name in manager.config.get("knowledge_bases", {}):
            manager.config["knowledge_bases"][name]["rag_provider"] = rag_provider
            manager.config["knowledge_bases"][name]["needs_reindex"] = False
            if embedding_selection:
                from deeptutor.services.rag.embedding_binding import binding_fields

                manager.config["knowledge_bases"][name].update(
                    binding_fields(embedding_selection, embedding_config)
                )
            if rag_provider == PAGEINDEX_OSS_PROVIDER and pageindex_mode:
                manager.config["knowledge_bases"][name]["pageindex_mode"] = pageindex_mode
            if search_mode:
                manager.config["knowledge_bases"][name]["search_mode"] = search_mode
            if indexing_snapshot is not None and files:
                pending_policy = indexing_snapshot.persisted_policy()
                pending_policy["policy"] = "pending_pinned"
                manager.config["knowledge_bases"][name]["pending_indexing_policy"] = pending_policy
            manager._save_config()

        progress_tracker = ProgressTracker(name, kb_base_dir)

        initializer = KnowledgeBaseInitializer(
            kb_name=name,
            base_dir=str(kb_base_dir),
            progress_tracker=progress_tracker,
            rag_provider=rag_provider,
            indexing_snapshot=indexing_snapshot,
            owner=get_current_user(),
        )

        initializer.create_directory_structure()
        progress_tracker.task_id = task_id

        manager = get_kb_manager()
        if name not in manager.list_knowledge_bases():
            logger.warning(f"KB {name} not found in config, registering manually")
            initializer._register_to_config()

        # Fast path: no files uploaded — create an empty KB ready for web
        # sources, GitHub sources, or later document uploads.
        if not files:
            progress_tracker.update(
                ProgressStage.COMPLETED,
                "Knowledge base created (no documents yet).",
                current=0,
                total=0,
            )
            manager.update_kb_status(
                name=name,
                status="ready",
                progress={
                    "stage": "completed",
                    "message": "Knowledge base created (no documents yet).",
                    "percent": 100,
                    "current": 0,
                    "total": 0,
                    "timestamp": datetime.now().isoformat(),
                    "index_changed": True,
                    "index_action": "create",
                },
            )
            logger.info(f"KB '{name}' created (no documents yet)")
            return {
                "message": f"Knowledge base '{name}' created (no documents yet).",
                "name": name,
                "files": [],
                "task_id": None,
            }

        uploaded_files, _ = await _save_uploaded_files_off_loop(
            files, initializer.raw_dir, allowed_extensions=allowed_extensions, rel_paths=rel_paths
        )

        progress_tracker.update(
            ProgressStage.PROCESSING_DOCUMENTS,
            message_key="Saved {{count}} files, preparing to process...",
            message_params={"count": len(uploaded_files)},
            current=0,
            total=len(uploaded_files),
        )

        from deeptutor.services.workspace.context import current_workspace_id

        background_tasks.add_task(
            run_initialization_task,
            initializer,
            task_id,
            storage_workspace_id=current_workspace_id(),
        )

        logger.info(f"KB '{name}' created, processing {len(uploaded_files)} files in background")

        return {
            "message": f"Knowledge base '{name}' created. Processing {len(uploaded_files)} files in background.",
            "name": name,
            "files": uploaded_files,
            "task_id": task_id,
        }

    except (HTTPException, AccessError):
        raise
    except Exception as e:
        logger.error(f"Failed to create KB: {e}")
        logger.debug(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


async def run_reindex_task(
    kb_name: str,
    base_dir: str,
    task_id: str,
    signature_hash: str,
    indexing_snapshot=None,
    owner=None,
    embedding_selection=None,
    embedding_config=None,
    storage_workspace_id: str | None = None,
) -> None:
    """Re-index a KB's raw documents with its selected embedding configuration.

    The admitted model snapshot travels with the background job. A successful
    build publishes the new binding; a failed build leaves the previous binding
    and index versions intact.
    """
    if owner is not None and get_current_user_or_none() != owner:
        token = set_current_user(owner)
        try:
            return await run_reindex_task(
                kb_name=kb_name,
                base_dir=base_dir,
                task_id=task_id,
                signature_hash=signature_hash,
                indexing_snapshot=indexing_snapshot,
                embedding_selection=embedding_selection,
                embedding_config=embedding_config,
                storage_workspace_id=storage_workspace_id,
            )
        finally:
            reset_current_user(token)

    if storage_workspace_id is not None:
        from deeptutor.services.workspace.context import workspace_context
        from deeptutor.services.workspace.knowledge import library_request

        with workspace_context(storage_workspace_id):
            token = library_request.set(False)
            try:
                return await run_reindex_task(
                    kb_name=kb_name,
                    base_dir=base_dir,
                    task_id=task_id,
                    signature_hash=signature_hash,
                    indexing_snapshot=indexing_snapshot,
                    embedding_selection=embedding_selection,
                    embedding_config=embedding_config,
                )
            finally:
                library_request.reset(token)

    task_manager = TaskIDManager.get_instance()
    task_stream_manager = get_task_stream_manager()
    task_stream_manager.ensure_task(task_id)
    index_published = False

    with capture_task_logs(task_id):
        try:
            base_path = Path(base_dir)
            kb_dir = base_path / kb_name
            raw_dir = kb_dir / "raw"
            if not raw_dir.is_dir():
                raise FileNotFoundError(f"KB '{kb_name}' has no `raw/` directory; cannot reindex.")
            file_paths = [
                str(path)
                for path in FileTypeRouter.collect_supported_files(raw_dir, recursive=True)
            ]
            if not file_paths:
                raise ValueError(f"KB '{kb_name}' has no source files in `raw/` to reindex.")

            _task_log(
                task_id,
                f"Re-indexing '{kb_name}' ({len(file_paths)} files) against signature {signature_hash}",
            )

            progress_tracker = ProgressTracker(kb_name, base_path)
            progress_tracker.task_id = task_id
            progress_tracker.update(
                ProgressStage.PROCESSING_DOCUMENTS,
                message_key="Re-indexing {{count}} document(s) with the selected embedding model...",
                message_params={"count": len(file_paths)},
                current=0,
                total=len(file_paths),
            )

            from deeptutor.services.rag.service import RAGService

            # provider=None → RAGService resolves the KB's DeepTutor-bound
            # engine, so re-indexing a PageIndex/LightRAG/GraphRAG KB stays on
            # that provider rather than forcing the default pipeline.
            rag_service = RAGService(kb_base_dir=str(base_path), provider=None)

            # Only files represented in the completed index may receive a
            # duplicate-detection hash. LlamaIndex may skip one malformed file
            # while successfully indexing its siblings (#1481).
            requested_files = {str(Path(path).resolve()) for path in file_paths}
            indexed_files: set[str] | None = None
            reindexed_hashes: dict[str, str] | None = None

            def remember_indexed_files(paths: list[str]) -> None:
                nonlocal indexed_files
                confirmed: set[str] = set()
                for path in paths:
                    resolved = str(Path(path).resolve())
                    if resolved in requested_files:
                        confirmed.add(resolved)
                indexed_files = (indexed_files or set()) | confirmed

            def _on_progress(batch_num: int, total_batches: int) -> None:
                progress_tracker.update(
                    ProgressStage.PROCESSING_DOCUMENTS,
                    message_key="Embedding batches: {{current}}/{{total}}",
                    message_params={"current": batch_num, "total": total_batches},
                    current=batch_num,
                    total=total_batches,
                )

            # The pipeline now raises the underlying error (embedding API
            # failure, parse error, etc.) so it surfaces in the task log
            # rather than being swallowed into a generic wrapper. A False
            # return is reserved for "no documents to index" — surface that
            # specifically too.
            def persist_terminal_state(candidate_root=None):
                completed_count = (
                    len(indexed_files) if indexed_files is not None else len(file_paths)
                )
                if candidate_root is None:
                    completed_at = datetime.now().isoformat()
                    metadata_file = kb_dir / "metadata.json"
                    try:
                        metadata = {}
                        if metadata_file.exists():
                            with open(metadata_file, encoding="utf-8") as handle:
                                loaded_metadata = json.load(handle)
                            if isinstance(loaded_metadata, dict):
                                metadata = loaded_metadata
                        metadata["last_updated"] = completed_at
                        metadata["last_indexed_at"] = completed_at
                        metadata["last_indexed_count"] = completed_count
                        metadata["last_indexed_action"] = "reindex"
                        if reindexed_hashes is not None:
                            metadata["file_hashes"] = reindexed_hashes
                        atomic_write_json(metadata_file, metadata)
                    except Exception:
                        raise

                progress_tracker.update(
                    ProgressStage.COMPLETED,
                    "Re-index complete",
                    current=len(file_paths),
                    total=len(file_paths),
                    indexed_count=completed_count,
                    index_changed=True,
                    index_action="reindex",
                    publication_version=candidate_root.name if candidate_root else None,
                )
                try:
                    with open(progress_tracker.progress_file, encoding="utf-8") as handle:
                        persisted_progress = json.load(handle)
                except Exception as progress_err:
                    raise RuntimeError(
                        f"Re-index terminal state was not persisted for '{kb_name}'."
                    ) from progress_err
                expected_terminal_progress = {
                    "stage": ProgressStage.COMPLETED.value,
                    "task_id": task_id,
                    "progress_percent": 100,
                    "current": len(file_paths),
                    "total": len(file_paths),
                    "indexed_count": completed_count,
                    "index_changed": True,
                    "index_action": "reindex",
                }
                if not isinstance(persisted_progress, dict) or any(
                    persisted_progress.get(key) != value
                    for key, value in expected_terminal_progress.items()
                ):
                    raise RuntimeError(
                        f"Re-index terminal state was not persisted for '{kb_name}'."
                    )
                manager = KnowledgeBaseManager(base_dir=str(base_path))
                # ProgressTracker persists through its own manager instance. Refresh
                # this cached instance before clearing flags so stale processing
                # state cannot overwrite the completed status it just wrote.
                manager.config = manager._load_config()
                # Clear the legacy mismatch / needs_reindex flags now that an
                # index version matching the active config exists on disk.
                kb_entry = manager.config.get("knowledge_bases", {}).get(kb_name) or {}
                if kb_entry.get("status") != ("processing" if candidate_root else "ready"):
                    raise RuntimeError(
                        f"Re-index terminal state was not persisted for '{kb_name}'."
                    )
                if candidate_root is not None:
                    return
                mutated = False
                if signature_hash != LIGHTRAG_PROVIDER and kb_entry.get("needs_reindex"):
                    kb_entry["needs_reindex"] = False
                    mutated = True
                if signature_hash != LIGHTRAG_PROVIDER and kb_entry.get("embedding_mismatch"):
                    kb_entry.pop("embedding_mismatch", None)
                    mutated = True
                if mutated:
                    manager._save_config()

            success = await rag_service.initialize(
                task_id=task_id,
                kb_name=kb_name,
                file_paths=file_paths,
                progress_callback=_on_progress,
                indexing_snapshot=indexing_snapshot,
                indexed_file_callback=remember_indexed_files,
                before_publish=persist_terminal_state
                if signature_hash == LIGHTRAG_PROVIDER
                else None,
                **(
                    {
                        "embedding_selection": embedding_selection,
                        "embedding_config": embedding_config,
                    }
                    if embedding_selection
                    else {}
                ),
            )
            if not success:
                raise RuntimeError(f"Re-index found no valid documents to index in '{kb_name}'.")
            index_published = signature_hash == LIGHTRAG_PROVIDER

            if indexed_files is not None:
                reindexed_hashes = await asyncio.to_thread(
                    hashes_for_indexed_files, sorted(indexed_files), raw_dir
                )

            persist_terminal_state()

            if indexed_files is not None and len(indexed_files) < len(file_paths):
                _task_log(
                    task_id,
                    f"Re-index skipped {len(file_paths) - len(indexed_files)} file(s); see parser logs.",
                    level="warning",
                )

            _task_log(task_id, f"Re-index of '{kb_name}' complete", level="success")
            task_manager.update_task_status(task_id, "completed")
            task_stream_manager.emit_complete(task_id, f"Re-index of '{kb_name}' complete")
        except Exception as e:
            import traceback as _tb

            error_msg = str(e)
            trace = _tb.format_exc()
            if index_published:
                _task_log(
                    task_id,
                    "LightRAG version was published; final status bookkeeping will be reconciled.",
                    level="warning",
                )
                _server_task_trace(task_id, trace)
                task_manager.update_task_status(task_id, "completed")
                task_stream_manager.emit_complete(task_id, f"Re-index of '{kb_name}' published")
                return
            failure_metadata = _exception_failure_metadata(e)
            _task_log(task_id, f"Re-index failed: {error_msg}", level="error")
            _server_task_trace(task_id, trace)
            task_manager.update_task_status(task_id, "error", error=error_msg)
            try:
                ProgressTracker(kb_name, Path(base_dir)).update(
                    ProgressStage.ERROR,
                    f"Re-index failed: {error_msg}",
                    error=error_msg,
                    **failure_metadata,
                )
            except Exception as progress_err:
                # The task-level error above stays authoritative; degrade loudly
                # instead of silently, so a stale KB progress view is explainable.
                logger.warning(
                    "[%s] Re-index of '%s' failed, and persisting its error progress "
                    "also failed (%s); the KB progress view may stay stale.",
                    task_id,
                    kb_name,
                    progress_err,
                )
            task_stream_manager.emit_failed(task_id, error_msg, **failure_metadata)


