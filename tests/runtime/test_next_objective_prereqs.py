"""Prerequisite locking, reteach after misses, recent attempts (LEAR-94)."""

from __future__ import annotations

from types import SimpleNamespace

from deeptutor.capabilities.mastery.pydantic_runtime.lesson_agent import _recent_attempts
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningEvidence,
    LearningModule,
    LearningProgress,
    QuizAttempt,
)
from deeptutor.learning.policy import next_objective


def _kp(kp_id: str, prerequisites: list[str] | None = None) -> KnowledgePoint:
    return KnowledgePoint(
        id=kp_id,
        name=kp_id,
        type=KnowledgeType.MEMORY,
        module_id="m1",
        prerequisite_ids=prerequisites or [],
    )


def _progress(*kps: KnowledgePoint, mastery=None, evidence=None) -> LearningProgress:
    progress = LearningProgress(book_id="book")
    progress.modules = [
        LearningModule(id="m1", name="Module", order=0, knowledge_points=list(kps))
    ]
    progress.mastery_levels = dict(mastery or {})
    progress.learning_evidence = list(evidence or [])
    return progress


def test_locked_objective_is_skipped_until_prerequisite_mastered():
    progress = _progress(_kp("kp-b", ["kp-a"]), _kp("kp-a"))
    step = next_objective(progress)
    assert step.knowledge_point_id == "kp-a"

    progress.mastery_levels["kp-a"] = 0.95
    step = next_objective(progress)
    assert step.knowledge_point_id == "kp-b"


def test_unknown_prerequisite_locks_but_never_dead_ends():
    progress = _progress(_kp("kp-x", ["ghost"]))
    step = next_objective(progress)
    # Last-resort fallback: locked step wins over a false "complete".
    assert step.knowledge_point_id == "kp-x"
    assert step.action != "complete"


def test_two_recent_misses_choose_reteach():
    evidence = [
        LearningEvidence(
            knowledge_point_id="kp1", assessment_type="quiz", result="incorrect", timestamp=1.0
        ),
        LearningEvidence(
            knowledge_point_id="kp1", assessment_type="quiz", result="partial", timestamp=2.0
        ),
    ]
    progress = _progress(_kp("kp1"), evidence=evidence)
    progress.mastery_levels["kp1"] = 0.3
    progress.quiz_attempts = [
        QuizAttempt(question_id="q1", knowledge_point_id="kp1", is_correct=False, result="incorrect"),
        QuizAttempt(question_id="q2", knowledge_point_id="kp1", is_correct=False, result="partial"),
    ]

    step = next_objective(progress)

    assert step.action == "reteach"
    assert "reteach" in step.reason


def test_latest_correct_avoids_reteach():
    evidence = [
        LearningEvidence(
            knowledge_point_id="kp1", assessment_type="quiz", result="incorrect", timestamp=1.0
        ),
        LearningEvidence(
            knowledge_point_id="kp1", assessment_type="quiz", result="correct", timestamp=2.0
        ),
    ]
    progress = _progress(_kp("kp1"), evidence=evidence)
    progress.mastery_levels["kp1"] = 0.3
    progress.quiz_attempts = [
        QuizAttempt(question_id="q1", knowledge_point_id="kp1", is_correct=False, result="incorrect"),
        QuizAttempt(question_id="q2", knowledge_point_id="kp1", is_correct=True, result="correct"),
    ]

    assert next_objective(progress).action == "practice"


def test_recent_attempts_helper_keeps_last_three_non_voided():
    evidence = [
        LearningEvidence(
            knowledge_point_id="kp1",
            assessment_type="quiz",
            result="incorrect",
            learner_answer=f"answer-{index}",
            feedback=f"fb-{index}",
            timestamp=float(index),
        )
        for index in range(5)
    ]
    evidence[3].voided = True
    progress = SimpleNamespace(learning_evidence=evidence)

    attempts = _recent_attempts(progress, "kp1")

    assert [item["answer"] for item in attempts] == ["answer-1", "answer-2", "answer-4"]
    assert attempts[0]["result"] == "incorrect"
