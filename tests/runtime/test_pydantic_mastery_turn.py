"""Exercise the real turn producer without sending a provider request."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from openai import AsyncOpenAI
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai import models
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from deeptutor.capabilities.mastery.pydantic_runtime.factory import AgentFactory, GatewaySettings
from deeptutor.capabilities.mastery.pydantic_runtime.tutor import run_mastery_tutor
from deeptutor.capabilities.mastery.tools import MasteryBuildTool
from deeptutor.core.context import UnifiedContext
from deeptutor.core.stream import StreamEventType
from deeptutor.learning.storage import LearningStore
from deeptutor.runtime.stream_bus import StreamBus
from deeptutor.services.llm.inference_router import ROUTER_BASE_URL, ROUTER_LOCAL_KEY


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)


def _use_model(monkeypatch, stream_function):
    build = AgentFactory.build

    def build_test(self, role, **kwargs):
        return build(self, role, model=FunctionModel(stream_function=stream_function), **kwargs)

    monkeypatch.setattr(AgentFactory, "build", build_test)


async def _events(bus):
    await bus.close()
    return [event async for event in bus.subscribe()]


def test_gateway_defaults_need_no_credential_file(tmp_path, monkeypatch):
    # The router runs in this process, so there is no gateway address to reach
    # and no key file to read. Nothing secret exists for this object to hold.
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    gateway = GatewaySettings.from_runtime()
    assert gateway.base_url == ROUTER_BASE_URL
    assert gateway.api_key == ROUTER_LOCAL_KEY
    assert not (tmp_path / "litellm").exists()
    # `api_key` is excluded from repr, so no credential-shaped value can reach
    # a log line through this object.
    assert "depth" not in repr(gateway)
    assert "deeptutor-in-process" not in repr(gateway)


@pytest.mark.asyncio
async def test_quiz_keeps_the_key_private_and_ends_the_turn(tmp_path, monkeypatch):
    root = tmp_path / "learning"
    store_init = LearningStore.__init__

    def use_fixture_store(self, *args, **kwargs):
        store_init(self, root)

    monkeypatch.setattr(LearningStore, "__init__", use_fixture_store)
    built = await MasteryBuildTool().execute(
        _mastery_path_id="tutor_fixture",
        modules=[{"name": "Test", "knowledge_points": [{"name": "Recall", "type": "memory"}]}],
    )
    assert built.success, built.content
    objective = LearningStore().load("tutor_fixture").modules[0].knowledge_points[0].id
    calls = 0

    async def model_stream(messages, info):
        nonlocal calls
        calls += 1
        assert calls == 1, "Posting a quiz must end the run without another model request"
        assert "web_search" not in {tool.name for tool in info.function_tools}
        yield "A short practice question."
        yield {0: DeltaToolCall("mastery_quiz", json.dumps({
            "knowledge_point_id": objective,
            "question": "What is the fixture word?",
            "expected_answer": "PRIVATE-ANSWER",
            "_mastery_path_id": "not-this-path",
        }), tool_call_id="quiz-1")}

    _use_model(monkeypatch, model_stream)
    context = UnifiedContext(
        session_id="tutor-session",
        user_message="Quiz me.",
        metadata={"mastery_mode": True, "mastery_path_id": "tutor_fixture", "turn_id": "quiz-turn"},
    )
    bus = StreamBus()
    await run_mastery_tutor(context, bus)
    events = await _events(bus)
    assert calls == 1
    assert len([event for event in events if event.type == StreamEventType.TOOL_CALL]) == 1
    result = next(event for event in events if event.type == StreamEventType.TOOL_RESULT)
    assert result.metadata["tool_metadata"]["mastery_question"]
    assert all("PRIVATE-ANSWER" not in json.dumps(event.to_dict()) for event in events)
    assert LearningStore().get_active_interaction("tutor_fixture") is not None
    assert bus.result_completion is True
    assert all(event.type != StreamEventType.DONE for event in events)


@pytest.mark.asyncio
async def test_clarification_waits_for_the_existing_reply_callback(monkeypatch):
    calls = 0

    async def model_stream(messages, info):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {0: DeltaToolCall("ask_user", json.dumps({"questions": [
                {"id": "focus", "header": "Focus", "prompt": "Which part?"}
            ]}), tool_call_id="ask-1")}
        else:
            assert "Borrowing" in str(messages[-1])
            yield "Let us discuss borrowing."

    async def reply():
        return {"text": "Borrowing"}

    _use_model(monkeypatch, model_stream)
    context = UnifiedContext(user_message="Help me with Rust.", metadata={"mastery_mode": True})
    context.runtime.wait_for_user_reply = reply
    bus = StreamBus()
    await run_mastery_tutor(context, bus)
    events = await _events(bus)
    pause = next(event for event in events if event.type == StreamEventType.WAIT_FOR_INPUT)
    assert pause.metadata["tool_call_id"] == "ask-1"
    assert calls == 2
    assert bus.result_completion is True


@pytest.mark.asyncio
async def test_tutor_gateway_wire_format_with_no_network(monkeypatch):
    gateway = GatewaySettings(api_key="fixture-key")
    monkeypatch.setattr(GatewaySettings, "from_runtime", classmethod(lambda cls: gateway))
    requests = []

    def reply(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        # The router no longer listens on a port; the client targets the
        # in-process endpoint, which this mock transport intercepts.
        assert request.url == f"{ROUTER_BASE_URL}/chat/completions"
        assert request.headers["x-dt-session"].startswith("dt_")
        body = json.loads(request.content)
        assert body["model"] == "dt-main"
        # Group 1 asks dt-main for high.
        assert body["reasoning_effort"] == "high"
        assert body["stream"] is True
        assert body["parallel_tool_calls"] is False
        chunks = [
            {"delta": {"role": "assistant", "reasoning_content": "Reason."}},
            {"delta": {"content": "Answer."}},
            {"delta": {}, "finish_reason": "stop"},
        ]
        text = "".join(
            "data: " + json.dumps({
                "id": "fixture", "created": 0, "model": "dt-main",
                "object": "chat.completion.chunk", "choices": [{"index": 0, **chunk}],
            }) + "\n\n"
            for chunk in chunks
        )
        return httpx.Response(200, text=text + "data: [DONE]\n\n", headers={
            "content-type": "text/event-stream",
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http_client:
        client = AsyncOpenAI(base_url=gateway.base_url, api_key=gateway.api_key, http_client=http_client)
        monkeypatch.setattr(
            "deeptutor.capabilities.mastery.pydantic_runtime.factory.OpenAIProvider",
            lambda **_: OpenAIProvider(openai_client=client),
        )
        # The SDK request is intercepted by the mock transport above.
        monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", True)
        bus = StreamBus()
        await run_mastery_tutor(UnifiedContext(session_id="fixture", user_message="Teach."), bus)
        events = await _events(bus)
    assert len(requests) == 1
    assert [(event.type, event.content) for event in events if event.content] == [
        (StreamEventType.THINKING, "Reason."),
        (StreamEventType.CONTENT, "Answer."),
    ]


@pytest.mark.asyncio
async def test_orchestrator_runs_pydantic_and_closes_the_lease(monkeypatch, tmp_path):
    from deeptutor.runtime.orchestrator import ChatOrchestrator

    root = tmp_path / "learning"
    store_init = LearningStore.__init__

    def use_fixture_store(self, *args, **kwargs):
        store_init(self, root)

    monkeypatch.setattr(LearningStore, "__init__", use_fixture_store)

    async def model_stream(messages, info):
        assert LearningStore().get_path_lease("direct-path") is not None
        yield "A bounded answer."

    _use_model(monkeypatch, model_stream)
    ctx = UnifiedContext(
        session_id="direct-session", user_message="Teach.",
        metadata={"mastery_path_id": "direct-path"},
    )
    events = [event async for event in ChatOrchestrator().handle(ctx)]
    done = [event for event in events if event.type == StreamEventType.DONE]
    assert len(done) == 1
    assert done[0].metadata["status"] == "completed"
    assert next(event for event in events if event.type == StreamEventType.RESULT).metadata["engine"] == "pydantic_ai"
    assert LearningStore().get_path_lease("direct-path") is None


@pytest.mark.asyncio
async def test_cancelling_the_turn_closes_the_model_stream_and_releases_its_lease(
    monkeypatch, tmp_path,
):
    from deeptutor.runtime.orchestrator import ChatOrchestrator

    root = tmp_path / "learning"
    store_init = LearningStore.__init__

    def use_fixture_store(self, *args, **kwargs):
        store_init(self, root)

    monkeypatch.setattr(LearningStore, "__init__", use_fixture_store)
    started = asyncio.Event()
    closed = asyncio.Event()

    async def model_stream(messages, info):
        try:
            yield "Partial answer."
            started.set()
            await asyncio.Future()
        finally:
            closed.set()

    _use_model(monkeypatch, model_stream)
    context = UnifiedContext(
        session_id="cancel-session", user_message="Teach.",
        metadata={"mastery_path_id": "cancel-path"},
    )

    async def consume():
        async for _ in ChatOrchestrator().handle(context):
            pass

    task = asyncio.create_task(consume())
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        assert LearningStore().get_path_lease("cancel-path") is not None
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert closed.is_set()
    assert LearningStore().get_path_lease("cancel-path") is None


@pytest.mark.asyncio
async def test_turn_runtime_persists_pydantic_reply_and_one_terminal_event(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from deeptutor.services.session.sqlite_store import SQLiteSessionStore
    from deeptutor.services.session.turn_runtime import TurnRuntimeManager

    async def model_stream(messages, info):
        yield "A persisted tutor reply."

    _use_model(monkeypatch, model_stream)
    monkeypatch.setattr("deeptutor.services.llm.config.get_llm_config", lambda: SimpleNamespace())
    store = SQLiteSessionStore(tmp_path / "tutor-turns.db")
    runtime = TurnRuntimeManager(store)
    session, turn = await runtime.start_turn({
        "type": "start_turn",
        "content": "Explain borrowing.",
        "capability": "mastery_path",
        "language": "en",
        "attachments": [],
        "knowledge_bases": [],
        "config": {},
    })
    events = [event async for event in runtime.subscribe_turn(turn["id"], after_seq=0)]
    assert len([event for event in events if event["type"] == "done"]) == 1
    assert all(event["type"] != "error" for event in events)
    assert any(event["content"] == "A persisted tutor reply." for event in events)
    messages = await store.get_messages(session["id"])
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[-1]["content"] == "A persisted tutor reply."
