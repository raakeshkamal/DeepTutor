"""Review-card grades commit through LearningService (LEAR-131)."""

from __future__ import annotations

import time

from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    RepetitionState,
    ReviewTask,
)
from deeptutor.learning.review_cards import (
    CardDraft,
    ReviewCardStore,
    queue_review_card_jobs,
)
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore


def _seeded(tmp_path):
    learning = LearningStore(root=tmp_path)
    service = LearningService(learning)
    service.get_or_create("book-a")
    kp = KnowledgePoint(
        id="kp1", name="Photosynthesis", type=KnowledgeType.MEMORY, module_id="m1"
    )

    def seed(tx):
        tx.progress.modules = [
            LearningModule(id="m1", name="Module", order=0, knowledge_points=[kp])
        ]
        tx.progress.mastery_levels["kp1"] = 0.95
        tx.progress.knowledge_types["kp1"] = KnowledgeType.MEMORY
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

    learning.mutate("book-a", seed)
    progress = learning.load("book-a")
    assert progress is not None
    with learning._connect() as conn:
        queue_review_card_jobs(conn, progress, {"kp1"}, time.time())
        conn.commit()
    return learning, ReviewCardStore(learning)


def _draft(text: str) -> CardDraft:
    return CardDraft(
        question_kind="open",
        question_text=text,
        expected_answer="Light into chemical energy",
        explanation="Because chloroplasts capture light.",
        difficulty="medium",
    )


def _available_card(cards: ReviewCardStore) -> str:
    job = cards.claim()
    assert job is not None
    cards.settle(job, [_draft("What does photosynthesis do?"), _draft("Second question?")])
    cards.make_due_available("leader-1")
    listed = cards.available("book-a")["cards"]
    assert listed
    return listed[0]["card_id"]


def test_wrong_card_answer_moves_mastery_and_records_evidence(tmp_path):
    learning, cards = _seeded(tmp_path)
    card_id = _available_card(cards)
    assert cards.pop("book-a", card_id, "sess-1", chat_busy=False)["ok"] is True

    committed = cards.commit_grade(
        "sess-1",
        "book-a",
        card_id,
        {"result": "incorrect", "confidence": 0.9, "feedback": "No."},
        "wrong answer",
    )

    assert committed is True
    progress = learning.load("book-a")
    assert progress is not None
    assert progress.mastery_levels.get("kp1", 0.0) < 0.95
    # A wrong card answer lowers the BKT posterior without zeroing it: one miss
    # is evidence against knowledge, not proof that none exists (LEAR-95).
    assert 0.0 < progress.mastery_levels.get("kp1", 0.0) < 0.1
    evidence = [
        item for item in progress.learning_evidence if item.question_id == card_id
    ]
    assert len(evidence) == 1
    assert evidence[0].result == "incorrect"
    assert evidence[0].learner_answer == "wrong answer"
    state = progress.repetition_states["kp1"]
    assert state.consecutive_wrong >= 1
    with learning._connect() as conn:
        row = conn.execute(
            "SELECT state FROM review_cards WHERE card_id = ?", (card_id,)
        ).fetchone()
    assert row["state"] == "closed"


def test_correct_card_answer_keeps_mastery_and_closes_card(tmp_path):
    learning, cards = _seeded(tmp_path)
    card_id = _available_card(cards)
    assert cards.pop("book-a", card_id, "sess-1", chat_busy=False)["ok"] is True

    committed = cards.commit_grade(
        "sess-1",
        "book-a",
        card_id,
        {"result": "correct", "confidence": 0.95, "feedback": "Yes."},
        "Light into chemical energy",
    )

    assert committed is True
    progress = learning.load("book-a")
    assert progress is not None
    assert progress.mastery_levels.get("kp1", 0.0) > 0.0
    evidence = [
        item for item in progress.learning_evidence if item.question_id == card_id
    ]
    assert len(evidence) == 1
    assert evidence[0].result == "correct"
