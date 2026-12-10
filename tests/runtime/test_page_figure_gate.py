"""Page images send only for pages with retained figure records (LEAR-115)."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from deeptutor.services.rag import source_visuals


def _pdf(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    path = raw / "doc.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Hello page one")
    document.save(path)
    document.close()
    return tmp_path


class _FakeStore:
    manifest: dict = {}

    def __init__(self, _kb_dir):
        pass

    def _read_manifest(self):
        return dict(self.manifest)


def _install(monkeypatch, tmp_path, manifest):
    _FakeStore.manifest = manifest
    monkeypatch.setattr(source_visuals, "VisualAssetStore", _FakeStore)
    return tmp_path


def test_text_only_page_returns_text_without_image(tmp_path, monkeypatch):
    kb_dir = _install(monkeypatch, _pdf(tmp_path), {})

    def boom(*_args, **_kwargs):
        raise AssertionError("page_image must not render for a text-only page")

    monkeypatch.setattr(source_visuals, "page_image", boom)

    evidence = source_visuals.retrieve_visual(
        kb_dir, "kb", source_path="doc.pdf", page=1
    )

    assert evidence.images == []
    assert evidence.error == ""
    assert "Hello page one" in evidence.content
    assert "No retained figure records" in evidence.content


def test_figure_page_still_renders_its_image(tmp_path, monkeypatch):
    manifest = {
        "asset-1": {
            "source_path": "doc.pdf",
            "page_number": 1,
            "figure_labels": ["Figure 1"],
            "kind": "figure",
            "source_locator": "blocks.json#/1",
            "caption": "Figure 1: diagram",
        }
    }
    kb_dir = _install(monkeypatch, _pdf(tmp_path), manifest)
    record = {
        "source_path": "doc.pdf",
        "source_document_id": "d" * 64,
        "page_number": 1,
        "mime_type": "image/png",
        "source_locator": "page:1",
    }
    monkeypatch.setattr(
        source_visuals, "page_image", lambda *_a, **_k: (record, b"png-bytes")
    )

    evidence = source_visuals.retrieve_visual(
        kb_dir, "kb", source_path="doc.pdf", page=1
    )

    assert len(evidence.images) == 1
    assert evidence.images[0][1] == b"png-bytes"
    message = evidence.model_message()
    assert message is not None
    assert any(
        part.get("type") == "image_url" for part in message["content"]
    )
