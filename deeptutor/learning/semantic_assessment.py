"""Bounded semantic assessment against immutable server question contracts.

Provider output is evidence, never a transaction. The learning service checks
the question and the answer again before committing a decision.

There is no local shortcut. Every saved answer goes to the assessor agent, which
decides the correct answer itself and grades the learner against it. A stored
answer key that disagrees with the assessor is reported in the feedback, so a
wrong key cannot silently mark a correct learner wrong.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field

QUALITATIVE_ANSWER_CHAR_LIMIT = 10_000

# How sure the assessor must be before the engine saves its verdict.
FINAL_CONFIDENCE = 0.8


class AssessmentUnavailable(ValueError):
    pass


class GradeReceipt(TypedDict, total=False):
    """The saved shape of one assessor verdict (LEAR-100)."""

    result: str
    final: bool
    needs_clarification: bool
    is_correct: bool | None
    feedback: str
    confidence: float
    reference_answer: str


@dataclass(frozen=True, slots=True)
class MasteryTurnContext:
    """Typed turn metadata for one qualitative assessment (LEAR-100)."""

    session_id: str = ""
    turn_id: str = ""
    question: str = ""
    reference_answer: str = ""

    @classmethod
    def from_call(cls, kwargs: dict, *, question: str = "", reference_answer: str = "") -> "MasteryTurnContext":
        return cls(
            session_id=str(kwargs.get("session_id") or ""),
            turn_id=str(kwargs.get("turn_id") or ""),
            question=question,
            reference_answer=reference_answer,
        )


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: Literal["correct", "partial", "incorrect", "ungraded"]
    confidence: float = Field(ge=0, le=1)
    feedback: str = Field(min_length=1, max_length=2000)
    reference_answer: str = Field(default="", max_length=6000)

    def receipt(self) -> GradeReceipt:
        final = self.result != "ungraded" and self.confidence >= FINAL_CONFIDENCE
        result = self.result if final else "ungraded"
        receipt: GradeReceipt = {
            "result": result,
            "final": final,
            "needs_clarification": not final,
            "is_correct": True if result == "correct" else False if result == "incorrect" else None,
            "feedback": self.feedback,
            "confidence": self.confidence,
        }
        if self.reference_answer:
            receipt["reference_answer"] = self.reference_answer
        return receipt


def fingerprint(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def question_contract(question):
    return {
        key: getattr(question, key)
        for key in (
            "question_id",
            "knowledge_point_id",
            "module_id",
            "prompt",
            "question_type",
            "expected_answer",
            "explanation",
            "accepted_answers",
        )
    } | {"options": question.choice_map}


__all__ = [
    "FINAL_CONFIDENCE",
    "GradeReceipt",
    "MasteryTurnContext",
    "QUALITATIVE_ANSWER_CHAR_LIMIT",
    "AssessmentUnavailable",
    "Verdict",
    "fingerprint",
    "question_contract",
]
