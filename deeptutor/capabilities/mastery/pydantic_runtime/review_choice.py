"""Grade a learner-selected review card outside the chat transcript."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from deeptutor.capabilities.mastery.pydantic_runtime.assessor import (
    judge_saved_answers,
    topic_knowledge_bases,
)
from deeptutor.learning.review_cards import ReviewCardStore
from deeptutor.learning.storage import LearningStore
from deeptutor.services.workspace.knowledge import learning_source_access

logger = logging.getLogger(__name__)
_NOT_GRADED = "Not graded. No grade was saved."


async def grade_popped_card(path_id: str, session_id: str, answer: str) -> dict[str, Any]:
    """Assess one pinned answer, then let the engine commit the verdict.

    Every card goes to the assessor, including a card whose answer key looks
    exact. A stored key is written by a model and can be wrong; the assessor
    re-derives the correct answer before the engine saves anything.
    """
    text = answer.strip()
    if not text:
        return {"status": "not_graded", "message": _NOT_GRADED}
    store = ReviewCardStore(LearningStore())
    card = await asyncio.to_thread(store.answer_contract, session_id, path_id)
    if card is None:
        return {"status": "missing", "message": "No review card is pinned."}
    try:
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
        "expected_answer": receipt.get("reference_answer") or card["expected_answer"],
        "explanation": card["explanation"],
        "source_refs": card.get("source_refs", []),
    }


__all__ = ["grade_popped_card"]
