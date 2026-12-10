"""Duplicate tutor rounds are cut at the toolset surface (LEAR-116)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.capabilities.mastery.pydantic_runtime.tutor_tools import MasteryTools


def _definition(name: str):
    return SimpleNamespace(
        name=name,
        description=f"{name} description",
        to_openai_schema=lambda: {
            "function": {"parameters": {"type": "object", "properties": {}}}
        },
    )


def _tools(metadata=None, snapshot="SNAPSHOT"):
    executor = MasteryTools.__new__(MasteryTools)
    extension = {"status_snapshot": snapshot} if snapshot else {}
    executor.context = SimpleNamespace(
        metadata=metadata or {},
        extension=lambda _name: extension,
    )
    executor.registry = SimpleNamespace(
        get_definitions=lambda _names: [_definition("mastery_status"), _definition("rag")]
    )
    return executor


@pytest.mark.asyncio
async def test_status_tool_hidden_when_snapshot_seeded():
    tools = await _tools().get_tools(None)
    assert "mastery_status" not in tools
    assert "rag" in tools


@pytest.mark.asyncio
async def test_status_tool_stays_in_outline_mode():
    tools = await _tools(metadata={"mastery_session_mode": "outline"}).get_tools(None)
    assert "mastery_status" in tools


@pytest.mark.asyncio
async def test_status_tool_stays_without_snapshot():
    tools = await _tools(snapshot=None).get_tools(None)
    assert "mastery_status" in tools
