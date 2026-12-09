"""The rag tool is a boundary: bad input becomes a result, never an exception.

A model that names a knowledge base it cannot read used to raise out of the
tool, which PydanticAI turned into a retry, which `retries=0` turned into a
dead turn. These tests pin the boundary shut.
"""

from __future__ import annotations

import pytest

from deeptutor.core.errors import AccessError
from deeptutor.core.tool_protocol import ToolResult
from deeptutor.tools.builtin import RAGTool


@pytest.mark.asyncio
async def test_unknown_knowledge_base_returns_a_failed_result(monkeypatch) -> None:
    tool = RAGTool()

    async def missing(**_kwargs):
        raise AccessError(status_code=404, detail="Knowledge base 'ghost' not found")

    monkeypatch.setattr(tool, "_retrieve", missing)
    result = await tool.execute(kb_name="ghost", query="anything")

    assert isinstance(result, ToolResult)
    assert result.success is False
    assert "Knowledge base 'ghost' not found" in result.content


@pytest.mark.asyncio
async def test_empty_query_returns_a_failed_result(monkeypatch) -> None:
    tool = RAGTool()

    async def empty(**_kwargs):
        raise ValueError("RAG query must be a non-empty string.")

    monkeypatch.setattr(tool, "_retrieve", empty)
    result = await tool.execute(kb_name="zephyr", query="")

    assert result.success is False
    assert "non-empty string" in result.content


@pytest.mark.asyncio
async def test_an_unexpected_retrieval_error_returns_a_failed_result(
    monkeypatch, caplog
) -> None:
    tool = RAGTool()

    async def broken(**_kwargs):
        raise RuntimeError("embedding endpoint returned 502")

    monkeypatch.setattr(tool, "_retrieve", broken)
    with caplog.at_level("ERROR"):
        result = await tool.execute(kb_name="zephyr", query="dtc")

    assert isinstance(result, ToolResult)
    assert result.success is False
    assert "RAG failed: RuntimeError" in result.content
    assert "embedding endpoint returned 502" in result.content
    assert "RAG tool failed" in caplog.text


@pytest.mark.asyncio
async def test_a_successful_retrieval_is_passed_through(monkeypatch) -> None:
    tool = RAGTool()

    async def found(**_kwargs):
        return ToolResult(content="passage text", success=True)

    monkeypatch.setattr(tool, "_retrieve", found)
    result = await tool.execute(kb_name="zephyr", query="scheduling")

    assert result.success is True
    assert result.content == "passage text"


async def _capture_retrieval(monkeypatch) -> dict:
    captured: dict = {}

    async def fake_search(**kwargs):
        captured.update(kwargs)
        return {"answer": "ok", "content": "ok", "sources": []}

    monkeypatch.setattr("deeptutor.tools.rag_tool.rag_search", fake_search)
    return captured


@pytest.mark.asyncio
async def test_extra_arguments_never_reach_retrieval(monkeypatch) -> None:
    # LEAR-127: kb_base_dir, provider, and unknown keys drop at the tool
    # boundary; only the capped top_k rides along.
    captured = await _capture_retrieval(monkeypatch)
    tool = RAGTool()

    result = await tool._retrieve(
        query="scheduling",
        kb_name="zephyr",
        kb_base_dir="/etc/evil",
        provider="evil",
        top_k=500,
        nonsense=1,
    )

    assert result.success is True
    assert set(captured) == {"query", "kb_name", "event_sink", "top_k"}
    assert captured["top_k"] == 20


@pytest.mark.asyncio
async def test_top_k_under_the_cap_passes_through(monkeypatch) -> None:
    captured = await _capture_retrieval(monkeypatch)
    tool = RAGTool()

    await tool._retrieve(query="scheduling", kb_name="zephyr", top_k=3)

    assert captured["top_k"] == 3


@pytest.mark.asyncio
async def test_invalid_top_k_is_dropped(monkeypatch) -> None:
    captured = await _capture_retrieval(monkeypatch)
    tool = RAGTool()

    await tool._retrieve(query="scheduling", kb_name="zephyr", top_k="many")

    assert "top_k" not in captured
