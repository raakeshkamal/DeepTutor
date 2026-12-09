"""The assessment-attempt flag rises only after a saved outcome (LEAR-133).

A refusal (wrong mode, unknown objective, scope refusal) asks the model to
retry. Setting the flag before dispatch consumed the turn's only attempt.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.capabilities.mastery.pydantic_runtime import tutor_tools as tutor_tools_module
from deeptutor.capabilities.mastery.pydantic_runtime.tutor_tools import MasteryTools


def _executor():
    executor = MasteryTools.__new__(MasteryTools)
    executor.finished = False
    executor.assessment_attempted = False
    executor.calls = 0
    executor.tool_names = set()
    executor.sources = []
    executor.cancellation_token = None
    executor.registry = object()
    executor.stream = object()
    executor.context = SimpleNamespace(
        metadata={},
        knowledge_bases=[],
        session_id="session-1",
        user_message="hi",
    )
    executor.mastery = SimpleNamespace(
        augment_kwargs=lambda _name, args, _ctx: args,
        final_text_override=lambda _ctx, _text: None,
    )
    return executor


def _ctx():
    return SimpleNamespace(tool_call_id="call-1", usage=None, run_id="run-1")


def _tool():
    return SimpleNamespace(
        tool_def=SimpleNamespace(parameters_json_schema={"type": "object", "properties": {}})
    )


def _outcome(metadata):
    return SimpleNamespace(
        sources=[],
        tool_messages=[{"content": "outcome text"}],
        tool_metadata_by_id=metadata,
        pause=False,
        terminate=False,
    )


@pytest.mark.asyncio
async def test_refusal_leaves_the_attempt_available(monkeypatch):
    executor = _executor()

    async def refuse(**_kwargs):
        return _outcome({})

    monkeypatch.setattr(tutor_tools_module, "dispatch_tool_calls", refuse)

    result = await executor.call_tool("mastery_grade", {}, _ctx(), _tool())

    assert result == "outcome text"
    assert executor.assessment_attempted is False


@pytest.mark.asyncio
async def test_saved_outcome_consumes_the_attempt(monkeypatch):
    executor = _executor()

    async def save(**_kwargs):
        return _outcome({"call-1": {"mastery_grade": {"result": "correct"}}})

    monkeypatch.setattr(tutor_tools_module, "dispatch_tool_calls", save)

    await executor.call_tool("mastery_grade", {}, _ctx(), _tool())
    assert executor.assessment_attempted is True

    blocked = await executor.call_tool("mastery_grade", {}, _ctx(), _tool())
    assert blocked == (
        "No new grade was saved. This turn already has an assessment outcome."
    )
