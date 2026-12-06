"""The PydanticAI runs land on the same durable usage ledger as the legacy stack."""

from __future__ import annotations

from decimal import Decimal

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
