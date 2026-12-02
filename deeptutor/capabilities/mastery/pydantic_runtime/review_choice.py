"""Grade a learner-selected review card outside the chat transcript."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from deeptutor.capabilities.mastery.pydantic_runtime.assessor import (
    judge_saved_answers,
    topic_knowledge_bases,
)
from deeptutor.learning.review_cards import ReviewCardStore
from deeptutor.learning.semantic_assessment import Verdict
from deeptutor.learning.storage import LearningStore
from deeptutor.services.workspace.knowledge import learning_source_access

logger = logging.getLogger(__name__)
_NOT_GRADED = "Not graded. No grade was saved."


def _normal(value: Any) -> str:
    return re.sub(r"\W+", " ", str(value or "").casefold()).strip()


def _exact_verdict(card: dict[str, Any], answer: str) -> Verdict:
    """Exact cards need no model. Only the stored key and terms decide."""
    accepted = [card["expected_answer"], *card.get("equivalent_terms", [])]
    options = card.get("options") or []
    label = re.fullmatch(r"[A-Da-d]", answer.strip())
    if label and options:
        index = ord(label.group(0).upper()) - ord("A")
        if 0 <= index < len(options):
            accepted.append(options[index])
    correct = any(_normal(value) == _normal(answer) for value in accepted if value)
    return Verdict(
        result="correct" if correct else "incorrect",
        confidence=1.0,
        feedback=card["explanation"],
        reference_answer=card["expected_answer"],
    )


async def grade_popped_card(path_id: str, session_id: str, answer: str) -> dict[str, Any]:
    """Assess one pinned answer, then let the engine commit the verdict."""
    text = answer.strip()
    if not text:
        return {"status": "not_graded", "message": _NOT_GRADED}
    store = ReviewCardStore(LearningStore())
    card = await asyncio.to_thread(store.answer_contract, session_id, path_id)
    if card is None:
        return {"status": "missing", "message": "No review card is pinned."}
    try:
        if card["question_kind"] == "exact":
            verdict = _exact_verdict(card, text)
        else:
            item = {
                "question_id": card["card_id"],
                "assessment_type": "qualitative",
                "prompt": card["question_text"],
                "expected_answer": card["expected_answer"],
                "objective": {
                    "id": card["knowledge_point_id"],
                    "name": card["objective_text"],
                    "type": "concept",
                },
                "module_id": card.get("module_id", ""),
                "answer": text,
                "accepted_answers": card.get("equivalent_terms", []),
                "options": card.get("options", []),
                "source_evidence": {"sources": card.get("source_refs", [])},
            }
            knowledge_bases = await topic_knowledge_bases(path_id)
            with learning_source_access(knowledge_bases):
                verdicts = await judge_saved_answers(
                    [item],
                    session_id=session_id,
                    knowledge_bases=knowledge_bases,
                )
            verdict = verdicts[card["card_id"]]
    except Exception as exc:
        logger.warning("Review card assessment failed: %s", type(exc).__name__)
        return {"status": "not_graded", "message": _NOT_GRADED}

    receipt = verdict.receipt()
    if not receipt["final"]:
        # An ungraded verdict is not a saved grade. The card stays pinned.
        return {"status": "not_graded", "message": _NOT_GRADED, "receipt": receipt}
    committed = await asyncio.to_thread(
        store.commit_grade, session_id, path_id, card["card_id"], receipt, text
    )
    if not committed:
        return {"status": "not_graded", "message": _NOT_GRADED}
    return {
        "status": "graded",
        "receipt": receipt,
        "expected_answer": card["expected_answer"],
        "explanation": card["explanation"],
        "source_refs": card.get("source_refs", []),
    }
