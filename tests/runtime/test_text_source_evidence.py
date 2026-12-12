"""Non-PDF sources supply the same objective-bound lesson evidence as PDFs."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.capabilities.mastery.pydantic_runtime.lesson_agent import _candidate_sources
from deeptutor.learning.lesson_evidence import (
    SCHEMA,
    LessonUnavailable,
    objective_fingerprint,
    scope_snapshot,
    selected_scope,
    validate_evidence,
)
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    TopicSource,
    TopicSourceKind,
)
from deeptutor.services.rag.source_pages import (
    SourceRef,
    public_source,
    resolve_source,
    source_digest,
)


def _progress_and_topic(source: TopicSource) -> tuple[LearningProgress, SimpleNamespace]:
    progress = LearningProgress(book_id="path-text", name="Source formats")
    progress.modules = [
        LearningModule(
            id="m0",
            name="Markdown",
            order=0,
            objective="Explain the notes",
            knowledge_points=[
                KnowledgePoint(
                    id="path-text_m0_kp0",
                    name="Explain the notes",
                    type=KnowledgeType.CONCEPT,
                    module_id="m0",
                    topic_source_ids=[source.id],
                )
            ],
        )
    ]
    return progress, SimpleNamespace(sources=[source])


@pytest.fixture
def text_kb(tmp_path, monkeypatch):
    base = tmp_path / "knowledge_bases"
    kb = base / "notes"
    raw = kb / "raw"
    storage = kb / "version-1"
    raw.mkdir(parents=True)
    storage.mkdir(parents=True)
    note = raw / "intro.md"
    note.write_text("# State estimation\n\n" + "A" * 80, encoding="utf-8")

    from deeptutor.multi_user import knowledge_access
    from deeptutor.services.rag import embedding_signature, index_versioning

    resource = SimpleNamespace(base_dir=base, name="notes")
    monkeypatch.setattr(knowledge_access, "resolve_for_rag", lambda _ref: resource)
    monkeypatch.setattr(
        embedding_signature, "signature_from_embedding_config", lambda: None
    )
    monkeypatch.setattr(
        index_versioning, "resolve_storage_dir_for_read", lambda _directory, _sig: storage
    )

    def resolve_document(kb_ref: str, rel_path: str):
        if kb_ref != "notes":
            return None
        candidate = (raw / rel_path).resolve()
        if not candidate.is_relative_to(raw.resolve()) or not candidate.is_file():
            return None
        return candidate

    monkeypatch.setattr(knowledge_access, "resolve_kb_document_path", resolve_document)
    return {"base": base, "kb": kb, "raw": raw, "storage": storage, "note": note}


def test_selected_scope_keeps_a_markdown_only_knowledge_base(text_kb) -> None:
    source = TopicSource(
        id="src-kb",
        kind=TopicSourceKind.KNOWLEDGE_BASE,
        source_id="notes",
        label="Notes",
    )
    progress, topic = _progress_and_topic(source)
    assert selected_scope(topic, progress, "path-text_m0_kp0") == {"notes": None}


def test_selected_scope_keeps_a_markdown_file_source(text_kb) -> None:
    source = TopicSource(
        id="src-file",
        kind=TopicSourceKind.FILE,
        source_id="intro.md",
        label="Intro",
        metadata={"kb_name": "notes", "path": "intro.md"},
    )
    progress, topic = _progress_and_topic(source)
    assert selected_scope(topic, progress, "path-text_m0_kp0") == {
        "notes": ["intro.md"]
    }


def test_text_kb_snapshot_validates_without_page_catalog(text_kb) -> None:
    source = TopicSource(
        id="src-kb",
        kind=TopicSourceKind.KNOWLEDGE_BASE,
        source_id="notes",
        label="Notes",
    )
    progress, topic = _progress_and_topic(source)
    kp_id = "path-text_m0_kp0"
    scope_key, indices = scope_snapshot(topic, progress, kp_id)
    snapshot = indices["notes"]
    assert snapshot["pages"] == []
    assert snapshot["keys"] == ["intro.md"]
    assert snapshot["documents"] == [
        {
            "document_key": "intro.md",
            "source_digest": source_digest(text_kb["note"]),
        }
    ]

    ref = SourceRef(
        kb_ref="notes",
        document_key="intro.md",
        source_digest=source_digest(text_kb["note"]),
        page_index=None,
        node_id="chunk-1",
    )
    evidence = {
        "status": "ready",
        "schema_version": SCHEMA,
        "objective_fingerprint": objective_fingerprint(progress, kp_id),
        "scope_fingerprint": scope_key,
        "sources": [{"ref": ref.model_dump(), "text": "A short excerpt"}],
        "coverage": {"complete": True, "scope": "objective"},
    }
    store = SimpleNamespace(get_topic=lambda *_args, **_kwargs: topic)
    validate_evidence(store, progress, kp_id, evidence)

    # A later unrelated file changes the scope, but the cited document keeps
    # its own identity for an already-issued question.
    (text_kb["raw"] / "later.md").write_text("# Later\n\nMore notes.\n", encoding="utf-8")
    with pytest.raises(LessonUnavailable):
        validate_evidence(store, progress, kp_id, evidence)
    validate_evidence(store, progress, kp_id, evidence, pinned_pages=True)


def test_resolve_and_public_source_support_non_pdf(text_kb) -> None:
    path = text_kb["note"]
    ref = SourceRef(
        kb_ref="notes",
        document_key="intro.md",
        source_digest=source_digest(path),
        page_index=None,
        node_id="chunk-1",
    )
    assert resolve_source(ref) == path.resolve()
    row = public_source(ref)
    assert row["title"] == "intro.md · source text"
    assert row["preview_url"].endswith("/api/knowledge-bases/notes/files/intro.md")
    assert "page" not in row


def test_rag_result_and_candidate_keep_non_pdf_locators(text_kb) -> None:
    from deeptutor.services.rag.pipelines.llamaindex.pipeline import LlamaIndexPipeline

    pipeline = object.__new__(LlamaIndexPipeline)
    node = SimpleNamespace(
        node=SimpleNamespace(
            text="A state estimate tracks belief and its uncertainty. " * 10,
            node_id="chunk-1",
            metadata={"file_name": "intro.md", "file_path": str(text_kb["note"])},
        ),
        score=0.8,
    )
    result = pipeline._nodes_to_result("state estimate", [node], raw_root=text_kb["raw"])
    source = result["sources"][0]
    assert source["document_key"] == "intro.md"
    assert source["source_schema_version"] == 1
    assert source["page_index"] is None
    assert source["source_digest"] == source_digest(text_kb["note"])

    candidates = _candidate_sources(SimpleNamespace(metadata=result), "notes")
    assert len(candidates) == 1
    ref = SourceRef.model_validate(candidates[0]["ref"])
    assert ref.page_index is None
    assert ref.node_id == "chunk-1"
    assert ref.document_key == "intro.md"
