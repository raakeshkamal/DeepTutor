"""The PydanticAI runs land on the same durable usage ledger as the legacy stack."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic_ai.usage import RunUsage

from deeptutor.capabilities.mastery.pydantic_runtime import usage as agent_usage
from deeptutor.services.llm import usage_ledger


def test_record_agent_usage_writes_role_and_tokens(monkeypatch, tmp_path):
    recorded = {}

    def fake_record_call(path, call, **kwargs):
        recorded.update(path=path, call=call, **kwargs)

    monkeypatch.setattr(usage_ledger, "ledger_path", lambda: tmp_path / "usage.sqlite3")
    monkeypatch.setattr(usage_ledger, "record_call", fake_record_call)

    usage = RunUsage(
        requests=3,
        input_tokens=1200,
        cache_read_tokens=900,
        cache_write_tokens=100,
        output_tokens=200,
        output_reasoning_tokens=80,
        cost=Decimal("0.0123"),
    )
    agent_usage.record_agent_usage(
        "tutor",
        usage,
        session_id="s1",
        turn_id="t1",
        started_at=5.0,
        ttft_seconds=1.25,
        duration_seconds=4.5,
    )

    call = recorded["call"]
    assert call["prompt_tokens"] == 1200
    assert call["completion_tokens"] == 200
    assert call["cache_read_input_tokens"] == 900
    assert call["cache_creation_input_tokens"] == 100
    assert call["reasoning_tokens"] == 80
    assert call["requests"] == 3
    assert call["cost"] == 0.0123
    assert call["ttft_seconds"] == 1.25
    assert call["duration_seconds"] == 4.5
    assert call["estimated"] is False
    assert recorded["source"] == "tutor"
    assert recorded["session_id"] == "s1"
    assert recorded["turn_id"] == "t1"
    assert recorded["started_at"] == 5.0


def test_record_agent_usage_feeds_the_turn_footer(monkeypatch):
    from deeptutor.services.llm.metrics import TurnUsage, current_usage

    monkeypatch.setattr(usage_ledger, "record_call", lambda *_args, **_kwargs: None)
    collector = TurnUsage(turn_id="t1")
    token = current_usage.set(collector)
    try:
        agent_usage.record_agent_usage(
            "tutor", RunUsage(input_tokens=10, cache_read_tokens=4), turn_id="t1"
        )
    finally:
        current_usage.reset(token)

    # The chat footer reads this summary off the turn's DONE event.
    summary = collector.summary()
    assert summary["prompt_tokens"] == 10
    assert summary["cache_hit_rate"] == 0.4


def test_record_agent_usage_never_raises(monkeypatch):
    def broken(*_args, **_kwargs):
        raise OSError("ledger is gone")

    monkeypatch.setattr(usage_ledger, "record_call", broken)
    # Measurement must never fail the lesson it is measuring.
    agent_usage.record_agent_usage("assessor", RunUsage(input_tokens=1))


def test_usage_call_prices_from_the_table_when_provider_reports_no_cost():
    from deeptutor.inference_contract import ModelPriceSpec

    pricing = ModelPriceSpec(
        input_per_million=1.0, output_per_million=2.7, cache_read_per_million=0.1
    )
    usage = RunUsage(input_tokens=1_000_000, cache_read_tokens=1000, output_tokens=500_000)

    call = agent_usage.usage_call(usage, model="dt-main", pricing=pricing)

    assert call["cost"] == 2.3491


def test_record_agent_usage_resolves_shipped_pricing_by_alias(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPTUTOR_ROUTER_PRIMARY_KEY", "dummy")
    recorded = {}
    monkeypatch.setattr(usage_ledger, "ledger_path", lambda: tmp_path / "usage.sqlite3")
    monkeypatch.setattr(
        usage_ledger,
        "record_call",
        lambda path, call, **kwargs: recorded.update(call=call, **kwargs),
    )

    agent_usage.record_agent_usage(
        "tutor", RunUsage(input_tokens=1000, output_tokens=100), model="dt-main"
    )

    assert recorded["call"]["cost"] > 0


@pytest.mark.asyncio
async def test_assessor_records_ttft_and_model(monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace as _NS

    from deeptutor.capabilities.mastery.pydantic_runtime import assessor as assessor_module
    from deeptutor.learning.semantic_assessment import Verdict

    captured: dict = {}

    class _Event:
        def __init__(self, output):
            self.result = _NS(output=output)

    class _Agent:
        model = _NS(model_name="dt-fast")

        @asynccontextmanager
        async def run_stream_events(self, _sent, **_kwargs):
            async def stream():
                yield _Event(Verdict(result="correct", confidence=0.9, feedback="ok"))

            yield stream()

    class _Factory:
        def budget(self, _role):
            return _NS(timeout=5.0, usage_limits=None)

        def build(self, _role, **_kwargs):
            return _Agent()

    monkeypatch.setattr(assessor_module, "AgentFactory", _Factory)
    monkeypatch.setattr(assessor_module, "AgentRunResultEvent", _Event)
    monkeypatch.setattr(
        agent_usage,
        "record_agent_usage",
        lambda role, usage, **kwargs: captured.update(role=role, **kwargs),
    )

    await assessor_module.judge_saved_answers(
        [
            {
                "question_id": "q1",
                "knowledge_point_id": "kp1",
                "question_type": "open",
                "prompt": "Explain it.",
                "answer": "Because reasons.",
            }
        ],
        session_id="session-1",
        knowledge_bases=(),
    )

    assert captured["role"] == "assessor"
    assert captured["model"] == "dt-fast"
    assert captured["ttft_seconds"] is not None and captured["ttft_seconds"] >= 0
    assert captured["duration_seconds"] is not None
