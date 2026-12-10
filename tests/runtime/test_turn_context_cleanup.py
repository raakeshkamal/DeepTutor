"""Turn context cleanup: stored summary, compact status, engine teaching record."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from deeptutor.capabilities.mastery import tools as mastery_tools
from deeptutor.capabilities.mastery.pydantic_runtime import tutor


def _context(rows):
    return SimpleNamespace(conversation_history=rows)


def test_summary_comes_from_the_stored_system_row():
    rows = [
        {"role": "system", "content": "Conversation summary:\nOld facts."},
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "answer one"},
        {"role": "user", "content": "second"},
        {"role": "assistant", "content": "answer two"},
        {"role": "user", "content": "third"},
    ]
    assert "Old facts." in tutor._summary(_context(rows))
    history = tutor._history(_context(rows))
    # Append-only (LEAR-114): every exchange converts, in order. The
    # stored summary itself rides the instructions, never the history.
    assert len(history) == 5
    assert not any("Old facts." in str(message) for message in history)
    assert "answer one" in str(history[1])
    assert "third" in str(history[-1])


def test_status_definition_exposes_the_full_map_flag():
    names = {p.name for p in mastery_tools.MasteryStatusTool().get_definition().parameters}
    assert "full_map" in names
    assert any("compact working brief" in p.description for p in
               mastery_tools.MasteryStatusTool().get_definition().parameters
               if p.name == "full_map")


@pytest.mark.asyncio
async def test_engine_records_teaching_without_a_model_round(monkeypatch):
    captured: dict = {}

    async def fake_execute(self, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(success=True, content="")

    monkeypatch.setattr(mastery_tools.MasteryNoteExplainedTool, "execute", fake_execute)

    published = "The five stages are a ladder. " * 4
    stream = SimpleNamespace(public_content_snapshot=lambda **kwargs: [(1, 1.0, published)])
    brief = SimpleNamespace(
        content="[Current-turn snapshot]\nUse this.\n"
        + json.dumps({"next": {"knowledge_point_id": "kp1"}})
    )
    context = SimpleNamespace(
        metadata={"mastery_card_grade": None, "mastery_session_mode": "study"}
    )
    mastery = SimpleNamespace(augment_kwargs=lambda name, kwargs, ctx: dict(kwargs))
    tools = SimpleNamespace(tool_names={"mastery_prepare_lesson"})

    await tutor._record_teaching(context, stream, mastery, tools, brief)
    assert captured["knowledge_point_id"] == "kp1"
    assert captured["explanation_quote"] in published
    assert captured["summary"]


@pytest.mark.asyncio
async def test_engine_skips_teaching_record_without_preparation(monkeypatch):
    captured: dict = {}

    async def fake_execute(self, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(success=True, content="")

    monkeypatch.setattr(mastery_tools.MasteryNoteExplainedTool, "execute", fake_execute)
    stream = SimpleNamespace(public_content_snapshot=lambda **kwargs: [(1, 1.0, "Enough text." * 3)])
    brief = SimpleNamespace(content="{}")
    context = SimpleNamespace(metadata={})
    mastery = SimpleNamespace(augment_kwargs=lambda name, kwargs, ctx: dict(kwargs))

    await tutor._record_teaching(
        context, stream, mastery, SimpleNamespace(tool_names=set()), brief
    )
    assert captured == {}
