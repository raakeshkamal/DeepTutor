"""Topic GET endpoints return 404 for a missing path and never create one (LEAR-123)."""

import asyncio

import pytest
from fastapi import HTTPException

from deeptutor.api.routers import mastery_path as router_module
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore


@pytest.fixture()
def service(monkeypatch, tmp_path):
    svc = LearningService(store=LearningStore(root=tmp_path))
    monkeypatch.setattr(router_module, "get_learning_service", lambda: svc)
    return svc


def test_progress_map_missing_path_returns_404_without_creating(service):
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(router_module.get_progress_map("missing_book"))
    assert excinfo.value.status_code == 404
    assert not service.store.exists("missing_book")


def test_progress_board_missing_path_returns_404_without_creating(service):
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(router_module.get_progress_board("missing_book"))
    assert excinfo.value.status_code == 404
    assert not service.store.exists("missing_book")


def test_progress_map_existing_path_still_answers(service):
    service.get_or_create("real_book")
    payload = asyncio.run(router_module.get_progress_map("real_book"))
    assert payload["book_id"] == "real_book"


def test_rename_leaves_live_turn_lease_alone(monkeypatch, tmp_path):
    # LEAR-125: a rename is label-only. It must not cancel the live turn
    # (including an ask_user wait) or take the admin lease against it.
    store = LearningStore(root=tmp_path)
    svc = LearningService(store=store)
    svc.get_or_create("real_book")
    store.acquire_path_lease("real_book", "session-1", "turn-1", bind_session=False)
    monkeypatch.setattr(router_module, "LearningStore", lambda: store)

    payload = asyncio.run(
        router_module.rename_progress(
            "real_book", router_module.RenamePathRequest(name="New name")
        )
    )

    assert payload["name"] == "New name"
    lease = store.get_path_lease("real_book")
    assert lease is not None and lease.turn_id == "turn-1"
    assert lease.session_id == "session-1"
