"""Prepare bounded, objective-bound source-grounded lessons using the configured model.

Source identity and quotes are checked in code. The model's suitability judgment
is deliberately separate: it is not independent verification of scientific truth.
Images stay request-local; LearningStore only persists locators and observations.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import re
from typing import Any
import unicodedata

from deeptutor.core.capability_protocol import CapabilityPrerequisiteError
from deeptutor.learning.policy import find_knowledge_point
from deeptutor.services.rag.source_pages import (
    CATALOG_FILENAME,
    SOURCE_SCHEMA_VERSION,
    SourcePageError,
    SourceRef,
    public_source,
    resolve_source,
)

SCHEMA = 1
PREPARATION_VERSION = 2
MAX_LESSON_PAGES = 6


class LessonUnavailable(CapabilityPrerequisiteError):
    """Stop source-grounded tutoring, rather than silently fall back to guesses."""


def _selection_excerpt(text: str, chosen: dict[str, Any]) -> str:
    """Selection uses source IDs, not model-authored quotations as evidence."""
    if "quote" not in chosen:
        # A preview of the original, not the model's claimed supporting passage.
        # The complete candidate text and original pixels still go to inspection.
        return text[:300]
    quote = chosen["quote"]
    error = "The model's source quotation does not match the retrieved text."
    if not isinstance(quote, str) or not 8 <= len(quote) <= 300:
        raise LessonUnavailable(error)
    if quote in text:
        return quote

    # Legacy responses may change only Unicode composition or whitespace.
    # Keep offsets into the original so the stored excerpt is never rewritten.
    clusters: list[tuple[int, str]] = []
    for offset, char in enumerate(text):
        if unicodedata.combining(char) and clusters:
            start, value = clusters[-1]
            clusters[-1] = (start, value + char)
        else:
            clusters.append((offset, char))
    normalized: list[str] = []
    spans: list[tuple[int, int]] = []
    for start, value in clusters:
        for char in unicodedata.normalize("NFD", value):
            char = " " if char.isspace() else char
            if char == " " and normalized and normalized[-1] == " ":
                spans[-1] = (spans[-1][0], start + len(value))
            else:
                normalized.append(char)
                spans.append((start, start + len(value)))
    target = " ".join(unicodedata.normalize("NFD", quote).split())
    offset = "".join(normalized).find(target) if target else -1
    if offset >= 0:
        original = text[spans[offset][0] : spans[offset + len(target) - 1][1]]
        if " ".join(unicodedata.normalize("NFD", original).split()) == target:
            return original
    raise LessonUnavailable(error)


def _page_identity(candidate: dict[str, Any]) -> tuple[Any, ...]:
    ref = candidate["ref"]
    if ref.get("page_index") is not None:
        return ref["kb_ref"], ref["document_key"], ref["page_index"]
    return ref["kb_ref"], ref["document_key"], None, str(ref.get("node_id") or "")


def _balanced_candidates(groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Preserve retrieval breadth without spending the page budget on duplicates."""
    positions = [0] * len(groups)
    selected: list[dict[str, Any]] = []
    seen = set()
    while len(selected) < 12:
        added = False
        for i, group in enumerate(groups):
            while positions[i] < len(group):
                candidate = group[positions[i]]
                positions[i] += 1
                key = _page_identity(candidate)
                if key in seen:
                    continue
                seen.add(key)
                selected.append({**candidate, "id": f"c{len(selected)}"})
                added = True
                break
            if len(selected) == 12:
                break
        if not added:
            break
    return selected


def _enrich_pages(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Read only retrieved, authorized physical pages; retain parsed/OCR text."""
    import pymupdf

    for candidate in candidates:
        ref = SourceRef.model_validate(candidate["ref"])
        if ref.page_index is None:
            try:
                resolve_source(ref)
            except SourcePageError as exc:
                raise LessonUnavailable(str(exc)) from exc
            candidate["text"] = str(candidate.get("text") or "")[:8000]
            continue
        try:
            path = resolve_source(ref)
            with pymupdf.open(path) as pdf:
                if not 0 <= ref.page_index < len(pdf):
                    raise SourcePageError("The retrieved physical page is unavailable.")
                native = pdf[ref.page_index].get_text(sort=True).strip()
        except SourcePageError as exc:
            raise LessonUnavailable(str(exc)) from exc
        except (RuntimeError, ValueError) as exc:
            raise LessonUnavailable("The retrieved source page could not be read.") from exc
        parsed = candidate["text"]
        # Native page text supplies the surrounding explanation a short chunk
        # omits. Scanned PDFs still use OCR; original pixels remain mandatory.
        if not native:
            candidate["text"] = parsed[:8000]
        elif parsed in native:
            # On a long page, keep the window around the actual hit rather
            # than replacing it with an unrelated first-page prefix.
            start = max(0, native.find(parsed) - max(0, 8000 - len(parsed)) // 2)
            candidate["text"] = native[start : start + 8000]
        else:
            # Preserve OCR-only details even on a page with a long native text
            # layer. Never spend the entire budget on one text representation.
            parsed = parsed[:8000]
            remaining = 8000 - len(parsed)
            candidate["text"] = parsed + ("\n" + native[: remaining - 1] if remaining > 1 else "")
    return candidates


def _repair_candidates(
    candidates: list[dict[str, Any]], fresh: list[dict[str, Any]], ranking: dict[str, Any]
) -> list[dict[str, Any]]:
    # An insufficient set can still contain the evidence for most facets.
    # Preserve those explicitly selected pages before filling the repair budget.
    by_id = {c["id"]: c for c in candidates}
    selections = ranking.get("selected")
    if not isinstance(selections, list):
        selections = []
    useful = _balanced_candidates(
        [[by_id[s["id"]] for s in selections if isinstance(s, dict) and s.get("id") in by_id]]
    )[:MAX_LESSON_PAGES]
    useful_pages = {_page_identity(c) for c in useful}
    original = useful + [c for c in candidates if _page_identity(c) not in useful_pages]
    return _balanced_candidates([original, fresh])


def _normalize_focus(value: Any) -> str:
    """Compare focus text by its words, not its spacing or case."""
    return " ".join(str(value or "").split()).casefold()


def cached_lesson(
    store: Any, progress: Any, kp_id: str, config: Any, *, focus: str | None = None
) -> dict[str, Any] | None:
    """A cache hit is current, authorized evidence, never just a ready flag."""
    cached = progress.lesson_evidence.get(kp_id, {})
    model_key = _fingerprint(
        {
            "model": config.model,
            "binding": config.binding,
            "schema": SCHEMA,
            "preparation": PREPARATION_VERSION,
        }
    )
    if cached.get("model_fingerprint") != model_key:
        return None
    topic = store.get_topic(progress.book_id, progress=progress)
    if cached.get("course_intent_fingerprint") != _fingerprint(_course_intent(topic, progress)):
        return None
    if focus is not None and _normalize_focus(
        cached.get("coverage", {}).get("focus", "")
    ) != _normalize_focus(focus):
        return None
    # Keep concrete access/source failures visible to the automatic delivery
    # hook; unavailable evidence is not an unprepared objective (#1902).
    validate_evidence(store, progress, kp_id, cached, allow_partial=True)
    return cached


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _course_intent(topic: Any, progress: Any) -> dict[str, str]:
    # These inputs steer selection (#1902), but do not invalidate the factual
    # answer keys of already registered questions when teaching scope changes.
    return {
        "course_goal": str(getattr(getattr(topic, "metadata", None), "goal", ""))[:2000],
        "target_level": str(getattr(progress.learner_profile, "target_level", ""))[:500],
    }


def objective_fingerprint(progress: Any, kp_id: str) -> str:
    kp, module_id, _ = find_knowledge_point(progress, kp_id)
    if kp is None:
        raise LessonUnavailable("The learning objective no longer exists. Refresh the outline.")
    module = next(m for m in progress.modules if m.id == module_id)
    identity = kp.model_dump()
    identity["prerequisite_ids"] = sorted(identity["prerequisite_ids"])
    identity["topic_source_ids"] = sorted(identity["topic_source_ids"])
    return _fingerprint({"kp": identity, "module_objective": module.objective})


def selected_scope(topic: Any, progress: Any, kp_id: str) -> dict[str, list[str] | None]:
    kp, _, _ = find_knowledge_point(progress, kp_id)
    if kp is None:
        raise LessonUnavailable("Unknown learning objective.")
    sources = list(topic.sources if topic else [])
    ids = set(kp.topic_source_ids)
    if ids:
        if not ids.issubset({s.id for s in sources}):
            raise LessonUnavailable(
                "The objective's selected materials have changed. Refresh the outline."
            )
        sources = [s for s in sources if s.id in ids]
    scope: dict[str, list[str] | None] = {}
    for source in sources:
        if source.kind.value not in {"file", "knowledge_base"}:
            continue
        if not source.available:
            raise LessonUnavailable(
                "A selected material is unavailable. Restore it or update the outline."
            )
        if source.kind.value == "knowledge_base":
            from deeptutor.multi_user.knowledge_access import resolve_for_rag
            from deeptutor.services.workspace.knowledge import learning_source_access

            try:
                with learning_source_access([source.source_id]):
                    resource = resolve_for_rag(source.source_id)
            except Exception as exc:
                raise LessonUnavailable(
                    "Access to a selected knowledge base is unavailable."
                ) from exc
            if resource is None:
                raise LessonUnavailable("Access to a selected knowledge base is unavailable.")
            scope[source.source_id] = None
        else:
            kb = str(source.metadata.get("kb_name") or source.metadata.get("knowledge_base") or "")
            key = str(source.metadata.get("path") or source.source_id or "").replace("\\", "/")
            if not kb or not key:
                raise LessonUnavailable("A selected file has no knowledge-base locator.")
            if kb not in scope:
                scope[kb] = []
            if scope[kb] is not None:
                scope[kb].append(key)
    return scope


def _source_document_rows(
    raw_root: Path, keys: list[str] | None
) -> list[dict[str, str]]:
    """Source locators for indexed Markdown, text, Office and other files.

    Only physical PDF pages use ``source_pages.json``. Other indexed files
    keep provenance by path under ``raw`` and a content digest, so their
    evidence works without page numbers and without rebuilding the index.
    """
    from deeptutor.services.rag.source_pages import cached_source_digest
    from deeptutor.utils.file_types import FileTypeRouter

    raw = raw_root.resolve()
    if not raw.is_dir():
        return []
    if keys is None:
        candidates = [
            path
            for path in raw.rglob("*")
            if path.is_file()
            and not path.is_symlink()
            and path.suffix.lower() != ".pdf"
        ]
    else:
        candidates = []
        for key in sorted(set(keys)):
            if Path(key).suffix.lower() == ".pdf":
                continue
            path = raw / key
            if path.is_symlink():
                continue
            try:
                resolved = path.resolve()
                resolved.relative_to(raw)
            except (OSError, ValueError):
                continue
            if resolved.is_file():
                candidates.append(resolved)
    if not candidates:
        return []
    classified = FileTypeRouter.classify_files([str(path) for path in candidates])
    supported = set(classified.parser_files) | set(classified.text_files)
    rows: dict[str, dict[str, str]] = {}
    for path_str in sorted(supported):
        path = Path(path_str).resolve()
        try:
            key = path.relative_to(raw).as_posix()
            digest = cached_source_digest(path)
        except (OSError, ValueError):
            continue
        rows[key] = {"document_key": key, "source_digest": digest}
    return [rows[key] for key in sorted(rows)]


def scope_snapshot(
    topic: Any, progress: Any, kp_id: str, *, prepare_legacy: bool = False
) -> tuple[str, dict[str, Any]]:
    """Authorize KBs first, then fingerprint source catalogs and selection."""
    from deeptutor.multi_user.knowledge_access import resolve_for_rag
    from deeptutor.services.rag.embedding_signature import signature_from_embedding_config
    from deeptutor.services.rag.index_versioning import resolve_storage_dir_for_read
    from deeptutor.services.workspace.knowledge import learning_source_access

    scope = selected_scope(topic, progress, kp_id)
    snapshots: dict[str, Any] = {}
    with learning_source_access(list(scope)):
        for kb, keys in scope.items():
            try:
                resource = resolve_for_rag(kb)
            except Exception as exc:
                raise LessonUnavailable(
                    "Access to a selected knowledge base is unavailable."
                ) from exc
            if resource is None:
                raise LessonUnavailable("Access to a selected knowledge base is unavailable.")
            directory = Path(resource.base_dir) / resource.name
            storage = resolve_storage_dir_for_read(directory, signature_from_embedding_config())
            if storage is None:
                raise LessonUnavailable(
                    "A selected knowledge base has no compatible completed index. Re-index it or select a ready knowledge base."
                )
            catalog_dir = storage
            mode = "hybrid_page_index"
            raw = b""
            pages: list[dict[str, Any]] = []
            document_rows = _source_document_rows(directory / "raw", keys)
            if (storage / CATALOG_FILENAME).is_file():
                raw = (storage / CATALOG_FILENAME).read_bytes()
                catalog = json.loads(raw)
                if catalog.get("schema_version") != SOURCE_SCHEMA_VERSION:
                    raise LessonUnavailable(
                        "The selected source index needs an upgrade. Re-index the knowledge base."
                    )
                pages = [
                    p
                    for p in catalog.get("pages", [])
                    if p.get("page_index") is not None
                    and (keys is None or p.get("document_key") in keys)
                ]
            else:
                raw_dir = directory / "raw"
                if keys is None:
                    has_pdf = raw_dir.is_dir() and any(
                        path.is_file() and path.suffix.lower() == ".pdf"
                        for path in raw_dir.rglob("*")
                    )
                else:
                    has_pdf = any(Path(key).suffix.lower() == ".pdf" for key in keys)
                if has_pdf:
                    from deeptutor.services.rag.source_pages import legacy_page_index

                    try:
                        catalog_dir = legacy_page_index(
                            directory, storage, keys, build=prepare_legacy
                        )
                    except SourcePageError as exc:
                        if not document_rows:
                            raise LessonUnavailable(str(exc)) from exc
                        catalog_dir = storage
                        mode = "hybrid_index"
                    else:
                        mode = "legacy_page_bm25"
                        raw = (catalog_dir / CATALOG_FILENAME).read_bytes()
                        catalog = json.loads(raw)
                        if catalog.get("schema_version") != SOURCE_SCHEMA_VERSION:
                            raise LessonUnavailable(
                                "The selected source index needs an upgrade. Re-index the knowledge base."
                            )
                        pages = [
                            p
                            for p in catalog.get("pages", [])
                            if p.get("page_index") is not None
                            and (keys is None or p.get("document_key") in keys)
                        ]
                else:
                    mode = "hybrid_index"
            if not pages and not document_rows:
                raise LessonUnavailable(
                    "No indexed source evidence is available for the selected materials."
                )
            catalog_digest = hashlib.sha256(raw).hexdigest()
            if document_rows:
                encoded_documents = json.dumps(
                    document_rows, sort_keys=True, separators=(",", ":")
                ).encode("utf-8")
                catalog_digest = hashlib.sha256(
                    raw + b"\x00documents\x00" + encoded_documents
                ).hexdigest()
            snapshots[kb] = {
                "base_dir": resource.base_dir,
                "name": resource.name,
                "pages": pages,
                "documents": document_rows,
                "keys": sorted(
                    {p["document_key"] for p in pages}
                    | {d["document_key"] for d in document_rows}
                ),
                "version": storage.name,
                "page_storage": str(catalog_dir),
                "retrieval_mode": mode,
                "catalog_digest": catalog_digest,
            }
    selected = (
        [
            s.model_dump(exclude={"created_at", "position", "excerpt", "label"})
            for s in topic.sources
            if not kp_id
            or not find_knowledge_point(progress, kp_id)[0].topic_source_ids
            or s.id in find_knowledge_point(progress, kp_id)[0].topic_source_ids
        ]
        if topic
        else []
    )
    selected.sort(key=lambda s: s["id"])
    identity = {
        kb: {"keys": v["keys"], "version": v["version"], "catalog_digest": v["catalog_digest"]}
        for kb, v in snapshots.items()
    }
    return _fingerprint({"scope": scope, "selected": selected, "indices": identity}), snapshots


def validate_evidence(
    store: Any,
    progress: Any,
    kp_id: str,
    evidence: dict[str, Any],
    *,
    allow_partial: bool = False,
    pinned_pages: bool = False,
) -> None:
    """Fail closed unless ``evidence`` still authorizes this objective.

    ``pinned_pages`` is for an already issued question: it is bound to the
    exact source locators it cites, so an unrelated source added to the same
    knowledge base does not strand it (#2650).
    """
    topic = store.get_topic(progress.book_id, progress=progress)
    scope = selected_scope(topic, progress, kp_id)
    if not scope:
        if evidence:
            raise LessonUnavailable("This question's selected source materials have changed.")
        return
    if (
        not evidence
        or evidence.get("status") != "ready"
        or evidence.get("schema_version") != SCHEMA
    ):
        raise LessonUnavailable(
            "Prepare a verified source lesson before teaching or grading this objective."
        )
    if evidence.get("objective_fingerprint") != objective_fingerprint(progress, kp_id):
        raise LessonUnavailable("The objective changed since this lesson or question was prepared.")
    scope_key, indices = scope_snapshot(topic, progress, kp_id)
    if scope_key != evidence.get("scope_fingerprint"):
        if not pinned_pages:
            raise LessonUnavailable(
                "The selected sources or their index changed. Prepare the lesson again."
            )
        published = {
            (kb, page.get("document_key"), page.get("page_index"), page.get("source_digest"))
            for kb, snapshot in indices.items()
            for page in snapshot["pages"]
        }
        published |= {
            (kb, doc.get("document_key"), None, doc.get("source_digest"))
            for kb, snapshot in indices.items()
            for doc in snapshot.get("documents", [])
        }
        for entry in evidence.get("sources", []):
            ref = entry.get("ref") or {}
            cited = (
                ref.get("kb_ref"),
                ref.get("document_key"),
                ref.get("page_index"),
                ref.get("source_digest"),
            )
            if cited not in published:
                raise LessonUnavailable(
                    "This question's cited source material changed after it was asked, so its "
                    "answer key can no longer be verified; the answer was not graded. Tell the "
                    "learner, close the question with mastery_skip_question, then call "
                    "mastery_prepare_lesson and ask a new question."
                )
    from deeptutor.services.workspace.knowledge import learning_source_access

    try:
        with learning_source_access(list(scope)):
            for entry in evidence.get("sources", []):
                ref = SourceRef.model_validate(entry["ref"])
                if ref.kb_ref not in scope or (
                    scope[ref.kb_ref] is not None and ref.document_key not in scope[ref.kb_ref]
                ):
                    raise LessonUnavailable(
                        "A lesson source is outside the selected material scope."
                    )
                resolve_source(ref)
    except SourcePageError as exc:
        raise LessonUnavailable(str(exc)) from exc
    if not evidence.get("sources"):
        raise LessonUnavailable("The lesson has no verified source references.")
    # Legacy packets were published only after the complete-objective gate.
    # New partial packets permit supported explanation, not an arbitrary quiz.
    coverage = evidence.get("coverage", {})
    if not allow_partial and (
        coverage.get("complete", True) is not True or coverage.get("scope") == "focus"
    ):
        raise LessonUnavailable(
            "This packet supports a teaching slice, not an arbitrary assessment. Prepare assessment-bound source evidence before grading."
        )


def assessment_evidence(progress: Any, kp_id: str) -> dict[str, Any]:
    """The packet that may authorize assessment, independent of teaching focus.

    A later focus/teaching preparation overwrites ``lesson_evidence[kp_id]``,
    which used to destroy the objective-scoped packet assessment needs. The
    preserved ``assessment_evidence`` slot keeps that packet. Fall back to the
    live slot so unpackaged/legacy objective packets still work.
    """
    preserved = progress.assessment_evidence.get(kp_id, {})
    if preserved:
        return preserved
    return progress.lesson_evidence.get(kp_id, {})


def question_snapshot(store: Any, progress: Any, kp_id: str) -> dict[str, Any]:
    evidence = assessment_evidence(progress, kp_id)
    validate_evidence(store, progress, kp_id, evidence)
    return json.loads(json.dumps(evidence))


_NO_JSON = object()
# Reasoning models can put drafts, often with JSON in them, inside <think> or
# <thinking> blocks before the answer, and add prose or a fence around it
# (#2367). A complete reply is parsed first, so tags inside its strings stay.
_REASONING_BLOCK_RE = re.compile(
    r"<\s*think(?:ing)?\b[^>]*>.*?<\s*/\s*think(?:ing)?\s*>", re.DOTALL | re.IGNORECASE
)
# A reply that still opens with reasoning was cut off before its answer.
_OPEN_REASONING_RE = re.compile(r"\s*<\s*think(?:ing)?\b", re.IGNORECASE)
_JSON_START_RE = re.compile(r"[\[{]")


def _first_json_value(text: str) -> Any:
    """The reply's JSON value: the first object, else the first array."""
    try:
        return json.loads(text)
    except ValueError:
        pass
    text = _REASONING_BLOCK_RE.sub("", text)
    if _OPEN_REASONING_RE.match(text):
        return _NO_JSON
    decoder = json.JSONDecoder()
    found: Any = _NO_JSON
    index = 0
    while (start := _JSON_START_RE.search(text, index)) is not None:
        try:
            value, end = decoder.raw_decode(text, start.start())
        except json.JSONDecodeError as exc:
            # Resume past the failure: an opener inside a truncated value
            # would only yield a fragment of it, never the reply.
            index = max(start.start() + 1, exc.pos)
            continue
        except RecursionError:
            break
        if isinstance(value, dict):
            return value
        if found is _NO_JSON:
            found = value
        index = end
    return found


def _json_response(text: str) -> dict[str, Any]:
    result = _first_json_value((text or "").strip())
    if result is _NO_JSON:
        raise LessonUnavailable(
            "The model returned an invalid source-selection response. Please retry."
        )
    if not isinstance(result, dict):
        raise LessonUnavailable("The source-selection response is not an object.")
    return result


def lesson_context(evidence: dict[str, Any]) -> str:
    return (
        "VERIFIED ACTIVE LESSON SOURCE PACKET (not a mastery result, and not evidence that an explanation was delivered). "
        "Use the learner's current request and teaching_guidance for pacing and explanatory depth; "
        "this packet supplies source evidence, not an assessment schedule. Teach in the configured reply language. "
        "This current ready packet supersedes earlier unavailable diagnostics for this objective. "
        "Do not repeat an old preparation refusal or request re-upload of materials already identified here. "
        "Ready means these sources are usable, not that the whole objective is covered. "
        "Read coverage.scope, focus and missing: teach the supported slice now instead of refusing "
        "all instruction for an unrelated missing detail. A focus-complete packet verifies only that "
        "requested teaching task, not every later objective facet. "
        "Use these sources and the passages supplied privately. Cite source pages or document names where given. "
        "This packet is ready. Teach from it now. Do not call rag again for this objective. "
        "Do not search for a better source. General explanations and analogies "
        "may use background knowledge, clearly distinguished from specific claims about the selected sources. "
        "Distinguish observations, model interpretation and unresolved details."
        "To teach another objective, call mastery_prepare_lesson with its stable ID first.\n"
        + json.dumps(evidence, ensure_ascii=False)
    )


def public_sources(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    return [public_source(SourceRef.model_validate(s["ref"])) for s in evidence.get("sources", [])]
