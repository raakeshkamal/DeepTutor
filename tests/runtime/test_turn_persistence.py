"""Terminal persistence is exception-safe for every outcome (LEAR-120)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.services.session.turns.lifecycle import TurnPersistence


class _Owner:
    def __init__(self, *, transition_results=(), flush_failures=0):
        self._transition_results = list(transition_results)
        self._flush_failures = flush_failures
        self.flush_calls = 0
        self.transition_calls = 0
        self.published: list[str] = []

    async def _flush_buffered_events(self, _execution):
        self.flush_calls += 1
        if self._flush_failures > 0:
            self._flush_failures -= 1
            raise OSError("database is locked")

    async def _transition_execution(self, _execution, _status, _error="", **_kwargs):
        self.transition_calls += 1
        outcome = self._transition_results.pop(0) if self._transition_results else True
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def _publish_live_event(self, _execution, event):
        self.published.append(event.type.value)


def _execution():
    return SimpleNamespace(turn_id="turn-1", lease=None)


def _done():
    return StreamEvent(type=StreamEventType.DONE, source="test", metadata={"status": "completed"})


def _error():
    return StreamEvent(
        type=StreamEventType.ERROR, source="test", content="boom", metadata={}
    )


@pytest.mark.asyncio
async def test_finish_publishes_terminal_events_after_transition():
    owner = _Owner(transition_results=[True])

    transitioned, storage_failed = await TurnPersistence(owner).finish(
        _execution(), status="completed", done_event=_done(), trailing_events=(_error(),)
    )

    assert (transitioned, storage_failed) == (True, False)
    assert owner.published == ["error", "done"]
    assert owner.flush_calls == 2
    assert owner.transition_calls == 1


@pytest.mark.asyncio
async def test_finish_retries_locked_transition_until_it_lands():
    owner = _Owner(
        transition_results=[OSError("database is locked"), OSError("database is locked"), True]
    )

    transitioned, storage_failed = await TurnPersistence(owner).finish(
        _execution(), status="failed", done_event=_done()
    )

    assert transitioned is True
    assert storage_failed is True
    assert owner.transition_calls == 3
    assert owner.published == ["done"]


@pytest.mark.asyncio
async def test_finish_publishes_even_when_storage_keeps_failing():
    owner = _Owner(transition_results=[OSError("locked")] * 3, flush_failures=99)

    transitioned, storage_failed = await TurnPersistence(owner).finish(
        _execution(), status="failed", done_event=_done(), trailing_events=(_error(),)
    )

    assert (transitioned, storage_failed) == (False, True)
    assert owner.published == ["error", "done"]


@pytest.mark.asyncio
async def test_finish_lost_race_publishes_nothing():
    owner = _Owner(transition_results=[False])

    transitioned, storage_failed = await TurnPersistence(owner).finish(
        _execution(), status="completed", done_event=_done()
    )

    assert (transitioned, storage_failed) == (False, False)
    assert owner.published == []
