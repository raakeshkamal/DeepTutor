"""Failed card jobs retry with backoff; pops filter by path (LEAR-128)."""

from __future__ import annotations

import time

import pytest

from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    RepetitionState,
    ReviewTask,
)
from deeptutor.learning.review_cards import (
    REVIEW_CARD_MAX_ATTEMPTS,
    CardDraft,
    ReviewCardStore,
    queue_review_card_jobs,
)
from deeptutor.learning.storage import LearningStore


def _setup(store: LearningStore, book_id: str) -> str:
    kp = KnowledgePoint(
        id="kp1", name="Photosynthesis", type=KnowledgeType.MEMORY, module_id="m1"
    )
    progress = store.load(book_id)
    assert progress is not None

    def seed(tx):
        tx.progress.modules = [
            LearningModule(id="m1", name="Module", order=0, knowledge_points=[kp])
        ]
        tx.progress.mastery_levels["kp1"] = 0.95
        now = time.time()
        tx.progress.review_queue = [
            ReviewTask(
                id="task-1",
                knowledge_point_id="kp1",
                knowledge_type=KnowledgeType.MEMORY,
                due_at=now - 10,
                priority=1,
                state=RepetitionState(next_review_at=now - 10),
            )
        ]
        tx.touch()

    store.mutate(book_id, seed)
    progress = store.load(book_id)
    assert progress is not None
    with store._connect() as conn:
        queue_review_card_jobs(conn, progress, {"kp1"}, time.time())
        conn.commit()
    return "kp1"


def _job_row(store: LearningStore, book_id: str):
    with store._connect() as conn:
        return conn.execute(
            "SELECT status, attempts, next_attempt_at FROM review_card_jobs WHERE path_id = ?",
            (book_id,),
        ).fetchone()


def _backdate_retry(store: LearningStore, book_id: str) -> None:
    with store._connect() as conn:
        conn.execute(
            "UPDATE review_card_jobs SET next_attempt_at = 0 WHERE path_id = ?", (book_id,)
        )
        conn.commit()


def _draft(text: str) -> CardDraft:
    return CardDraft(
        question_kind="open",
        question_text=text,
        expected_answer="Light into chemical energy",
        explanation="Because chloroplasts capture light.",
        difficulty="medium",
    )


def test_failed_job_retries_after_backoff_not_before(tmp_path):
    learning = LearningStore(root=tmp_path)
    cards = ReviewCardStore(learning)
    from deeptutor.learning.service import LearningService

    LearningService(learning).get_or_create("book-a")
    _setup(learning, "book-a")

    job = cards.claim()
    assert job is not None
    cards.settle(job, [])
    row = _job_row(learning, "book-a")
    assert row["status"] == "failed"
    assert row["attempts"] == 1
    assert row["next_attempt_at"] > time.time()

    assert cards.claim() is None

    _backdate_retry(learning, "book-a")
    assert cards.claim() is not None


def test_retries_exhaust_at_the_cap(tmp_path):
    learning = LearningStore(root=tmp_path)
    cards = ReviewCardStore(learning)
    from deeptutor.learning.service import LearningService

    LearningService(learning).get_or_create("book-a")
    _setup(learning, "book-a")

    for _ in range(REVIEW_CARD_MAX_ATTEMPTS):
        job = cards.claim()
        assert job is not None
        cards.settle(job, [])
        _backdate_retry(learning, "book-a")

    row = _job_row(learning, "book-a")
    assert row["status"] == "failed"
    assert row["attempts"] == REVIEW_CARD_MAX_ATTEMPTS
    assert cards.claim() is None


def test_pop_ignores_other_paths_writing_jobs(tmp_path):
    learning = LearningStore(root=tmp_path)
    cards = ReviewCardStore(learning)
    from deeptutor.learning.service import LearningService

    service = LearningService(learning)
    service.get_or_create("book-a")
    service.get_or_create("book-b")
    _setup(learning, "book-a")

    job = cards.claim()
    assert job is not None
    cards.settle(job, [_draft("What does photosynthesis do?"), _draft("Second question?")])
    cards.make_due_available("leader-1")
    with learning._connect() as conn:
        card_id = conn.execute(
            "SELECT card_id FROM review_cards WHERE path_id = 'book-a' AND state = 'available'"
        ).fetchone()["card_id"]
        conn.execute(
            """INSERT INTO review_card_jobs
                 (path_id, knowledge_point_id, objective_fingerprint, status, updated_at)
               VALUES ('book-b', 'kp-other', 'fp', 'writing', ?)""",
            (time.time(),),
        )
        conn.commit()

    popped = cards.pop("book-a", card_id, "session-1", chat_busy=False)
    assert popped["ok"] is True


def test_cancel_preparation_is_terminal(tmp_path):
    learning = LearningStore(root=tmp_path)
    cards = ReviewCardStore(learning)
    from deeptutor.learning.service import LearningService

    LearningService(learning).get_or_create("book-a")
    _setup(learning, "book-a")

    assert cards.claim() is not None
    assert cards.cancel_preparation("book-a") == 1
    _backdate_retry(learning, "book-a")
    assert cards.claim() is None
