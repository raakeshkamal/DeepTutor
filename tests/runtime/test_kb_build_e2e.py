"""End-to-end knowledge-base build: parse, embed, index, retrieve (LEAR-99).

The keep path (text_only parsing, embedding, index build) had no test
coverage, so a broken build path could delete-proof nothing. Embeddings
run through a deterministic local fake so the test needs no network and
no provider key, while every other step is the real build path.
"""

from __future__ import annotations

import hashlib
import math
import re
from types import SimpleNamespace

import pytest

from deeptutor.knowledge.initializer import initialize_knowledge_base
from deeptutor.services.embedding import EmbeddingConfig
from deeptutor.services.rag import service as rag_service_module


def _vector(text: str) -> list[float]:
    dims = [0.0] * 64
    for token in re.findall(r"[a-z0-9]+", text.lower()):
        dims[int(hashlib.md5(token.encode()).hexdigest(), 16) % 64] += 1.0
    norm = math.sqrt(sum(value * value for value in dims)) or 1.0
    return [value / norm for value in dims]


class _FakeEmbeddingClient:
    config = SimpleNamespace(binding="fake", model="fake-embed", batch_size=4)

    async def embed(self, texts, input_type=None, **_kwargs):
        return [_vector(text) for text in texts]


@pytest.mark.asyncio
async def test_build_small_kb_from_fixture_document_and_search_it(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_ROUTER_PRIMARY_KEY", "test-key")
    fake_client = _FakeEmbeddingClient()
    fake_config = EmbeddingConfig(
        model="fake-embed", api_key="test", binding="openai", dim=64, batch_size=4
    )
    monkeypatch.setattr(
        "deeptutor.services.rag.pipelines.llamaindex.embedding_adapter.get_embedding_client",
        lambda _config=None: fake_client,
    )
    monkeypatch.setattr(
        "deeptutor.services.rag.pipelines.llamaindex.embedding_adapter.get_embedding_config",
        lambda: fake_config,
    )
    monkeypatch.setattr(
        "deeptutor.services.rag.pipelines.llamaindex.pipeline.get_embedding_config",
        lambda: fake_config,
    )

    fixture = tmp_path / "photosynthesis.txt"
    fixture.write_text(
        "Photosynthesis converts light energy into chemical energy in chloroplasts.\n\n"
        "The light-dependent reactions split water and release oxygen into the air.\n\n"
        "The Calvin cycle then fixes carbon dioxide into sugars the plant can store.\n",
        encoding="utf-8",
    )
    base_dir = tmp_path / "knowledge_bases"

    ok = await initialize_knowledge_base(
        kb_name="e2e-fixture",
        source_files=[str(fixture)],
        base_dir=str(base_dir),
    )

    assert ok is True
    kb_dir = base_dir / "e2e-fixture"
    storage = kb_dir / "version-1"
    assert storage.is_dir()
    assert (storage / "docstore.json").stat().st_size > 0
    assert (storage / "default__vector_store.json").stat().st_size > 0
    assert (kb_dir / "raw" / "photosynthesis.txt").is_file()

    service = rag_service_module.RAGService(kb_base_dir=str(base_dir))
    result = await service.search(
        query="what does photosynthesis do with light energy",
        kb_name="e2e-fixture",
    )

    body = str(result.get("answer") or "") + str(result.get("content") or "")
    assert "Photosynthesis converts light energy" in body
