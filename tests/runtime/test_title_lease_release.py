"""A quick reply must succeed while session title generation is pending (LEAR-121).

The turn releases both leases before the title runs detached, so the title
call (up to 20 s) no longer blocks the next turn on the session.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from deeptutor.services.session.turns.executor import (
    _DETACHED_TITLE_TASKS,
    TurnExecutor,
)


class _FakeCoordinator:
    def __init__(self) -> None:
        self.released: list = []

    async def release_turn(self, lease) -> None:
        self.released.append(lease)


def _executor_and_execution():
    executor = TurnExecutor.__new__(TurnExecutor)
    coordinator = _FakeCoordinator()
    executor.coordinator = coordinator
    lease = object()
    execution = SimpleNamespace(turn_id="turn-1", lease=lease)
    return executor, coordinator, execution, lease


@pytest.mark.asyncio
async def test_release_execution_leases_is_idempotent():
    executor, coordinator, execution, lease = _executor_and_execution()

    await executor._release_execution_leases(execution, {})
    await executor._release_execution_leases(execution, {})

    assert coordinator.released == [lease]
    assert execution.lease is None


@pytest.mark.asyncio
async def test_title_runs_detached_after_lease_release():
    executor, coordinator, execution, lease = _executor_and_execution()
    title_started = asyncio.Event()
    title_may_finish = asyncio.Event()
    flushed: list = []

    async def fake_title(**_kwargs):
        title_started.set()
        await title_may_finish.wait()

    async def fake_flush(_execution):
        flushed.append(_execution)

    executor._maybe_generate_session_title = fake_title
    executor._flush_buffered_events = fake_flush

    await executor._release_execution_leases(execution, {})
    task = asyncio.create_task(
        executor._run_detached_title(
            execution=execution, session_id="session-1", ui_language="en"
        )
    )
    _DETACHED_TITLE_TASKS.add(task)
    task.add_done_callback(_DETACHED_TITLE_TASKS.discard)

    await asyncio.wait_for(title_started.wait(), timeout=5)
    # The lease is already gone while the title call is still pending: a
    # quick reply can take the session now.
    assert execution.lease is None
    assert coordinator.released == [lease]
    assert task in _DETACHED_TITLE_TASKS
    assert not task.done()

    title_may_finish.set()
    await asyncio.wait_for(task, timeout=5)

    assert flushed == [execution]
    assert task not in _DETACHED_TITLE_TASKS
