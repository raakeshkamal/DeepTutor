"""The lesson agent searches and reads sources with tools, under one budget."""
from __future__ import annotations

import pydantic_ai.models
import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from deeptutor.capabilities.mastery.pydantic_runtime import lesson_agent
from deeptutor.capabilities.mastery.pydantic_runtime.factory import AgentFactory
from deeptutor.capabilities.mastery.tools import MasteryPrepareLessonTool
from deeptutor.services.rag.source_pages import SourceRef


@pytest.fixture(autouse=True)
def forbid_real_model_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pydantic_ai.models, "ALLOW_MODEL_REQUESTS", False)


class _Result:
    def __init__(self, content: str, metadata: dict | None = None) -> None:
        self.content = content
        self.success = True
        self.metadata = metadata or {}


class _Registry:
    def __init__(self, *, short: bool = False) -> None:
        self.calls: list[str] = []
        self.short = short

    async def execute(self, name: str, **kwargs: object) -> _Result:
        self.calls.append(name)
        if name == "rag":
            return _Result(
                "Short." if self.short else "A Zephyr passage about the five reading stages. " * 20,
                metadata={
                    "sources": [
                        {
                            "source_schema_version": 1,
                            "document_key": "zephyr.md",
                            "source_digest": "a" * 64,
                            "page_index": 0,
                            "evidence_text": "Scheduling evidence.",
                            "title": "Zephyr scheduling",
                        }
                    ]
                },
            )
        return _Result("Short." if self.short else "Attached topic material. " * 20)


def test_lesson_role_has_a_wall_clock_only_budget() -> None:
    budget = AgentFactory.budget("lesson")
    assert budget.usage_limits is None
    assert budget.timeout == 180.0


def test_lesson_role_thinks_like_the_tutor() -> None:
    """Source selection needs reasoning; only the memory compactor skips it."""
    from pydantic_ai.models.test import TestModel

    factory = AgentFactory()
    # Group 1 runs high on dt-main; group 2 runs max on dt-fast; group 3 is off.
    expected = {
        "tutor": "high",
        "lesson": "high",
        "assessor": "max",
        "card_writer": "max",
    }
    for role, effort in expected.items():
        agent = factory.build(role, session_id="test", instructions="x", model=TestModel())
        # PydanticAI resolves the Thinking capability into model settings.
        assert agent._cap_model_settings["thinking"] == effort, role
    compactor = factory.build(
        "context_compactor", session_id="test", instructions="x", model=TestModel()
    )
    assert compactor._cap_model_settings["thinking"] is False


@pytest.mark.asyncio
async def test_lesson_agent_uses_rag_and_read_source(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = _Registry()
    monkeypatch.setattr(lesson_agent, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(lesson_agent, "_topic_source_index", lambda _path: {"at-1": "material"})
    step = 0

    def model(messages: object, info: object) -> ModelResponse:
        nonlocal step
        step += 1
        if step == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "rag", {"kb_name": "zephyr", "query": "rtos"}, tool_call_id="c1"
                    )
                ]
            )
        if step == 2:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "read_source", {"source_id": "at-1"}, tool_call_id="c2"
                    )
                ]
            )
        answer = lesson_agent.LessonAnswer(
            coverage=lesson_agent.LessonCoverage(complete=True),
            observations=["The passage covers scheduling."],
            selected=[0],
        )
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, answer.model_dump())]
        )

    answer, candidates, passages = await lesson_agent.run_lesson_agent(
        path_id="topic_test",
        kp_id="topic_test_m0_kp0",
        learning_context={"objective": "Explain scheduling", "focus": ""},
        knowledge_bases=("zephyr",),
        session_id="topic_test",
        model=FunctionModel(model),
    )

    assert "rag" in registry.calls
    assert "read_source" in registry.calls
    assert answer.coverage.complete is True
    assert len(candidates) == 1
    assert SourceRef.model_validate(candidates[0]["ref"]).kb_ref == "zephyr"
    assert len(passages) == 2
    assert "five reading stages" in candidates[0]["text"]


@pytest.mark.asyncio
async def test_prepare_lesson_tool_delegates_to_the_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from deeptutor.capabilities.mastery import tools
    from deeptutor.runtime import stream_bus
    from deeptutor.services.llm import config as llm_config

    seen: dict[str, object] = {}

    async def fake_prepare_lesson(store, path_id, kp_id, config, stream=None, **kwargs):
        seen.update(path_id=path_id, kp_id=kp_id, stream=stream)
        return {"status": "ready", "coverage": {"complete": True}, "sources": []}

    monkeypatch.setattr(lesson_agent, "prepare_lesson", fake_prepare_lesson)
    # The tool reads the path before it calls the agent, so the stub store
    # answers a load. The objective guard returns early here, so an empty
    # progress object is enough.
    stub_store = SimpleNamespace(load=lambda _path_id: SimpleNamespace())
    monkeypatch.setattr(tools, "_new_service", lambda: SimpleNamespace(store=stub_store))
    monkeypatch.setattr(stream_bus, "get_bus", lambda _turn_id: None)
    monkeypatch.setattr(llm_config, "get_llm_config", lambda: object())

    result = await MasteryPrepareLessonTool().execute(
        _mastery_path_id="topic_test",
        knowledge_point_id="topic_test_m0_kp0",
        _turn_id="turn-1",
    )
    assert seen["path_id"] == "topic_test"
    assert seen["kp_id"] == "topic_test_m0_kp0"
    assert "VERIFIED ACTIVE LESSON SOURCE PACKET" in str(result.content)


@pytest.mark.asyncio
async def test_prepare_lesson_tool_refuses_while_a_question_is_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from deeptutor.capabilities.mastery import tools

    called = False

    async def fake_prepare_lesson(*args, **kwargs):
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr(lesson_agent, "prepare_lesson", fake_prepare_lesson)
    stub_store = SimpleNamespace(
        load=lambda _path_id: SimpleNamespace(pending_question=object())
    )
    monkeypatch.setattr(tools, "_new_service", lambda: SimpleNamespace(store=stub_store))

    result = await MasteryPrepareLessonTool().execute(
        _mastery_path_id="topic_test",
        knowledge_point_id="topic_test_m0_kp0",
        _turn_id="turn-1",
    )
    assert result.success is False
    assert "mastery_grade" in result.content
    assert called is False


@pytest.mark.asyncio
async def test_lesson_agent_failure_is_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.learning.lesson_evidence import LessonUnavailable

    monkeypatch.setattr(lesson_agent, "_topic_source_index", lambda _path: {})

    def failing(messages: object, info: object) -> ModelResponse:
        raise RuntimeError("upstream failed")

    with pytest.raises(LessonUnavailable, match="could not complete source preparation"):
        await lesson_agent.run_lesson_agent(
            path_id="topic_test",
            kp_id="topic_test_m0_kp0",
            learning_context={"objective": "Explain scheduling", "focus": ""},
            knowledge_bases=("zephyr",),
            session_id="topic_test",
            model=FunctionModel(failing),
        )


@pytest.mark.asyncio
async def test_lesson_agent_tool_retry_exhaustion_names_the_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic_ai.exceptions import UnexpectedModelBehavior

    from deeptutor.learning.lesson_evidence import LessonUnavailable

    monkeypatch.setattr(lesson_agent, "_topic_source_index", lambda _path: {})

    def failing(messages: object, info: object) -> ModelResponse:
        raise UnexpectedModelBehavior("Tool 'rag' exceeded max retries count of 1")

    with pytest.raises(LessonUnavailable, match="invalid tool call"):
        await lesson_agent.run_lesson_agent(
            path_id="topic_test",
            kp_id="topic_test_m0_kp0",
            learning_context={"objective": "Explain scheduling", "focus": ""},
            knowledge_bases=("zephyr",),
            session_id="topic_test",
            model=FunctionModel(failing),
        )


@pytest.mark.asyncio
async def test_no_real_passage_downgrades_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = _Registry(short=True)
    monkeypatch.setattr(lesson_agent, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(lesson_agent, "_topic_source_index", lambda _path: {"at-1": "m"})
    step = 0

    def model(messages: object, info: object) -> ModelResponse:
        nonlocal step
        step += 1
        if step == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "rag", {"kb_name": "zephyr", "query": "stages"}, tool_call_id="c1"
                    )
                ]
            )
        answer = lesson_agent.LessonAnswer(
            coverage=lesson_agent.LessonCoverage(complete=True),
            observations=["claimed complete"],
            selected=[0],
        )
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, answer.model_dump())]
        )

    answer, _candidates, passages = await lesson_agent.run_lesson_agent(
        path_id="topic_test",
        kp_id="topic_test_m0_kp0",
        learning_context={"objective": "Name the stages", "focus": ""},
        knowledge_bases=("zephyr",),
        session_id="topic_test",
        model=FunctionModel(model),
    )
    assert answer.coverage.complete is False
    assert "No supporting passage" in answer.coverage.missing
    assert passages[0]["text"] == "Short."


@pytest.mark.asyncio
async def test_lesson_rag_return_stays_under_the_body_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    # LEAR-115 part 1: storage clips never bounded what the lesson model
    # received. The rag tool return itself is now capped.
    class HugeRegistry(_Registry):
        async def execute(self, name: str, **kwargs: object) -> _Result:
            self.calls.append(name)
            return _Result(
                "x" * 50_000,
                metadata={
                    "sources": [
                        {
                            "source_schema_version": 1,
                            "document_key": "zephyr.md",
                            "source_digest": "a" * 64,
                            "page_index": 0,
                            "evidence_text": "Scheduling evidence.",
                            "title": "Zephyr scheduling",
                        }
                    ]
                },
            )

    registry = HugeRegistry()
    monkeypatch.setattr(lesson_agent, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(lesson_agent, "_topic_source_index", lambda _path: {})
    seen_lengths: list[int] = []
    step = 0

    def model(messages: object, info: object) -> ModelResponse:
        nonlocal step
        step += 1
        for message in messages or []:
            for part in getattr(message, "parts", []) or []:
                content = getattr(part, "content", None)
                if isinstance(content, str):
                    seen_lengths.append(len(content))
        if step == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "rag", {"kb_name": "zephyr", "query": "rtos"}, tool_call_id="c1"
                    )
                ]
            )
        answer = lesson_agent.LessonAnswer(
            coverage=lesson_agent.LessonCoverage(complete=True),
            observations=["Covered."],
            selected=[0],
        )
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, answer.model_dump())])

    await lesson_agent.run_lesson_agent(
        path_id="topic_test",
        kp_id="topic_test_m0_kp0",
        learning_context={"objective": "Explain scheduling", "focus": ""},
        knowledge_bases=("zephyr",),
        session_id="topic_test",
        model=FunctionModel(model),
    )

    assert seen_lengths
    assert max(seen_lengths) < 9000
