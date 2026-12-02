"""The study assessor is independent, server-fed, and called at most once."""

from __future__ import annotations

import pydantic_ai.models
import pytest
from pydantic_ai import PartDeltaEvent
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from deeptutor.capabilities.mastery.pydantic_runtime import (
    AgentFactory,
    ForceFirstToolCall,
    StudyAssessment,
    attach_study_assessor,
    stream_agent_run,
)
from deeptutor.capabilities.mastery.pydantic_runtime.delegation import (
    ASSESSMENT_TOOL_NAME,
    NOT_GRADED,
)
from deeptutor.learning.semantic_assessment import Verdict


@pytest.fixture(autouse=True)
def forbid_real_model_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pydantic_ai.models, "ALLOW_MODEL_REQUESTS", False)


class FakeStore:
    def __init__(self) -> None:
        self.committed: list[Verdict] = []

    async def load_answer(self, turn_id: str) -> str:
        return "The saved Zephyr layer answer."

    async def load_objective(self, objective_id: str) -> str:
        return "Explain the Zephyr kernel layering in your own words."

    async def load_question_contract(self, objective_id: str) -> dict:
        return {"question": "Name the layers", "expected": "kernel and services"}

    async def load_equivalent_terms(self, objective_id: str) -> list[str]:
        return ["OS services", "kernel services"]

    async def commit_grade(self, turn_id: str, verdict: Verdict) -> str:
        self.committed.append(verdict)
        return "Grade committed by the engine."


def _verdict() -> Verdict:
    return Verdict(
        result="correct",
        confidence=0.95,
        feedback="The layer map is accurate.",
        reference_answer="Kernel and kernel services.",
    )


def _assessor(captured: list, verdict: Verdict | None = None) -> FunctionModel:
    def model(messages, info):
        captured.extend(messages)
        result = verdict or _verdict()
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, result.model_dump())]
        )

    return FunctionModel(model)


def _message_text(messages) -> str:
    return " ".join(
        str(getattr(part, "content", ""))
        for message in messages
        for part in getattr(message, "parts", ())
    )


def _tool_returns(messages) -> int:
    return sum(
        isinstance(part, ToolReturnPart) and part.tool_name == ASSESSMENT_TOOL_NAME
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
    )


@pytest.mark.asyncio
async def test_forced_delegate_is_independent_and_engine_commits() -> None:
    factory = AgentFactory()
    assessor_messages: list = []
    assessor = factory.build(
        "assessor",
        session_id="test",
        instructions="Grade.",
        model=_assessor(assessor_messages),
    )
    tutor = factory.build(
        "tutor",
        session_id="test",
        instructions="Teach.",
        model=FunctionModel(stream_function=_tutor_stream),
        extra_capabilities=[ForceFirstToolCall(ASSESSMENT_TOOL_NAME)],
    )
    store = FakeStore()
    attach_study_assessor(
        tutor,
        assessor,
        StudyAssessment(
            store=store,
            turn_id="turn-1",
            objective_id="objective-1",
            knowledge_bases=("rust-month-of-lunches",),
        ),
        factory.budget("assessor"),
    )

    outcome = await stream_agent_run(tutor, "TUTOR PRIVATE LESSON", stream_bus := _bus())

    assert outcome.status == "completed"
    assert outcome.output == "Feedback for the learner."
    assert len(store.committed) == 1
    assert store.committed[0].receipt()["final"] is True
    prompt = _message_text(assessor_messages)
    assert "The saved Zephyr layer answer." in prompt
    assert "OS services" in prompt
    assert "rust-month-of-lunches" in prompt
    assert "TUTOR PRIVATE LESSON" not in prompt


async def _tutor_stream(messages, info):
    if _tool_returns(messages) == 0:
        assert info.model_settings.get("tool_choice") == [ASSESSMENT_TOOL_NAME]
        yield {0: DeltaToolCall(ASSESSMENT_TOOL_NAME, "{}", tool_call_id="grade-1")}
    else:
        assert info.model_settings.get("tool_choice") is None
        yield "Feedback for the learner."


def _bus():
    from deeptutor.runtime.stream_bus import StreamBus

    return StreamBus()


@pytest.mark.asyncio
async def test_failed_assessment_is_final_and_never_says_retry() -> None:
    factory = AgentFactory()
    assessor_calls = 0

    def failing_assessor(messages, info):
        nonlocal assessor_calls
        assessor_calls += 1
        raise RuntimeError("upstream failed")

    assessor = factory.build(
        "assessor",
        session_id="test",
        instructions="Grade.",
        model=FunctionModel(failing_assessor),
    )

    async def repeat_grade(messages, info):
        returns = _tool_returns(messages)
        if returns < 2:
            yield {0: DeltaToolCall(ASSESSMENT_TOOL_NAME, "{}", tool_call_id=f"grade-{returns}")}
        else:
            yield "Not graded is final."

    tutor = factory.build(
        "tutor",
        session_id="test",
        instructions="Teach.",
        model=FunctionModel(stream_function=repeat_grade),
    )
    store = FakeStore()
    attach_study_assessor(
        tutor,
        assessor,
        StudyAssessment(store=store, turn_id="turn-2", objective_id="objective-2"),
        factory.budget("assessor"),
    )
    bus = _bus()
    outcome = await stream_agent_run(tutor, "Answer.", bus)
    await bus.close()
    events = [event async for event in bus.subscribe()]

    assert outcome.status == "completed"
    assert assessor_calls == 1
    assert store.committed == []
    results = [event.content for event in events if event.type.value == "tool_result"]
    assert results[0] == NOT_GRADED
    assert "already had one assessment attempt" in results[1]
    assert all("retry" not in result.lower() for result in results)
