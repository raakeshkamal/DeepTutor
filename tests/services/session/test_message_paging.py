"""Paged session history: latest page first, older pages by cursor."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from deeptutor.services.session.sqlite_store import SQLiteSessionStore


@pytest.fixture()
def store(tmp_path: Path) -> SQLiteSessionStore:
    return SQLiteSessionStore(tmp_path / "paging.db")


async def _seed(store: SQLiteSessionStore, count: int) -> tuple[str, list[int]]:
    session = await store.create_session("chat")
    session_id = session["id"]
    ids = []
    for i in range(count):
        ids.append(await store.add_message(session_id, "user", f"message {i}"))
    return session_id, ids


@pytest.mark.asyncio
async def test_latest_page_and_total(store: SQLiteSessionStore) -> None:
    session_id, ids = await _seed(store, 10)

    page = await store.get_session_with_messages(session_id, message_limit=3)

    assert [m["id"] for m in page["messages"]] == ids[-3:]
    assert page["messages_total"] == 10
    assert page["messages_has_older"] is True


@pytest.mark.asyncio
async def test_older_page_by_cursor(store: SQLiteSessionStore) -> None:
    session_id, ids = await _seed(store, 10)
    latest = await store.get_session_with_messages(session_id, message_limit=3)
    first_id = latest["messages"][0]["id"]

    older = await store.get_session_with_messages(
        session_id, message_limit=3, before_message_id=first_id
    )

    assert [m["id"] for m in older["messages"]] == ids[4:7]
    assert older["messages_has_older"] is True

    oldest = await store.get_session_with_messages(
        session_id, message_limit=3, before_message_id=older["messages"][0]["id"]
    )
    assert [m["id"] for m in oldest["messages"]] == ids[1:4]
    assert oldest["messages_has_older"] is True

    first_page = await store.get_session_with_messages(
        session_id, message_limit=3, before_message_id=oldest["messages"][0]["id"]
    )
    assert [m["id"] for m in first_page["messages"]] == [ids[0]]
    assert first_page["messages_has_older"] is False


@pytest.mark.asyncio
async def test_paged_load_seeds_latest_context_budget(store: SQLiteSessionStore) -> None:
    session_id, _ids = await _seed(store, 3)
    budget = {
        "window": 1000000,
        "used_tokens": 33437,
        "free_tokens": 966563,
        "segments": [{"key": "messages", "tokens": 33437}],
    }
    now = time.time()
    with store._connect() as conn:
        conn.execute(
            "INSERT INTO turns (id, session_id, capability, status, created_at, updated_at,"
            " fencing_token, state_version, retryable) VALUES (?, ?, 'mastery_path', 'completed', ?, ?, 1, 1, 1)",
            ("turn-budget", session_id, now, now),
        )
        conn.execute(
            "INSERT INTO turn_events (turn_id, seq, type, content, metadata_json, timestamp, created_at)"
            " VALUES (?, 1, 'result', '', ?, ?, ?)",
            ("turn-budget", json.dumps({"context_budget": budget}), now, now),
        )

    page = await store.get_session_with_messages(session_id, message_limit=2)

    assert page["context_budget"] == budget


@pytest.mark.asyncio
async def test_unpaged_load_still_returns_everything(store: SQLiteSessionStore) -> None:
    session_id, ids = await _seed(store, 10)

    session = await store.get_session_with_messages(session_id)

    assert [m["id"] for m in session["messages"]] == ids
    assert "messages_total" not in session
    assert "context_budget" not in session
