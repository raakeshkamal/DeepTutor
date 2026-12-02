"""Offline gates for the PydanticAI tutor foundation."""

from __future__ import annotations

import asyncio

import pydantic_ai.models
import pytest
from pydantic_ai import Agent, CancellationToken, PartDeltaEvent
from pydantic_ai.messages import TextPartDelta, ThinkingPartDelta
from pydantic_ai.models.function import DeltaThinkingPart, DeltaToolCall, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai_harness import DetectLoops

from deeptutor.capabilities.mastery.pydantic_runtime import (
    AgentFactory,
    resolved_session_header,
    stream_agent_run,
)
from deeptutor.capabilities.mastery.pydantic_runtime.streaming import PydanticStreamAdapter
from deeptutor.core.stream import StreamEventType
from deeptutor.runtime.stream_bus import StreamBus


@pytest.fixture(autouse=True)
def forbid_real_model_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pydantic_ai.models, "ALLOW_MODEL_REQUESTS", False)


async def _history(bus: StreamBus):
    await bus.close()
    return [event async for event in bus.subscribe()]


def test_session_header_is_resolved_and_scoped() -> None:
    first = resolved_session_header("session-one", owner_id="owner", workspace_id="workspace")
    second = resolved_session_header("session-two", owner_id="owner", workspace_id="workspace")
    assert first.startswith("dt_")
    assert first != second
    assert len(first) == 67
    with pytest.raises(ValueError):
        resolved_session_header("__deeptutor_conversation__")


def test_factory_uses_test_models_and_fixed_budgets() -> None:
    factory = AgentFactory()
    tutor = factory.build("tutor", session_id="test", instructions="Teach.", model=TestModel())
    assessor = factory.build(
        "assessor", session_id="test", instructions="Grade.", model=TestModel()
    )
    writer = factory.build(
        "card_writer", session_id="worker", instructions="Write cards.", model=TestModel()
    )
    assert tutor.name == "mastery_tutor"
    assert assessor.name == "mastery_assessor"
    assert writer.name == "mastery_card_writer"
    assert factory.budget("tutor").usage_limits is None
    assert factory.budget("assessor").usage_limits is None
    assert factory.budget("tutor").timeout == 300.0
    assert factory.budget("assessor").timeout == 180.0
    assert factory.budget("card_writer").timeout == 180.0


@pytest.mark.asyncio
async def test_function_model_events_map_to_the_existing_stream() -> None:
    calls = 0

    async def model_stream(messages, info):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {0: DeltaThinkingPart(content="think once")}
            yield {1: DeltaToolCall("lookup", '{"query":"rust"}', tool_call_id="call-1")}
        else:
            yield "finished answer"

    agent = AgentFactory().build(
        "tutor",
        session_id="test",
        instructions="Teach.",
        model=FunctionModel(stream_function=model_stream),
    )

    @agent.tool_plain
    def lookup(query: str) -> str:
        return f"result:{query}"

    bus = StreamBus()
    outcome = await stream_agent_run(agent, "Teach Rust.", bus)
    events = await _history(bus)

    assert outcome.status == "completed"
    assert outcome.output == "finished answer"
    kinds = [event.type for event in events]
    assert kinds == [
        StreamEventType.THINKING,
        StreamEventType.TOOL_CALL,
        StreamEventType.TOOL_RESULT,
        StreamEventType.CONTENT,
    ]
    assert StreamEventType.DONE not in kinds
    assert StreamEventType.PROGRESS not in kinds
    assert events[0].content == "think once"
    assert events[1].metadata["args"] == {"query": "rust"}
    assert events[1].metadata["tool_call_id"] == "call-1"
    assert events[2].metadata["tool_call_id"] == "call-1"
    assert events[2].content == "result:rust"
    assert events[3].content == "finished answer"


@pytest.mark.asyncio
async def test_text_and_thinking_deltas_stay_separate() -> None:
    bus = StreamBus()
    adapter = PydanticStreamAdapter(bus, source="mastery_path", stage="responding")
    await adapter.handle_event(PartDeltaEvent(index=0, delta=ThinkingPartDelta(content_delta="why")))
    await adapter.handle_event(PartDeltaEvent(index=1, delta=TextPartDelta(content_delta="answer")))
    events = await _history(bus)
    assert [(event.type, event.content) for event in events] == [
        (StreamEventType.THINKING, "why"),
        (StreamEventType.CONTENT, "answer"),
    ]


@pytest.mark.asyncio
async def test_timeout_ends_the_run_without_a_retry_instruction() -> None:
    async def stalled_stream(messages, info):
        await asyncio.sleep(60)
        yield "never"

    agent = Agent(FunctionModel(stream_function=stalled_stream))
    bus = StreamBus()
    outcome = await stream_agent_run(agent, "Wait.", bus, timeout=0.01)
    events = await _history(bus)

    assert outcome.status == "timed_out"
    assert events[-1].type == StreamEventType.ERROR
    assert events[-1].metadata["retryable"] is False
    assert "retry" not in events[-1].content.lower()
    assert not any(event.type == StreamEventType.DONE for event in events)


@pytest.mark.asyncio
async def test_cancellation_token_stops_the_run() -> None:
    agent = Agent(TestModel())
    token = CancellationToken()
    token.cancel()
    bus = StreamBus()
    outcome = await stream_agent_run(agent, "Stop.", bus, cancellation_token=token)
    events = await _history(bus)

    assert outcome.status == "cancelled"
    assert events[-1].type == StreamEventType.ERROR
    assert "retry" not in events[-1].content.lower()


@pytest.mark.asyncio
async def test_detect_loops_ends_a_repeated_tool_call() -> None:
    async def repeated_stream(messages, info):
        yield {0: DeltaToolCall("lookup", "{}", tool_call_id="same-call")}

    agent = Agent(
        FunctionModel(stream_function=repeated_stream),
        capabilities=[
            DetectLoops(
                action="error",
                repeated_call_threshold=2,
                repeated_result_threshold=2,
            )
        ],
    )

    @agent.tool_plain
    def lookup() -> str:
        return "same result"

    bus = StreamBus()
    outcome = await stream_agent_run(agent, "Repeat.", bus)
    events = await _history(bus)

    assert outcome.status == "loop_detected"
    assert events[-1].type == StreamEventType.ERROR
    assert "retry" not in events[-1].content.lower()
