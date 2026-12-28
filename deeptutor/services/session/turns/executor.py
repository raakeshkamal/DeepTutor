"""Generated behavior slice of the unified turn runtime."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from contextvars import Token
import logging
from typing import TYPE_CHECKING, Any

from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.services.session.model_history import SOURCE_MESSAGE_METADATA_KEY
from deeptutor.services.session.provider_response_state import (
    normalize_provider_response_state,
)
from deeptutor.services.session.workspace_preferences import WORKSPACE_MODE_MASTERY
from deeptutor.services.workspace.activity import workspace_writer

from .._turn_runtime_shared import (
    _assemble_persisted_answer,
    _build_question_bank_context,
    _clip_text,
    _count_branch_user_turns,
    _extract_followup_question_context,
    _extract_side_chat_context,
    _format_followup_question_context,
    _format_side_chat_context,
    _mastery_action_context,
    _mastery_path_id,
    _request_snapshot_metadata,
    _resolve_side_chat_context,
    _resolve_turn_failure_metadata,
    _resolve_turn_outcome,
    is_storage_locked_error,
    learner_failure_message,
    _should_capture_assistant_content,
    _stamp_content_offset,
    _topic_material_manifest,
    _TurnExecution,
    _workspace_mode,
)
from ..quote_attachments import is_quote, quote_block, read_quotes, with_quotes
from .inbox import TurnInbox
from .lifecycle import TurnPersistence


# --- merged from deeptutor.core.source_context ---

from dataclasses import dataclass, field
from typing import Any


# --- merged from deeptutor.services.session.turns.context_assembler ---


from typing import TYPE_CHECKING, Any


# --- merged from deeptutor.services.session.attachment_parsing ---


import asyncio
from collections.abc import Callable, Iterable
import logging
import re
from typing import Any

from deeptutor.services.config.runtime_settings import get_chat_attachment_limits
from deeptutor.services.storage import AttachmentStore
from deeptutor.utils.document_images import find_markers


# --- merged from deeptutor.services.session.artifact_attachments ---


import logging
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.services.path_service import get_path_service


# Artifact URLs are minted as /files/outputs/ + quote(relative_path). The URL is
# therefore the record's single
# source of truth for locating the file again — no redundant path field has to
# be persisted (or leaked to the client).
_OUTPUTS_URL_PREFIX = "/files/outputs/"
_WORKSPACE_ITEMS_URL_PREFIX = "/files/workspace-items/"

# Extensions whose preview drawer has no in-browser renderer and therefore
# falls back to the extractor's plain text (mirrors the frontend's
# ``OFFICE_BINARY_EXTS`` in ``web/components/chat/preview/previewerFor.ts``).
# Uploads get their ``extracted_text`` from the upload path; generated files
# never went through it, so a produced .pptx would otherwise open to an empty
# preview. Formats the browser *can* render (.docx via docx-preview, .xlsx via
# exceljs, PDF, images, text) are deliberately excluded — extracting them would
# only cost IO and database size. Legacy binaries the extractor cannot parse
# (.ppt/.doc/.xls) stay in the set: it is cheaper to let the extractor reject
# them than to duplicate its format list here.
_PREVIEW_TEXT_EXTENSIONS = frozenset({".pptx", ".ppt", ".doc", ".xls"})

# Preview text is read by a human in the drawer, not fed to the model, so it
# needs far less headroom than an uploaded document's index-facing extraction.
# It is persisted inside the assistant message's ``attachments`` JSON — keeping
# it tight keeps chat history small.
_PREVIEW_TEXT_MAX_CHARS = 20_000


def artifact_attachments(event: StreamEvent) -> list[dict[str, Any]]:
    """Return the attachment records for the artifacts *event* carries."""
    metadata = event.metadata or {}
    raw: list[Any] = []
    if event.type == StreamEventType.SOURCES:
        raw = [
            entry
            for entry in metadata.get("sources") or []
            if isinstance(entry, dict) and entry.get("type") in {"artifact", "workspace_item"}
        ]
    elif event.type == StreamEventType.TOOL_RESULT:
        tool_meta = metadata.get("tool_metadata")
        if isinstance(tool_meta, dict):
            workspace_items = [
                e for e in tool_meta.get("workspace_items") or [] if isinstance(e, dict)
            ]
            raw = workspace_items or [
                e for e in tool_meta.get("artifacts") or [] if isinstance(e, dict)
            ]
    attachments: list[dict[str, Any]] = []
    for entry in raw:
        url = str(entry.get("url") or "")
        if not url:
            continue
        mime = str(entry.get("mime_type") or "")
        attachment = {
            "type": "image" if mime.startswith("image/") else "document",
            "filename": str(entry.get("filename") or "file"),
            "mime_type": mime,
            "url": url,
            "size_bytes": entry.get("size_bytes"),
            "generated": bool(entry.get("generated", True)),
        }
        item_id = str(entry.get("workspace_item_id") or "")
        if item_id:
            attachment.update(
                {
                    "origin": "workspace",
                    "workspace_id": str(entry.get("workspace_id") or ""),
                    "workspace_item_id": item_id,
                    "relative_path": str(entry.get("relative_path") or ""),
                    "sha256": str(entry.get("sha256") or ""),
                    "title": str(entry.get("title") or ""),
                    "caption": str(entry.get("caption") or ""),
                }
            )
        attachments.append(attachment)
    return attachments


async def fill_preview_text(attachments: list[dict[str, Any]]) -> None:
    """Populate ``extracted_text`` on artifacts the browser cannot render.

    Mutates *attachments* in place. Each supported binary is parsed in a
    short-lived process so optional Office libraries release their memory as
    soon as the preview has been produced.
    """
    if not any(_needs_preview_text(att) for att in attachments):
        return
    from deeptutor.utils.document_extractor import (
        DocumentExtractionError,
        extract_text_from_path_isolated,
    )

    for attachment in attachments:
        if not _needs_preview_text(attachment):
            continue
        path = _resolve_artifact_path(str(attachment.get("url") or ""))
        if path is None:
            continue
        try:
            text = await extract_text_from_path_isolated(
                path,
                filename_hint=str(attachment.get("filename") or path.name),
                max_chars=_PREVIEW_TEXT_MAX_CHARS,
            )
        except DocumentExtractionError as exc:
            logger.debug("No preview text for artifact %s: %s", path, exc)
            continue
        except OSError as exc:
            logger.debug("Could not read artifact %s for preview: %s", path, exc)
            continue
        if text.strip():
            attachment["extracted_text"] = text


def _needs_preview_text(attachment: dict[str, Any]) -> bool:
    filename = str(attachment.get("filename") or "")
    return Path(filename).suffix.lower() in _PREVIEW_TEXT_EXTENSIONS


def _resolve_artifact_path(url: str) -> Path | None:
    """Map an artifact's ``/files/outputs`` URL back to its file on disk.

    Returns ``None`` unless the result is a real file the outputs endpoint
    would itself serve — the same guard ``/files/outputs`` applies, so a crafted
    URL cannot walk this out of the public workspace.
    """
    from urllib.parse import parse_qs, urlsplit

    from deeptutor.services.workspace.context import current_workspace_id

    parsed = urlsplit(url)
    explicit_scope = parse_qs(parsed.query, keep_blank_values=True).get("dt_workspace")
    if explicit_scope is not None and explicit_scope[0] != current_workspace_id():
        return None
    url = parsed.path
    if url.startswith(_WORKSPACE_ITEMS_URL_PREFIX):
        parts = url[len(_WORKSPACE_ITEMS_URL_PREFIX) :].split("/", 1)
        if len(parts) != 2:
            return None
        try:
            from deeptutor.services.workspace import get_content_workspace_service

            path, _item = get_content_workspace_service().resolve_published_item(parts[0], parts[1])
            return path
        except (OSError, ValueError):
            return None
    if not url.startswith(_OUTPUTS_URL_PREFIX):
        return None
    service = get_path_service()
    candidate = service.get_public_outputs_root() / unquote(url[len(_OUTPUTS_URL_PREFIX) :])
    if not service.is_public_output_path(candidate):
        return None
    return candidate.resolve()

_PDF_PAGE_HEADER = re.compile(r"--- Page (\d+) ---")


async def parse_chat_pdf_attachments(
    records: Iterable[dict[str, Any]],
    *,
    attachment_store: AttachmentStore,
    session_id: str,
    document_texts: Iterable[str],
    on_progress: Callable[[str, str, str], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse every chat PDF with the active engine and update model context."""
    updated = [dict(record) for record in records]
    contexts = list(document_texts)
    if not any(str(record.get("filename") or "").lower().endswith(".pdf") for record in updated):
        return updated, contexts
    from deeptutor.modules.catalog import require_module

    require_module("parsing")
    from deeptutor.services.parsing import get_parse_service

    limits = get_chat_attachment_limits()
    total_chars = sum(
        int(record.get("extracted_chars") or 0)
        for record in updated
        if not str(record.get("filename") or "").lower().endswith(".pdf")
    )

    for record in updated:
        filename = str(record.get("filename") or "")
        if not filename.lower().endswith(".pdf"):
            continue
        attachment_id = str(record.get("id") or "")
        if on_progress:
            on_progress(attachment_id, "submitting", "Submitting to the configured document parser")
        path = attachment_store.resolve_path(
            session_id=session_id,
            attachment_id=str(record.get("id") or ""),
            filename=filename,
        )
        error = ""
        text = ""
        fallback_text = str(record.get("extracted_text") or "").strip()
        if path is None:
            error = "stored attachment could not be found for configured parsing"
        elif limits.max_chars_total - total_chars <= 0:
            error = "total extracted-text quota exceeded"
        else:
            try:
                parsed = await asyncio.to_thread(
                    get_parse_service().parse,
                    path,
                    on_output=lambda message: (
                        on_progress(attachment_id, "parsing", message) if on_progress else None
                    ),
                )
                if on_progress:
                    on_progress(attachment_id, "retrieving", "Retrieving parsed document result")
                text = str(parsed.markdown or "").strip()
                if not text:
                    error = "configured parser produced no content"
            except Exception as exc:
                logger.info("Configured parser failed for chat PDF %s: %s", filename, exc)
                error = str(exc)
        if text:
            cap = min(limits.max_chars_per_doc, limits.max_chars_total - total_chars)
            image_locations = _pdf_image_locations(fallback_text, text)
            if image_locations:
                # Reserve room for the original page-to-image mapping even if
                # the configured parser's Markdown fills the text quota.
                note = "\n\n[Embedded image locations in original PDF]"
                for location in image_locations:
                    if len(note) + 1 + len(location) > cap:
                        break
                    note += "\n" + location
                if note != "\n\n[Embedded image locations in original PDF]":
                    text = text[: cap - len(note)] + note
                else:
                    text = text[:cap]
            elif len(text) > cap:
                text = text[:cap] + f"... (truncated, {len(text)} chars total; chat quota hit)"
            record["extracted_text"] = text
            record["extracted_chars"] = len(text)
            record.pop("extraction_error", None)
            record.pop("parser_error", None)
            total_chars += len(text)
            phase = "completed"
            detail = "Document parsing completed"
        elif fallback_text:
            # A configured cloud/local engine can be temporarily unavailable.
            # Preserve usable native text rather than turning a readable PDF
            # into a failed attachment; the parser error remains observable.
            text = fallback_text
            record["extracted_text"] = text
            record["extracted_chars"] = len(text)
            record.pop("extraction_error", None)
            record["parser_error"] = error
            total_chars += len(text)
            _replace_context(contexts, filename, text, "")
            phase = "fallback"
            detail = f"Configured parser failed; using local PDF text: {error}"
        else:
            record["extracted_text"] = ""
            record["extracted_chars"] = 0
            record["extraction_error"] = error
            _replace_context(contexts, filename, text, error)
            phase = "failed"
            detail = f"Document parsing failed: {error}"
        if text and phase == "completed":
            _replace_context(contexts, filename, text, "")
        if on_progress:
            on_progress(
                attachment_id,
                phase,
                detail,
            )
    return updated, contexts


def _pdf_image_locations(native_text: str, parsed_text: str) -> list[str]:
    """Keep native PDF page markers for images omitted by configured parsers."""
    page_number: str | None = None
    locations: list[str] = []
    for line in native_text.splitlines():
        stripped = line.strip()
        page = _PDF_PAGE_HEADER.fullmatch(stripped)
        if page:
            page_number = page.group(1)
        elif page_number:
            for index, name in find_markers(stripped):
                location = f"--- Page {page_number} ---\n[Image {index}: {name}]"
                if location not in parsed_text and location not in locations:
                    locations.append(location)
    return locations


def _replace_context(contexts: list[str], filename: str, text: str, error: str) -> None:
    replacement = (
        f"[File: {filename}]\n{text}"
        if not error
        else f"[File: {filename} - could not be read: {error}]"
    )
    for index, context in enumerate(contexts):
        if context.startswith(f"[File: {filename}]"):
            contexts[index] = replacement
            return
    contexts.append(replacement)

if TYPE_CHECKING:
    from deeptutor.services.session.protocol import SessionStoreProtocol


class TurnContextAssembler:
    """Create the history/context assembler behind an injectable seam."""

    if TYPE_CHECKING:
        store: SessionStoreProtocol

    def _create_context_builder(self) -> Any:
        """Mastery is the only workspace, so tutoring memory is the only plan."""

        from deeptutor.capabilities.mastery.memory import MasteryContextBuilder

        return MasteryContextBuilder(self.store, defer_summary=True)


@dataclass
class SourceContext:
    text: str = ""
    references: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

if TYPE_CHECKING:
    from deeptutor.runtime.coordination import RuntimeCoordinator
    from deeptutor.services.llm.config import LLMConfig
    from deeptutor.services.session.protocol import SessionStoreProtocol

logger = logging.getLogger(__name__)

# Strong references to detached post-turn title tasks (LEAR-121). A bare
# create_task can be garbage-collected mid-flight; the discard callback
# releases each reference when its task finishes.
_DETACHED_TITLE_TASKS: set[asyncio.Task[None]] = set()


class TurnExecutor:
    if TYPE_CHECKING:
        store: SessionStoreProtocol
        coordinator: RuntimeCoordinator | None
        turn_engine: Any
        _lock: asyncio.Lock
        _executions: dict[str, _TurnExecution]
        _reply_queues: dict[str, asyncio.Queue[dict[str, Any] | None]]
        _inboxes: dict[str, TurnInbox]

        def _create_context_builder(self, *, tutoring: bool = False) -> Any: ...

        async def _publish_live_event(
            self,
            execution: _TurnExecution,
            event: StreamEvent,
        ) -> dict[str, Any]: ...

        async def _grade_submitted_card_answer(
            self,
            execution: _TurnExecution,
            *,
            path_id: str,
            answer: dict[str, Any],
        ) -> dict[str, Any] | None: ...

        async def _skip_card_question(
            self,
            execution: _TurnExecution,
            *,
            path_id: str,
            skip: dict[str, Any],
        ) -> dict[str, Any] | None: ...

        async def _publish_mastery_path_change(
            self,
            execution: _TurnExecution,
            *,
            capability_name: str,
            started_on: str,
            ended_on: str,
            mastery_mode: bool = False,
        ) -> None: ...

        async def _publish_mastery_mode_change(
            self,
            execution: _TurnExecution,
            *,
            started_in: str,
            ended_in: str,
        ) -> None: ...

        async def _flush_buffered_events(self, execution: _TurnExecution) -> None: ...

        async def _transition_execution(
            self,
            execution: _TurnExecution,
            status: str,
            error: str = "",
            *,
            failure_code: str = "",
            retryable: bool = False,
        ) -> bool: ...

        async def _maybe_generate_session_title(
            self,
            *,
            execution: _TurnExecution,
            session_id: str,
            ui_language: str,
        ) -> None: ...

    async def _release_execution_leases(
        self, execution: _TurnExecution, payload: dict[str, Any]
    ) -> None:
        """Release the session lease and mastery path leases for one turn.

        Safe to call twice: completed turns release early, before detached
        title work (LEAR-121), and the ``finally`` safety net then finds
        nothing left to free. Path leases release by turn id, not by the
        path the turn started on: mastery_switch can move a turn onto a
        different path mid-flight, and freeing the original id would
        release someone else's lease while leaking this turn's own.
        """
        if bool(payload.get("mastery_path_lease_managed")):
            from deeptutor.learning.storage import LearningStore

            with contextlib.suppress(Exception):
                await asyncio.shield(
                    asyncio.to_thread(
                        LearningStore().release_leases_for_turn, execution.turn_id
                    )
                )
        if execution.lease is not None and self.coordinator is not None:
            lease = execution.lease
            execution.lease = None
            with contextlib.suppress(Exception):
                await self.coordinator.release_turn(lease)

    async def _run_detached_title(
        self,
        *,
        execution: _TurnExecution,
        session_id: str,
        ui_language: str,
    ) -> None:
        """Generate the session title after the turn's leases are released.

        Flushes afterwards so the session_meta event reaches the persisted
        backlog even though the turn execution is already deregistered.
        """
        try:
            await self._maybe_generate_session_title(
                execution=execution,
                session_id=session_id,
                ui_language=ui_language,
            )
            await self._flush_buffered_events(execution)
        except Exception:
            # Not debug: this step is the only thing that names a
            # conversation, and it has no other error surface.
            logger.warning(
                "Session title generation failed for turn %s",
                execution.turn_id,
                exc_info=True,
            )

    @workspace_writer
    async def _run_turn(self, execution: _TurnExecution) -> None:
        payload = execution.payload
        session_id = execution.session_id
        capability_name = execution.capability
        workspace_mode = _workspace_mode(payload.get("workspace_mode"), capability=capability_name)
        mastery_lease_managed = bool(payload.get("mastery_path_lease_managed"))
        turn_id = execution.turn_id
        attachments = []
        attachment_records = []
        assistant_events: list[dict[str, Any]] = []
        assistant_content = ""
        provider_response_state: dict[str, Any] | None = None
        context: UnifiedContext | None = None
        # Keep every published answer segment, including commentary before tools.
        content_segments: list[tuple[str | None, str]] = []

        def _persisted_answer() -> str:
            # clean_thinking_tags is a second line of defence: providers that
            # inline <think> in the content channel are split at streaming
            # time by the agent loop, but anything that slips through must
            # never be persisted as the user-facing answer.
            return _assemble_persisted_answer(content_segments)

        # Files the model generated this turn (exec artifacts),
        # persisted as assistant-message attachments so the UI shows openable
        # cards. Deduped by URL across the turn's SOURCES events.
        generated_attachments: list[dict[str, Any]] = []
        seen_artifact_urls: set[str] = set()
        stream_done_sent = False
        llm_scope_token: Token[LLMConfig | None] | None = None
        reset_active_llm_selection: Callable[[Token[LLMConfig | None] | None], None] | None = None
        # One queue per turn for ``ask_user`` style pause-resume.
        # Created here (BEFORE the orchestrator runs) so the pipeline can
        # await on the awaitable we publish into ``context.metadata``.
        # Cleaned up unconditionally in the outer ``finally``.
        reply_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._reply_queues[turn_id] = reply_queue
        inbox = TurnInbox()
        self._inboxes[turn_id] = inbox

        async def _wait_for_user_reply() -> dict[str, Any] | None:
            # Publish the pause so a turn that wants the same mastery path can
            # tell "busy generating" apart from "parked, learner walked away".
            entered_waiting = await self.store.transition_turn(
                execution.turn_id,
                "waiting_input",
                expected_status="running",
                fencing_token=(
                    execution.lease.fencing_token if execution.lease is not None else None
                ),
            )
            if not entered_waiting:
                execution.lease_lost = self.coordinator is not None
                raise asyncio.CancelledError
            execution.awaiting_user_reply = True
            try:
                return await reply_queue.get()
            finally:
                execution.awaiting_user_reply = False
                # Restore the active execution state before the loop resumes or
                # the outer cancellation handler performs its terminal CAS.
                # A stale fencing token is rejected by the repository.
                with contextlib.suppress(Exception):
                    await asyncio.shield(
                        self.store.transition_turn(
                            execution.turn_id,
                            "running",
                            expected_status="waiting_input",
                            fencing_token=(
                                execution.lease.fencing_token
                                if execution.lease is not None
                                else None
                            ),
                        )
                    )

        from deeptutor.services.llm.metrics import TurnUsage, current_usage

        usage_token = current_usage.set(
            TurnUsage(session_id=session_id, turn_id=turn_id, source=capability_name)
        )
        try:
            from deeptutor.core.context import Attachment, TurnRuntimeContext, UnifiedContext
            from deeptutor.modules.catalog import require_module
            from deeptutor.services.learning_journal import get_learning_journal_store
            from deeptutor.services.model_selection.runtime import (
                activate_llm_selection,
            )
            from deeptutor.services.model_selection.runtime import (
                reset_llm_selection as reset_active_llm_selection,
            )
            from deeptutor.services.workspace import get_content_workspace_service

            request_config = dict(payload.get("config", {}) or {})
            followup_question_context = _extract_followup_question_context(
                {"followup_question_context": payload.get("followup_question_context")}
            )
            side_chat_context = _extract_side_chat_context(
                {"selection_tutor_context": payload.get("selection_tutor_context")}
            )
            if side_chat_context:
                side_chat_context = await _resolve_side_chat_context(
                    self.store,
                    side_chat_context,
                )
            persist_user_message = bool(payload.get("persist_user_message", True))
            is_regenerate = bool(payload.get("regenerate", False))
            raw_user_content = str(payload.get("content", "") or "")
            # Edit-branching tip: when the FE includes ``parent_message_id``
            # (even as ``null``), the new user message attaches at that
            # exact parent — creating a sibling of any existing children
            # and forcing LLM context to come from that parent's ancestor
            # chain only. When the key is absent (legacy callers), the
            # store auto-appends to the latest message in the session.
            branch_parent_explicit = "parent_message_id" in payload
            branch_parent_raw = payload.get("parent_message_id")
            branch_parent_id: int | None
            if branch_parent_explicit:
                try:
                    branch_parent_id = (
                        int(branch_parent_raw) if branch_parent_raw is not None else None
                    )
                except (TypeError, ValueError):
                    branch_parent_id = None
                    branch_parent_explicit = False
            else:
                branch_parent_id = None
            history_references = payload.get("history_references", []) or []
            question_notebook_references = payload.get("question_notebook_references", []) or []
            book_context_result = SourceContext()
            # mastery-only: dead deeptutor.book.context branch removed
            pass
            book_references = book_context_result.references
            history_context = ""
            question_bank_context = ""
            book_context = book_context_result.text

            import base64 as _b64
            import uuid as _uuid

            from deeptutor.services.storage import get_attachment_store

            for item in payload.get("attachments", []):
                record = {
                    "type": item.get("type", "file"),
                    "url": item.get("url", ""),
                    "base64": item.get("base64", ""),
                    "filename": item.get("filename", ""),
                    "mime_type": item.get("mime_type", ""),
                    "id": item.get("id", "") or _uuid.uuid4().hex[:12],
                }
                attachment_records.append(record)

            # Persist original bytes to the attachment store before extraction
            # so the frontend preview drawer can fetch the file later. The
            # extractor will clear base64 on documents to keep DB rows lean,
            # but the URL we record here outlives that pruning. Upload errors
            # are non-fatal — extraction still runs from the in-memory base64.
            attachment_store = get_attachment_store()
            materialize_session = getattr(attachment_store, "materialize_session", None)
            if callable(materialize_session):
                try:
                    await materialize_session(session_id)
                except OSError as exc:
                    logger.warning("could not move previous attachments into workspace: %s", exc)
            for record in attachment_records:
                if record.get("url"):
                    continue  # already hosted (e.g. legacy URL)
                b64 = record.get("base64") or ""
                if not b64:
                    continue
                try:
                    raw_bytes = _b64.b64decode(b64, validate=False)
                except Exception as exc:
                    logger.warning(
                        "skipping attachment upload for %r: invalid base64 (%s)",
                        record.get("filename"),
                        exc,
                    )
                    continue
                try:
                    record["url"] = await attachment_store.put(
                        session_id=session_id,
                        attachment_id=record["id"],
                        filename=record.get("filename", "") or "file",
                        data=raw_bytes,
                        mime_type=record.get("mime_type", "") or "",
                    )
                except Exception as exc:
                    logger.warning(
                        "attachment store rejected %r: %s",
                        record.get("filename"),
                        exc,
                    )

            from deeptutor.utils.document_extractor import extract_documents_from_records

            # Keep the built-in extractor as a graceful fallback, then replace
            # every PDF's result with the configured parser output. Running the
            # configured parser regardless of a native text layer is what lets
            # OCR/layout engines see scanned pages and figures.
            # A quote is text the learner pointed at, not a document: read it
            # back as-is and keep it out of extraction.
            quotes = read_quotes(attachment_records)
            quote_records = [r for r in attachment_records if is_quote(r)]
            document_texts, attachment_records = extract_documents_from_records(
                [r for r in attachment_records if not is_quote(r)]
            )
            attachment_records = quote_records + attachment_records
            pdf_records = [
                record
                for record in attachment_records
                if str(record.get("filename") or "").lower().endswith(".pdf")
            ]
            pdf_names = {
                str(record.get("id") or ""): str(record.get("filename") or "PDF attachment")
                for record in pdf_records
            }

            loop = asyncio.get_running_loop()

            def _attachment_progress(attachment_id: str, phase: str, message: str) -> None:
                loop.call_soon_threadsafe(
                    lambda: asyncio.create_task(
                        self._publish_live_event(
                            execution,
                            StreamEvent(
                                type=StreamEventType.PROGRESS,
                                source="attachment_parsing",
                                stage=phase,
                                content=message,
                                metadata={
                                    "attachment_id": attachment_id,
                                    "filename": pdf_names.get(attachment_id, "PDF attachment"),
                                    "phase": phase,
                                },
                            ),
                        )
                    )
                )

            for record in pdf_records:
                _attachment_progress(
                    str(record.get("id") or ""),
                    "received",
                    "PDF uploaded to DeepTutor",
                )

            attachment_records, document_texts = await parse_chat_pdf_attachments(
                attachment_records,
                attachment_store=attachment_store,
                session_id=session_id,
                document_texts=document_texts,
                on_progress=_attachment_progress,
            )

            # Immersive reading: the page the user is currently looking at
            # Embedded images harvested out of office documents during
            # extraction arrive with base64 and no URL — host them too so
            # message previews survive the base64 pruning below and the
            # reader pane can display them.
            for record in attachment_records:
                if record.get("url") or not record.get("base64"):
                    continue
                try:
                    raw_bytes = _b64.b64decode(record["base64"], validate=False)
                except Exception as exc:
                    logger.warning(
                        "skipping embedded-image upload for %r: invalid base64 (%s)",
                        record.get("filename"),
                        exc,
                    )
                    continue
                try:
                    record["url"] = await attachment_store.put(
                        session_id=session_id,
                        attachment_id=record.get("id") or _uuid.uuid4().hex[:12],
                        filename=record.get("filename", "") or "image",
                        data=raw_bytes,
                        mime_type=record.get("mime_type", "") or "",
                    )
                except Exception as exc:
                    logger.warning(
                        "attachment store rejected embedded image %r: %s",
                        record.get("filename"),
                        exc,
                    )

            attachments = [
                Attachment(
                    type=r.get("type", "file"),
                    url=r.get("url", ""),
                    base64=r.get("base64", ""),
                    filename=r.get("filename", ""),
                    mime_type=r.get("mime_type", ""),
                    id=r.get("id", ""),
                    extracted_text=r.get("extracted_text", ""),
                )
                for r in attachment_records
            ]
            # DB persistence copy: drop base64 unconditionally now that the
            # original bytes live in the attachment store. Image attachments
            # used to keep base64 here (which bloated message rows); the URL
            # is now the stable source for previews.
            persisted_attachment_records = [
                {
                    **{k: v for k, v in r.items() if k != "base64"},
                    "base64": "",
                }
                for r in attachment_records
            ]

            # Images attached in earlier turns of this conversation stay
            # readable (#1438): re-attach them (URL-only; the multimodal layer
            # resolves the bytes from the attachment store at request time) so
            # a vision model keeps seeing an image the learner attached before.
            # Text attachments are not repeated here — the source inventory's
            # historical walk already serves them. A side chat is deliberately
            # isolated from its own conversation's context.
            if not side_chat_context:
                from deeptutor.services.session.source_inventory import (
                    collect_prior_image_attachments,
                )

                prior_images = await collect_prior_image_attachments(
                    self.store,
                    session_id=session_id,
                    leaf_message_id=branch_parent_id,
                    exclude_urls={
                        str(r.get("url") or "") for r in attachment_records if r.get("url")
                    },
                )
                attachments.extend(
                    Attachment(
                        type="image",
                        url=rec["url"],
                        base64="",
                        filename=rec.get("filename", ""),
                        mime_type=rec.get("mime_type", ""),
                        id=rec.get("id", ""),
                        # Prior-turn images are labelled for the model (#2632):
                        # without the marker the multimodal layer presents them
                        # like current-turn uploads.
                        historical=bool(rec.get("historical", False)),
                        source_message_id=str(rec.get("source_message_id", "") or ""),
                    )
                    for rec in prior_images
                )

            sidebar_system_context = ""
            if side_chat_context:
                sidebar_system_context = _format_side_chat_context(
                    side_chat_context,
                    language=str(payload.get("language", "en") or "en"),
                )

            # Quiz follow-up context is part of the child session's durable
            # history and is inserted exactly once. Selection tutoring is
            # intentionally different: its source passage remains a per-turn
            # sidebar context and must not be copied into chat history.
            if followup_question_context:
                existing_messages = await self.store.get_messages_for_context(
                    session_id, leaf_message_id=branch_parent_id
                )
                if not existing_messages:
                    await self.store.add_message(
                        session_id=session_id,
                        role="system",
                        content=_format_followup_question_context(
                            followup_question_context,
                            language=str(payload.get("language", "en") or "en"),
                        ),
                        capability=capability_name or "chat",
                    )

            llm_config, llm_scope_token = activate_llm_selection(payload.get("llm_selection"))
            # Mastery is the only workspace, so the tutoring history plan is
            # the only plan.
            builder = self._create_context_builder()

            async def _emit_context_event(event: StreamEvent) -> None:
                if event.source in {"context", "context_builder"}:
                    return
                await self._publish_live_event(execution, event)

            history_result = await builder.build(
                session_id=session_id,
                llm_config=llm_config,
                language=payload.get("language", "en"),
                on_event=_emit_context_event,
                leaf_message_id=branch_parent_id,
            )
            # One snapshot per turn; selected-text tutoring stays independent
            # of an unrelated mission from earlier conversations (#1407).
            learning_journal_context = ""
            if not side_chat_context:
                try:
                    learning_journal_context = get_learning_journal_store().injection_markdown()
                except (OSError, ValueError):
                    logger.exception("Unable to read the learning journal; preserving its file")

            # Chat capability uses the lightweight manifest + read_source
            # affordance (no upstream LLM call, no wholesale-dump into the
            # user message). All other capabilities keep the legacy concat
            # path because their internal pipelines consume the named blocks
            # (``[Notebook Context]`` etc.) directly.
            is_chat_capability = (capability_name or "") in {"", "chat"}

            source_manifest_text = ""
            source_index: dict[str, str] = {}

            if is_chat_capability:
                from deeptutor.services.session.source_inventory import (
                    build_inventory,
                    render_manifest,
                )

                # Mastery-only (LEAR-129): notebook record resolution was
                # removed with the notebook surface. The inventory builder
                # still accepts fresh records; books and attachments carry
                # every source a mastery turn can cite.
                # Current turn ordinal = (#user messages on this branch's
                # ancestor chain) + 1. ``_count_branch_user_turns`` walks
                # the same lineage the inventory builder uses, so we agree
                # on what "turn N" means for the historical labels.
                current_turn_ordinal = (
                    await _count_branch_user_turns(self.store, session_id, branch_parent_id) + 1
                )
                inventory = await build_inventory(
                    self.store,
                    session_id=session_id,
                    leaf_message_id=branch_parent_id,
                    current_turn_ordinal=current_turn_ordinal,
                    fresh_attachment_records=attachment_records,
                    fresh_book_context_text=book_context,
                    fresh_book_references=book_references,
                    fresh_history_session_ids=history_references,
                    fresh_question_entry_ids=question_notebook_references,
                    language=str(payload.get("language", "en") or "en"),
                )
                source_manifest_text, source_index = render_manifest(inventory)
                effective_user_message = with_quotes(raw_user_content, quotes)
            else:
                # Mastery-only: notebook analysis was removed.

                if history_references:
                    from deeptutor.services.session.source_inventory import (
                        serialize_referenced_transcript,
                    )

                    history_records: list[dict[str, Any]] = []
                    for session_ref in history_references:
                        history_session_id = str(session_ref or "").strip()
                        if not history_session_id:
                            continue

                        history_session = await self.store.get_session(history_session_id)
                        if not history_session:
                            continue

                        history_messages = await self.store.get_messages_for_context(
                            history_session_id
                        )
                        transcript = serialize_referenced_transcript(
                            history_session,
                            history_messages,
                            language=str(payload.get("language", "en") or "en"),
                        )
                        if not transcript:
                            continue

                        history_summary = str(
                            history_session.get("compressed_summary", "") or ""
                        ).strip()
                        if not history_summary:
                            history_summary = _clip_text(
                                " ".join(
                                    str(message.get("content", "") or "").strip()
                                    for message in history_messages[-4:]
                                    if str(message.get("content", "") or "").strip()
                                ),
                                limit=400,
                            )
                        if not history_summary:
                            history_summary = f"{len(history_messages)} messages"

                        history_records.append(
                            {
                                "id": history_session_id,
                                "notebook_id": "__history__",
                                "notebook_name": "History",
                                "title": str(
                                    history_session.get("title", "") or "Untitled session"
                                ),
                                "summary": history_summary,
                                "output": transcript,
                                "metadata": {
                                    "session_id": history_session_id,
                                    "source": "history",
                                },
                            }
                        )

                    if history_records:
                        # Mastery-only: notebook analysis was removed; use the
                        # plain transcript fallback below.
                        history_context = ""
                        if not history_context.strip():
                            MAX_FALLBACK_CHARS = 8000
                            parts: list[str] = []
                            total = 0
                            for record in history_records:
                                output = record.get("output")
                                if not output:
                                    continue
                                part = f"## Session: {record.get('title', 'Untitled')}\n{output}"
                                if total + len(part) > MAX_FALLBACK_CHARS:
                                    remaining = MAX_FALLBACK_CHARS - total
                                    if remaining > 100:
                                        parts.append(part[:remaining] + "\n...(truncated)")
                                    break
                                parts.append(part)
                                total += len(part)
                            history_context = "\n\n".join(parts)

                if question_notebook_references:
                    question_bank_context = await _build_question_bank_context(
                        self.store, question_notebook_references
                    )

                effective_user_message = raw_user_content
                context_parts: list[str] = []
                if quotes:
                    context_parts.append(quote_block(quotes))
                if document_texts:
                    context_parts.append("[Attached Documents]\n" + "\n\n".join(document_texts))
                if book_context:
                    context_parts.append(f"[Book Context]\n{book_context}")
                if history_context:
                    context_parts.append(f"[History Context]\n{history_context}")
                if question_bank_context:
                    context_parts.append(f"[Question Bank Context]\n{question_bank_context}")
                if context_parts:
                    context_parts.append(f"[User Question]\n{raw_user_content}")
                    effective_user_message = "\n\n".join(context_parts)

            # A mastery topic carries materials the learner chose once, in the
            # create-topic wizard. They grounded the outline and were then never
            # seen again: the tutor taught the learner's own book from parametric
            # memory while its prompt claimed to teach *from* it.
            #
            # Deliberately NOT fed into ``source_index``: that key is what wakes
            # the explore_context pre-pass, which forces a bounded "read
            # everything relevant" investigation before the tutor's first LLM
            # call — the right posture for chat, wrong for tutoring, where the
            # model should decide for itself, turn by turn, whether a knowledge
            # point needs the source text at all. Mastery instead gets its own
            # index (``mastery_topic_source_index``) that only
            # ``MasteryLoopCapability`` wires to ``read_source``, so the manifest
            # (rendered into ``context.source_manifest`` below) is the only thing
            # every turn pays for; reading a material is the tutor's own call.
            #
            # Guarded on an empty chat-path index so materials the learner
            # attached to *this turn* (which took the chat path above) always win.
            mastery_topic_source_index: dict[str, str] = {}
            if workspace_mode == WORKSPACE_MODE_MASTERY and not source_index:
                topic_path_id = _mastery_path_id(payload.get("mastery_path_id"))
                if topic_path_id:
                    source_manifest_text, mastery_topic_source_index = await asyncio.to_thread(
                        _topic_material_manifest, topic_path_id
                    )

            # A card answer rides in on this turn's message, because posing a
            # question ends its turn. Rule on it before the tutor starts: the
            # card is on screen showing only what the learner picked, and the
            # verdict it is waiting for is already server-side.
            mastery_card_grade: dict[str, Any] | None = None
            mastery_card_rejection: dict[str, Any] | None = None
            mastery_card_skip: dict[str, Any] | None = None
            if workspace_mode == WORKSPACE_MODE_MASTERY:
                mastery_card_grade = await self._grade_submitted_card_answer(
                    execution,
                    path_id=_mastery_path_id(payload.get("mastery_path_id")),
                    answer=payload.get("mastery_answer") or {},
                )
                if mastery_card_grade and mastery_card_grade.get("reason") == "stale_card":
                    mastery_card_rejection = mastery_card_grade
                    mastery_card_grade = None
                # And its counterpart: a question the learner declined instead
                # of answering. Dropped here for the same reason a card answer
                # is graded here — the path must already be clear of it when
                # the tutor reads its first mastery_status.
                mastery_card_skip = await self._skip_card_question(
                    execution,
                    path_id=_mastery_path_id(payload.get("mastery_path_id")),
                    skip=payload.get("mastery_skip") or {},
                )

            # Agentic actions receive workspace behavior through loop
            # capabilities and tools. Standalone pipelines (Quiz, Research,
            # Visualize) cannot call those hooks, so give them a bounded,
            # explicit snapshot of the same workspace instead.
            if not is_chat_capability and capability_name not in {
                "ask_questions",
                "deep_solve",
                "mastery_path",
            }:
                workspace_context = ""
                # Mastery-only: notes/co-writer was removed. A legacy payload
                # carrying note ids must degrade cleanly instead of raising
                # ModuleNotFoundError; the turn proceeds with no note context.
                # Checked before the workspace branch because mastery is the
                # only workspace now, and the guard must still be reachable.
                if payload.get("note_document_id") and capability_name != "audio_overview":
                    logger.debug("Ignoring legacy note_document_id on a mastery-only build")
                if workspace_mode == WORKSPACE_MODE_MASTERY:
                    workspace_context = await asyncio.to_thread(
                        _mastery_action_context,
                        _mastery_path_id(payload.get("mastery_path_id")),
                        source_manifest_text,
                        mastery_topic_source_index,
                    )
                if workspace_context:
                    effective_user_message = (
                        f"[Workspace Context]\n{workspace_context}\n\n"
                        f"[User Question]\n{effective_user_message}"
                    )

            conversation_history = list(history_result.conversation_history)
            conversation_context_text = history_result.context_text

            # SQLite returns integer rowids; PocketBase returns its string
            # record ids. Both are opaque to this layer — they only flow into
            # ``parent_message_id`` chaining and the DONE reconcile metadata.
            new_user_message_id: int | str | None = None
            if persist_user_message:
                # Pass parent explicitly only when the FE pinned it (covers
                # both branched edits with a positive id and root edits
                # with explicit null). Otherwise let the store auto-append.
                parent_kwargs: dict[str, Any] = (
                    {"parent_message_id": branch_parent_id} if branch_parent_explicit else {}
                )
                new_user_message_id = await self.store.add_message(
                    session_id=session_id,
                    role="user",
                    content=raw_user_content,
                    capability=capability_name,
                    attachments=persisted_attachment_records,
                    metadata={
                        **_request_snapshot_metadata(
                            payload=payload,
                            content=raw_user_content,
                            capability=capability_name,
                            config=request_config,
                            attachments=persisted_attachment_records,
                            history_references=history_references,
                            question_notebook_references=question_notebook_references,
                            book_references=book_references,
                            llm_selection=payload.get("llm_selection"),
                        ),
                        # A recovered worker_lost turn may never have an
                        # assistant row. Keep its exact user-row association.
                        "turn_id": turn_id,
                    },
                    **parent_kwargs,
                )


            context = UnifiedContext(
                session_id=session_id,
                user_message=effective_user_message,
                conversation_history=conversation_history,
                enabled_tools=payload.get("tools"),
                # A side chat stays isolated from global memory and every
                # other auto-mounted built-in.
                allowed_builtin_tools=[] if side_chat_context else None,
                active_capability=payload.get("capability"),
                knowledge_bases=payload.get("knowledge_bases", []),
                attachments=attachments,
                config_overrides=request_config,
                language=payload.get("language", "en"),
                learning_journal_context=learning_journal_context,
                sidebar_context=sidebar_system_context,
                source_manifest=source_manifest_text,
                runtime=TurnRuntimeContext(
                    model_history=getattr(history_result, "model_history", None),
                    previous_model_turn=getattr(history_result, "previous_model_turn", None),
                    turn_id=turn_id,
                    wait_for_user_reply=_wait_for_user_reply,
                    drain_user_inputs=inbox.drain,
                    subagent_consult_budget=payload.get("subagent_consult_budget"),
                    workspace=get_content_workspace_service().create_runtime_context(
                        capability=capability_name,
                        session_id=session_id,
                        turn_id=turn_id,
                        workspace_id=payload.get("_content_workspace_id"),
                        instructions=payload.get("_workspace_instructions"),
                    ),
                ),
                metadata={
                    "conversation_summary": history_result.conversation_summary,
                    "conversation_context_text": conversation_context_text,
                    "history_token_count": history_result.token_count,
                    "history_budget": history_result.budget,
                    "reply_language_fixed": bool(payload.get("_reply_language_fixed")),
                    "turn_id": turn_id,
                    "question_followup_context": followup_question_context or {},
                    "side_chat_context": side_chat_context or {},
                    "history_references": history_references,
                    "question_notebook_references": question_notebook_references,
                    "book_references": book_references,
                    "mastery_path_id": _mastery_path_id(payload.get("mastery_path_id")),
                    "mastery_mode": workspace_mode == WORKSPACE_MODE_MASTERY,
                    "mastery_learner_message": raw_user_content,
                    "mastery_learner_message_id": new_user_message_id
                    or (payload.get("regenerated_from_message_id") if is_regenerate else None),
                    # What this conversation is doing. It picks the tutor's
                    # prompt block and decides which tools will run, so it has
                    # to reach the turn context, not just the payload. Raw:
                    # "never recorded" is a distinct state from any mode.
                    "mastery_session_mode": payload.get("mastery_session_mode"),
                    # The ruling this turn opened with, when it opened with one.
                    # The tutor reads it as a seed rather than grading again.
                    "mastery_card_grade": mastery_card_grade or {},
                    "mastery_card_rejection": mastery_card_rejection or {},
                    # The question this turn opened by dropping, if it did.
                    "mastery_card_skip": mastery_card_skip or {},
                    # Whether the message is a pick on the open card at all,
                    # graded or not: "A" is an answer, not something to search.
                    "mastery_card_answered": workspace_mode == WORKSPACE_MODE_MASTERY
                    and bool(payload.get("mastery_answer")),
                    "mastery_path_lease_managed": mastery_lease_managed,
                    # Immersive reading: the open material activates the reading
                    # capability and binds its tools; the viewport tells the
                    # model where the user is actually looking.
                    "note_document_id": payload.get("note_document_id"),
                    "note_generation": payload.get("note_generation") or {},
                    "book_context": book_context,
                    "book_context_warnings": book_context_result.warnings,
                    "question_bank_context": question_bank_context,
                    "llm_selection": payload.get("llm_selection") or {},
                    "llm_model": str(getattr(llm_config, "model", "") or ""),
                    "llm_provider": str(getattr(llm_config, "provider_name", "") or ""),
                    "llm_reasoning_effort": str(getattr(llm_config, "reasoning_effort", "") or ""),
                    "capability_route": payload.get("capability_route"),
                    # Per-turn full-text payload for read_source. Empty when
                    # the manifest is empty (non-chat capabilities, or chat
                    # turns with no attached sources). Consumed by the chat
                    # pipeline's tool kwargs injector, and — a non-empty value
                    # here specifically — by the explore_context pre-pass.
                    "source_index": source_index,
                    # A mastery topic's materials, read on demand by the
                    # tutor's own read_source calls (see
                    # ``MasteryLoopCapability.augment_kwargs``). Kept separate
                    # from ``source_index`` so topic materials never trigger
                    # explore_context's forced pre-pass.
                    "mastery_topic_source_index": {
                        **mastery_topic_source_index,
                        **getattr(history_result, "history_sources", {}),
                    },
                },
            )

            pending_done_event: StreamEvent | None = None
            async for event in self.turn_engine.execute(context):
                if event.type == StreamEventType.SESSION:
                    continue
                if event.type == StreamEventType.DONE:
                    pending_done_event = event
                    if event.metadata.get("usage_summary"):
                        assistant_events.append(event.to_dict())
                    capability_route = payload.get("capability_route")
                    if isinstance(capability_route, dict):
                        pending_done_event.metadata = {
                            **pending_done_event.metadata,
                            "capability_route": dict(capability_route),
                        }
                    continue
                payload_event = await self._publish_live_event(execution, event)
                if payload_event.get("type") not in {"done", "session"}:
                    # Cards and tool calls render between runs of answer
                    # text. Persist the exact boundary each one sat at so a
                    # reloaded turn lays the answer out the way it streamed,
                    # and so future context can replay assistant -> user ->
                    # assistant in order.
                    _stamp_content_offset(payload_event, _persisted_answer)
                    assistant_events.append(payload_event)
                if _should_capture_assistant_content(event):
                    call_id = (event.metadata or {}).get("call_id")
                    content_segments.append((str(call_id) if call_id else None, event.content))
                for attachment in artifact_attachments(event):
                    if attachment["url"] not in seen_artifact_urls:
                        seen_artifact_urls.add(attachment["url"])
                        generated_attachments.append(attachment)

            provider_response_state = normalize_provider_response_state(
                context.runtime.provider_response_state
            )
            assistant_provider_metadata = {
                **(
                    {"provider_response_state": provider_response_state}
                    if provider_response_state
                    else {}
                ),
                **(
                    {"model_turn": context.runtime.model_turn} if context.runtime.model_turn else {}
                ),
            } or None
            if side_chat_context:
                # Persist the identity beside the prompt so a future backfill
                # does not have to parse localized instructions. The preference
                # on the thread remains the canonical anchor.
                source_message_id = side_chat_context.get("quoted_message_id")
                if source_message_id is None and side_chat_context.get("selected_text"):
                    source_message_id = side_chat_context.get("source_message_id")
                if source_message_id is not None:
                    assistant_provider_metadata = assistant_provider_metadata or {}
                    assistant_provider_metadata[SOURCE_MESSAGE_METADATA_KEY] = {
                        "message_id": source_message_id,
                        "role": str(side_chat_context.get("source_message_role") or ""),
                    }

            # A mastery turn may have changed which path it is on
            # (``mastery_switch`` / ``mastery_leave``). The conversation's
            # stored preference already followed it; tell the open client too,
            # so what it shows as "currently mastering" is not the path the
            # turn merely started on.
            await self._publish_mastery_path_change(
                execution,
                capability_name=capability_name,
                started_on=_mastery_path_id(payload.get("mastery_path_id")),
                ended_on=str(context.metadata.get("mastery_path_id") or ""),
                mastery_mode=mastery_lease_managed,
            )
            # …and it may have changed what the conversation is *doing*
            # (``mastery_mode``). Same reason as the path above: the stored
            # preference already followed it, the open client has not.
            await self._publish_mastery_mode_change(
                execution,
                started_in=str(payload.get("mastery_session_mode") or ""),
                ended_in=str(context.metadata.get("mastery_session_mode") or ""),
            )

            # Office binaries the browser cannot render need their text pulled
            # out now, while the files are still on disk, or their preview card
            # opens empty. Skipped on the cancelled path below: that one is
            # already unwinding and must not start new blocking work.
            await fill_preview_text(generated_attachments)

            # Persist every published content segment. English only: no CJK
            # Markdown emphasis repair runs on this branch.
            assistant_content = _persisted_answer()

            # Assistant continues the same branch as the user message it
            # answers. If we just persisted a new user row we chain off
            # that; if we did not (regenerate path) and the caller pinned a
            # parent, we use it; otherwise we let the store auto-append
            # (legacy behavior).
            if new_user_message_id is not None:
                assistant_message_id = await self.store.add_message(
                    session_id=session_id,
                    role="assistant",
                    content=assistant_content,
                    capability=capability_name,
                    events=[],
                    attachments=generated_attachments or None,
                    parent_message_id=new_user_message_id,
                    metadata=assistant_provider_metadata,
                )
            elif branch_parent_explicit:
                assistant_message_id = await self.store.add_message(
                    session_id=session_id,
                    role="assistant",
                    content=assistant_content,
                    capability=capability_name,
                    events=[],
                    attachments=generated_attachments or None,
                    parent_message_id=branch_parent_id,
                    metadata=assistant_provider_metadata,
                )
            elif is_regenerate and payload.get("regenerated_from_message_id") is not None:
                # Regenerate reuses the saved user row. PocketBase ids are
                # strings, so they cannot travel through the SQLite-only
                # parent_message_id request field, but the assistant still
                # needs an explicit link to hide an older failed attempt.
                assistant_message_id = await self.store.add_message(
                    session_id=session_id,
                    role="assistant",
                    content=assistant_content,
                    capability=capability_name,
                    events=[],
                    attachments=generated_attachments or None,
                    parent_message_id=payload["regenerated_from_message_id"],
                    metadata=assistant_provider_metadata,
                )
            else:
                assistant_message_id = await self.store.add_message(
                    session_id=session_id,
                    role="assistant",
                    content=assistant_content,
                    capability=capability_name,
                    events=[],
                    attachments=generated_attachments or None,
                    metadata=assistant_provider_metadata,
                )
            await self.store.link_turn_message(turn_id, assistant_message_id)
            turn_status, turn_error = _resolve_turn_outcome(
                assistant_events,
                pending_done_event,
            )
            failure_code, retryable = _resolve_turn_failure_metadata(assistant_events)
            if pending_done_event is None:
                pending_done_event = StreamEvent(
                    type=StreamEventType.DONE,
                    source=capability_name,
                    metadata={"status": turn_status},
                )
            else:
                pending_done_event.metadata = {
                    **pending_done_event.metadata,
                    "status": turn_status,
                }
            if failure_code:
                pending_done_event.metadata["error_code"] = failure_code
            if retryable:
                pending_done_event.metadata["retryable"] = True
            # Attach the persisted row ids so the frontend can reconcile its
            # optimistic (negative) message ids with a targeted in-place swap
            # instead of refetching and re-rendering the whole session.
            accepted_user_message_id = new_user_message_id
            if accepted_user_message_id is None and is_regenerate:
                accepted_user_message_id = payload.get("regenerated_from_message_id")
            persisted_ids = {
                key: value
                for key, value in (
                    ("user_message_id", accepted_user_message_id),
                    ("assistant_message_id", assistant_message_id),
                )
                if value
            }
            if persisted_ids:
                pending_done_event.metadata = {**pending_done_event.metadata, **persisted_ids}
            # Mastery-only: note/co-writer block generation was removed. A legacy
            # note_generation payload is ignored rather than filed; nothing here
            # may import a deleted capability.
            if payload.get("note_generation") or payload.get("note_document_id"):
                logger.debug("Ignoring legacy note generation payload on a mastery-only build")
            # Commit all non-terminal events and the terminal row before DONE
            # becomes visible, through the one exception-safe finish
            # (LEAR-120). A storage failure still publishes DONE; only a
            # lost transition race counts as lease loss.
            transitioned, storage_failed = await TurnPersistence(self).finish(
                execution,
                status=turn_status,
                error=turn_error,
                failure_code=failure_code,
                retryable=retryable,
                done_event=pending_done_event,
            )
            if not transitioned and not storage_failed:
                execution.lease_lost = True
                raise asyncio.CancelledError
            stream_done_sent = True
            if not is_regenerate and turn_status == "completed":
                # Title generation is post-turn metadata. The turn is
                # terminal and persisted, so release its leases FIRST and
                # generate the title in a detached task (LEAR-121): a quick
                # reply must not be rejected while the up-to-20s title call
                # runs. The detached task flushes the session_meta event
                # itself when it lands; a reconnecting client reads it from
                # the persisted backlog like every other late event.
                current_usage.reset(usage_token)
                usage_token = None
                await self._release_execution_leases(execution, payload)
                title_task = asyncio.create_task(
                    self._run_detached_title(
                        execution=execution,
                        session_id=session_id,
                        ui_language=str(payload.get("language", "en") or "en"),
                    )
                )
                _DETACHED_TITLE_TASKS.add(title_task)
                title_task.add_done_callback(_DETACHED_TITLE_TASKS.discard)
            # Flush once every terminal/post-turn event (DONE, and the title
            # ``session_meta`` above) has been published, not before: a
            # client that reconnects after this task's ``finally`` pops
            # ``execution`` from ``_executions`` falls back entirely to this
            # persisted backlog, and ``subscribe_turn`` synthesises an
            # id-less DONE when it finds none there -- permanently orphaning
            # the just-persisted assistant reply from that client's
            # reconcile path (it can still see the message after a full
            # session reload, since the row itself is fine; only the
            # targeted in-place swap is unreachable).
            await self._flush_buffered_events(execution)
        except asyncio.CancelledError:
            if execution.lease_lost:
                # The owner can no longer prove it holds the fencing token.
                # Do not publish or persist anything else; leader recovery
                # preserves the shared stream and writes worker_lost.
                raise
            terminal_status = "failed" if execution.shutdown_requested else "cancelled"
            terminal_error = (
                "Server shutdown interrupted this turn"
                if execution.shutdown_requested
                else "Turn cancelled"
            )
            failure_code = "server_shutdown" if execution.shutdown_requested else ""
            retryable = execution.shutdown_requested
            # Best-effort: persist what the turn already produced (streamed
            # answer text, trace events, generated files) so cancelling a
            # turn does not erase visible work — files the model created are
            # on disk either way and must stay reachable. Shielded because
            # we are already unwinding a cancellation. Every step is
            # suppressed separately so the status update below always runs —
            # a turn left "running" gets mislabelled as a restart orphan.
            partial_content = _persisted_answer()
            if partial_content or generated_attachments or assistant_events:
                with contextlib.suppress(Exception):
                    assistant_message_id = await asyncio.shield(
                        self.store.add_message(
                            session_id=session_id,
                            role="assistant",
                            content=partial_content,
                            capability=capability_name,
                            events=[],
                            attachments=generated_attachments or None,
                            metadata=(
                                {
                                    **(
                                        {"provider_response_state": provider_response_state}
                                        if provider_response_state
                                        else {}
                                    ),
                                    **(
                                        {"model_turn": context.runtime.model_turn}
                                        if context and context.runtime.model_turn
                                        else {}
                                    ),
                                }
                                or None
                            ),
                        )
                    )
                    with contextlib.suppress(Exception):
                        await asyncio.shield(
                            self.store.link_turn_message(turn_id, assistant_message_id)
                        )
            # One exception-safe finish for the terminal state (LEAR-120):
            # flush, transition, publish ERROR+DONE, flush again.
            await TurnPersistence(self).finish(
                execution,
                status=terminal_status,
                error=terminal_error,
                failure_code=failure_code,
                retryable=retryable,
                done_event=(
                    None
                    if stream_done_sent
                    else StreamEvent(
                        type=StreamEventType.DONE,
                        source=capability_name,
                        metadata={
                            "status": terminal_status,
                            "error_code": failure_code,
                            "retryable": retryable,
                        },
                    )
                ),
                trailing_events=(
                    ()
                    if stream_done_sent
                    else (
                        StreamEvent(
                            type=StreamEventType.ERROR,
                            source=capability_name,
                            content=terminal_error,
                            metadata={
                                "turn_terminal": True,
                                "status": terminal_status,
                                "error_code": failure_code,
                                "retryable": retryable,
                            },
                        ),
                    )
                ),
            )
            stream_done_sent = True
            raise
        except Exception as exc:
            failure_code = str(getattr(exc, "error_code", "") or "")
            retryable_attr = getattr(exc, "retryable", None)
            retryable = retryable_attr if isinstance(retryable_attr, bool) else False
            resolved_failure_code = failure_code or "internal_error"
            if not failure_code and is_storage_locked_error(exc):
                resolved_failure_code = "storage_locked"
            resolved_retryable = retryable if failure_code else True
            # The learner never sees raw exception text (LEAR-135): one
            # mapped message per failure code, persisted and published.
            learner_text = learner_failure_message(resolved_failure_code, str(exc))
            if stream_done_sent:
                logger.error(
                    "Post-stream persistence for turn %s failed: %s",
                    turn_id,
                    exc,
                    exc_info=True,
                )
                # Suppress each step separately: a flush failure must not
                # also skip the status update, or the turn stays "running"
                # forever and gets mislabelled as a server-restart orphan.
                await TurnPersistence(self).finish(
                    execution,
                    status="failed",
                    error=learner_text,
                    failure_code=resolved_failure_code,
                    retryable=resolved_retryable,
                )
            else:
                logger.error("Turn %s failed: %s", turn_id, exc, exc_info=True)
                await TurnPersistence(self).finish(
                    execution,
                    status="failed",
                    error=learner_text,
                    failure_code=resolved_failure_code,
                    retryable=resolved_retryable,
                    done_event=StreamEvent(
                        type=StreamEventType.DONE,
                        source=capability_name,
                        metadata={
                            "status": "failed",
                            "error_code": resolved_failure_code,
                            "retryable": resolved_retryable,
                        },
                    ),
                    trailing_events=(
                        StreamEvent(
                            type=StreamEventType.ERROR,
                            source=capability_name,
                            content=learner_text,
                            metadata={
                                "turn_terminal": True,
                                "status": "failed",
                                "error_code": resolved_failure_code,
                                "retryable": resolved_retryable,
                            },
                        ),
                    ),
                )
        finally:
            if usage_token is not None:
                current_usage.reset(usage_token)
            if execution.flush_task is not None:
                execution.flush_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await execution.flush_task
            if llm_scope_token is not None and reset_active_llm_selection is not None:
                reset_active_llm_selection(llm_scope_token)
            # Drop the reply queue first — any in-flight ``submit_user_reply``
            # that finds the queue gone will return ``False`` rather than
            # accumulating on a dead turn.
            self._reply_queues.pop(turn_id, None)
            self._inboxes.pop(turn_id, None)
            # Leases normally release before detached title work
            # (LEAR-121); this call is the safety net for every other exit.
            await self._release_execution_leases(execution, payload)
            async with self._lock:
                current = self._executions.get(turn_id)
                if current is not None:
                    for subscriber in current.subscribers:
                        with contextlib.suppress(asyncio.QueueFull):
                            subscriber.queue.put_nowait(None)
                    self._executions.pop(turn_id, None)
            coordination_task = execution.coordination_task
            if (
                coordination_task is not None
                and coordination_task is not asyncio.current_task()
                and not coordination_task.done()
            ):
                coordination_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await coordination_task
            # Release turn-owned references here and let Python's generational
            # GC manage ordinary chat allocations. A full gc.collect() in a
            # worker thread still holds the GIL and delays this turn's DONE
            # frame and unrelated streams. Allocation-heavy workers retain
            # their explicit memory-reclamation boundary.
