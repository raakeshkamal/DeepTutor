"""Offline gates for the dedicated mastery memory compactor."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.capabilities.mastery.memory import MasteryContextBuilder
from deeptutor.capabilities.mastery.pydantic_runtime.context_compactor import (
    MemorySnapshot,
    run_memory_compactor,
)
from deeptutor.inference_contract import get_inference_port


def test_compactor_role_is_non_reasoning_with_no_yaml_output_override() -> None:
    role = get_inference_port().resolve("context_compactor")

    assert role.thinking is False
    assert role.alias == "dt-fast"
    assert role.max_output_tokens is None
    assert role.timeout_seconds >= role.first_event_timeout_seconds


def test_memory_snapshot_is_the_complete_validated_memory() -> None:
    snapshot = MemorySnapshot.model_validate(
        {
            "version": 1,
            "covered_archive_ids": ["a-1"],
            "learner_state": [{"note": "Student knows recursion.", "archive_ids": ["a-1"]}],
        }
    )

    assert snapshot.covered_archive_ids == ["a-1"]
    assert snapshot.preferences == []


@pytest.mark.asyncio
async def test_run_memory_compactor_returns_structured_output(monkeypatch: pytest.MonkeyPatch) -> None:
    import deeptutor.capabilities.mastery.pydantic_runtime.context_compactor as compactor

    snapshot = MemorySnapshot.model_validate(
        {
            "version": 1,
            "covered_archive_ids": ["a-1"],
            "learner_state": [{"note": "Student knows recursion.", "archive_ids": ["a-1"]}],
        }
    )

    class FakeResult:
        output = snapshot

        def usage(self):
            return SimpleNamespace(
                input_tokens=123,
                output_tokens=45,
                details={"reasoning": 0},
            )

    class FakeAgent:
        async def run(self, prompt: str):
            assert "a-1" in prompt
            return FakeResult()

    class FakeFactory:
        def build(self, *args, **kwargs):
            assert args[0] == "context_compactor"
            return FakeAgent()

    monkeypatch.setattr(
        "deeptutor.capabilities.mastery.pydantic_runtime.factory.AgentFactory",
        FakeFactory,
    )

    value, usage = await run_memory_compactor(
        material='{"archive_id":"a-1","content":"Recursion definition"}',
        session_id="s1",
        language="en",
    )

    assert value.covered_archive_ids == ["a-1"]
    assert value.learner_state[0].note == "Student knows recursion."
    assert usage == {
        "prompt_tokens": 123,
        "completion_tokens": 45,
        "reasoning_tokens": 0,
    }


def _tutor_window_config() -> SimpleNamespace:
    return SimpleNamespace(
        context_window=1_048_576,
        raw_context_window=1_048_576,
        max_tokens=None,
        model_name="dt-main",
    )


def test_mastery_history_budget_is_20_percent_of_the_tutor_window() -> None:
    builder = MasteryContextBuilder.__new__(MasteryContextBuilder)
    config = _tutor_window_config()

    assert builder._history_budget(config) == 209_715
    assert builder._memory_output_tokens(config) == 209_715
    assert builder._fold_budget(config) == 830_669


def test_retained_summary_budget_uses_the_history_share() -> None:
    builder = MasteryContextBuilder.__new__(MasteryContextBuilder)
    config = _tutor_window_config()

    assert builder._summary_budget(4_096, config) == 4_096
    assert builder._summary_budget(300_000, config) == 209_715


def test_a_summary_without_a_branch_leaf_is_not_scheduled(caplog) -> None:
    builder = MasteryContextBuilder.__new__(MasteryContextBuilder)
    builder.store = object()

    with caplog.at_level("WARNING"):
        builder._schedule_summary("session-1", None, {})

    assert MasteryContextBuilder._background == {}
    assert "reason=missing_branch_leaf" in caplog.text
    assert "session-1" in caplog.text


def _planner(limit: int) -> MasteryContextBuilder:
    builder = MasteryContextBuilder.__new__(MasteryContextBuilder)
    builder._fold_budget = limit
    builder._fold_prior = ""
    builder._fold_overhead = 0
    return builder


def _exchange(index: int, size: int = 200) -> dict:
    return {"id": index, "role": "user", "content": f"turn {index} " + "x" * size}


def test_last_21_turns_replay_raw_and_older_turns_form_one_batch() -> None:
    builder = _planner(1_000_000)
    messages = [_exchange(index) for index in range(1, 31)]

    older, recent = builder._select_recent_messages(messages, 0)

    assert [message["id"] for message in recent] == list(range(10, 31))
    assert [message["id"] for message in older] == list(range(1, 10))
    assert builder._fold_batch == older
    assert builder._fold_skipped is False


def test_compactor_input_trims_the_oldest_turns_until_it_fits() -> None:
    # Each exchange costs well over 100 tokens, so only the newest few fit.
    builder = _planner(700)
    messages = [_exchange(index, size=400) for index in range(1, 31)]

    older, recent = builder._select_recent_messages(messages, 0)

    assert [message["id"] for message in recent] == list(range(10, 31))
    # The whole older range still belongs to this fold's watermark.
    assert [message["id"] for message in older] == list(range(1, 10))
    batch_ids = [message["id"] for message in builder._fold_batch]
    assert batch_ids and batch_ids[-1] == 9
    assert batch_ids == list(range(10 - len(batch_ids), 10))
    assert builder._fold_skipped is False


def test_compactor_skips_when_not_even_the_newest_older_turn_fits() -> None:
    builder = _planner(1)
    messages = [_exchange(index) for index in range(1, 31)]

    builder._select_recent_messages(messages, 0)

    assert builder._fold_batch == []
    assert builder._fold_skipped is True
