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
