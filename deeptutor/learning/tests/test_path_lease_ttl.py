"""Admin path leases expire after the TTL; turn leases never expire (LEAR-126)."""

import time

import pytest

from deeptutor.learning.storage import (
    ADMIN_LEASE_SESSION_ID,
    LearningStore,
    PathLeaseConflictError,
)


def _backdate(store: LearningStore, path_id: str, seconds: float) -> None:
    with store._connect() as conn:
        conn.execute(
            "UPDATE mastery_path_leases SET acquired_at = ? WHERE path_id = ?",
            (time.time() - seconds, path_id),
        )
        conn.commit()


def test_fresh_admin_lease_blocks_another_acquire(tmp_path):
    store = LearningStore(root=tmp_path)
    store.acquire_path_lease(
        "book_a", ADMIN_LEASE_SESSION_ID, "admin-turn-1", bind_session=False
    )
    with pytest.raises(PathLeaseConflictError):
        store.acquire_path_lease(
            "book_a", ADMIN_LEASE_SESSION_ID, "admin-turn-2", bind_session=False
        )


def test_stale_admin_lease_reads_as_absent(tmp_path):
    store = LearningStore(root=tmp_path)
    store.acquire_path_lease(
        "book_a", ADMIN_LEASE_SESSION_ID, "admin-turn-1", bind_session=False
    )
    _backdate(store, "book_a", 3600)
    assert store.get_path_lease("book_a") is None


def test_stale_admin_lease_acquire_takes_over(tmp_path):
    store = LearningStore(root=tmp_path)
    store.acquire_path_lease(
        "book_a", ADMIN_LEASE_SESSION_ID, "admin-turn-1", bind_session=False
    )
    _backdate(store, "book_a", 3600)
    lease = store.acquire_path_lease(
        "book_a", ADMIN_LEASE_SESSION_ID, "admin-turn-2", bind_session=False
    )
    assert lease.turn_id == "admin-turn-2"


def test_old_turn_lease_never_expires(tmp_path):
    store = LearningStore(root=tmp_path)
    store.acquire_path_lease("book_a", "session-1", "turn-1", bind_session=False)
    _backdate(store, "book_a", 3600)
    lease = store.get_path_lease("book_a")
    assert lease is not None and lease.turn_id == "turn-1"
    with pytest.raises(PathLeaseConflictError):
        store.acquire_path_lease("book_a", "session-2", "turn-2", bind_session=False)


def test_clear_all_path_leases_removes_every_row(tmp_path):
    store = LearningStore(root=tmp_path)
    store.acquire_path_lease(
        "book_a", ADMIN_LEASE_SESSION_ID, "admin-turn-1", bind_session=False
    )
    store.acquire_path_lease("book_b", "session-1", "turn-1", bind_session=False)
    assert store.clear_all_path_leases() == 2
    assert store.get_path_lease("book_a") is None
    assert store.get_path_lease("book_b") is None
