"""A failed submission may be resent with a rebuilt payload (LEAR-110 follow-up).

After a reload the frontend rebuilds the request from its snapshot, so the
resend digest cannot match the original. When the prior turn failed (or never
started), the submission id rebinds to the new digest instead of erroring.
Completed turns keep the strict guard.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from deeptutor.services.session.sqlite_store import SQLiteSessionStore


def _link_turn(store: SQLiteSessionStore, submission_id: str, session_id: str, status: str) -> str:
    turn_id = f"turn-{status}-{submission_id}"
    now = time.time()
    with store._connect() as conn:
        conn.execute(
            "INSERT INTO turns (id, session_id, capability, status, created_at, updated_at,"
            " fencing_token, state_version, retryable) VALUES (?, ?, 'mastery_path', ?, ?, ?, 1, 1, 1)",
            (turn_id, session_id, status, now, now),
        )
        conn.execute(
            "UPDATE turn_submissions SET turn_id = ? WHERE client_submission_id = ?",
            (turn_id, submission_id),
        )
    return turn_id


@pytest.fixture()
def store(tmp_path: Path) -> SQLiteSessionStore:
    return SQLiteSessionStore(tmp_path / "retry.db")


@pytest.mark.asyncio
async def test_failed_prior_submission_accepts_rebuilt_digest(store: SQLiteSessionStore) -> None:
    session = await store.create_session("chat")
    session_id = session["id"]
    await store.reserve_submission("sub-failed", "digest-a", session_id)
    _link_turn(store, "sub-failed", session_id, "failed")

    assert await store.reserve_submission("sub-failed", "digest-b", session_id) == session_id
    # The id is now bound to the rebuilt digest, so an exact replay matches.
    assert await store.reserve_submission("sub-failed", "digest-b", session_id) == session_id


@pytest.mark.asyncio
async def test_completed_prior_submission_still_rejects_new_digest(
    store: SQLiteSessionStore,
) -> None:
    session = await store.create_session("chat")
    session_id = session["id"]
    await store.reserve_submission("sub-done", "digest-a", session_id)
    _link_turn(store, "sub-done", session_id, "completed")

    with pytest.raises(RuntimeError, match="different request or workspace"):
        await store.reserve_submission("sub-done", "digest-b", session_id)


@pytest.mark.asyncio
async def test_never_started_submission_accepts_new_digest(store: SQLiteSessionStore) -> None:
    session = await store.create_session("chat")
    session_id = session["id"]
    await store.reserve_submission("sub-orphan", "digest-a", session_id)

    assert await store.reserve_submission("sub-orphan", "digest-b", session_id) == session_id


@pytest.mark.asyncio
async def test_failed_prior_submission_still_rejects_other_conversation(
    store: SQLiteSessionStore,
) -> None:
    first = await store.create_session("one")
    second = await store.create_session("two")
    await store.reserve_submission("sub-x", "digest-a", first["id"])
    _link_turn(store, "sub-x", first["id"], "failed")

    with pytest.raises(RuntimeError, match="another conversation"):
        await store.reserve_submission("sub-x", "digest-b", second["id"])
