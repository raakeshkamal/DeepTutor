"""Bounded semantic assessment against immutable server question contracts.

Provider output is evidence, never a transaction. The learning service checks
the question, source access and answer again before committing a decision.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field

QUALITATIVE_ANSWER_CHAR_LIMIT = 10_000

# Only strip known table layout tags. A generic <...> pattern also consumes
# mathematical inequalities, and Markdown characters may be math operators.
_TABLE_MARKUP = re.compile(
    r"</?(?:table|thead|tbody|tfoot|tr|td|th)(?:\s+[^<>]*)?\s*/?>", re.IGNORECASE
)
_CJK_WRAP = re.compile(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])")
_FULL_WIDTH_ASCII = str.maketrans({chr(c): chr(c - 0xFEE0) for c in range(0xFF01, 0xFF5F)})


def _comparable(text: str) -> str:
    """Fold layout differences without erasing mathematical or word boundaries."""
    # NFC preserves subscripts/superscripts that NFKC would turn into digits.
    text = unicodedata.normalize("NFC", str(text or "")).translate(_FULL_WIDTH_ASCII)
    text = _TABLE_MARKUP.sub(" ", text)
    text = _CJK_WRAP.sub("", text)
    return " ".join(text.split())


class AssessmentUnavailable(ValueError):
    pass


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: Literal["correct", "partial", "incorrect", "ungraded"]
    confidence: float = Field(ge=0, le=1)
    feedback: str = Field(min_length=1, max_length=2000)
    reference_answer: str = Field(default="", max_length=6000)

    def receipt(self):
        final = self.result != "ungraded" and self.confidence >= 0.8
        result = self.result if final else "ungraded"
        return {
            "result": result,
            "final": final,
            "needs_clarification": not final,
            "is_correct": True if result == "correct" else False if result == "incorrect" else None,
            "feedback": self.feedback,
            "confidence": self.confidence,
            **({"reference_answer": self.reference_answer} if self.reference_answer else {}),
        }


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
            "visual_context",
        )
    } | {"options": question.choice_map}


def exact_verdict(question, answer):
    from deeptutor.learning.pending import resolve_choice_submission

    if not str(answer or "").strip():
        return Verdict(
            result="ungraded", confidence=0, feedback="Please provide an answer before assessment."
        )
    if question.visual_context:
        return None
    if question.question_type == "choice":
        label = resolve_choice_submission(answer, question.choice_map)
        if label:
            return Verdict(
                result="correct" if label == question.expected_answer else "incorrect",
                confidence=1,
                feedback=question.explanation or "Checked against the stored answer key.",
            )
        return Verdict(result="ungraded", confidence=0, feedback="Choose one unambiguous option.")
    normalized = answer.strip().casefold()
    if normalized and normalized in {
        v.strip().casefold() for v in [question.expected_answer, *question.accepted_answers]
    }:
        return Verdict(
            result="correct",
            confidence=1,
            feedback=question.explanation or "Matches the stored answer.",
        )
    return None


{}


def _answer_body(question) -> str:
    """The correct-answer text the learner had to produce, independent of label."""
    if question.choice_map:
        body = question.choice_map.get(question.expected_answer)
        if body:
            return body
    return question.expected_answer


def _same_stem(left: str, right: str) -> bool:
    """Only layout-normalized equality is safe for automatic rejection.

    Punctuation and case can change mathematical meaning; lexical similarity
    and a matching answer are not evidence that two exercises are identical.
    """
    return bool(_comparable(left)) and _comparable(left) == _comparable(right)


def _source_identity(question) -> str:
    sources = question.source_evidence.get("sources") or []
    return json.dumps(sources, sort_keys=True, ensure_ascii=False) if sources else ""


def _prior_correct_questions(store, path_id: str) -> list:
    """Leaves the learner already answered correctly on this path.

    A source-verifiable item can be the only one that binds, so the tutor tends
    to fall back on it instead of writing a new question. Reporting the ones
    already proven correct lets :func:`bind_questions` refuse a restatement by
    comparing the new stem and answer key against them.
    """
    try:
        interactions = store.list_interactions(path_id)
    except Exception:
        return []
    correct = []
    for interaction in interactions:
        result = interaction.result or {}
        receipts = result.get("results")
        if not isinstance(receipts, list):
            receipts = [{"question_id": interaction.question.question_id, **result}]
        by_id = {
            receipt.get("question_id"): receipt for receipt in receipts if isinstance(receipt, dict)
        }
        for leaf in interaction.question.questions or [interaction.question]:
            receipt = by_id.get(leaf.question_id)
            if receipt is not None and receipt.get("is_correct") is True:
                correct.append(leaf)
    return correct


def _refuse_restatement(question, prior_correct: list) -> None:
    body = _comparable(_answer_body(question))
    if not body:
        return
    source = _source_identity(question)
    if not source:
        return
    for answered in prior_correct:
        if answered.knowledge_point_id != question.knowledge_point_id:
            continue
        if _source_identity(answered) != source:
            continue
        if _comparable(_answer_body(answered)) != body:
            continue
        if _same_stem(question.prompt, answered.prompt):
            raise AssessmentUnavailable(
                "This question restates one the learner already answered correctly "
                "for this objective and source; it is not fresh evidence. Write a different question, "
                "or move on to another step."
            )


async def bind_question(store, progress, question, config=None):
    await bind_questions(store, progress, [question], config)


async def bind_questions(store, progress, questions, config=None):
    """One bounded source check for up to four exact question contracts."""
    from deeptutor.learning import source_support
    from deeptutor.learning.lesson_evidence import validate_evidence

    if not 1 <= len(questions) <= 4:
        raise AssessmentUnavailable("Bind one to four questions at a time.")
    items = []
    prior_correct = None
    for question in questions:
        evidence = json.loads(
            json.dumps(progress.lesson_evidence.get(question.knowledge_point_id, {}))
        )
        validate_evidence(
            store, progress, question.knowledge_point_id, evidence, allow_partial=True
        )
        question.source_evidence = evidence
        if not evidence:
            continue
        # A source-grounded question that restates a correct answer is not fresh
        # evidence; refuse it before spending the source check on it.
        if prior_correct is None:
            prior_correct = _prior_correct_questions(store, progress.book_id)
        if progress.current_stage != "review":
            _refuse_restatement(question, prior_correct)
        sources = [
            {
                "index": i,
                "ref": s.get("ref"),
                "text": s.get("text", ""),
                "quote": s.get("quote", ""),
                "supports": s.get("supports", ""),
            }
            for i, s in enumerate(evidence.get("sources", []))
        ]
        items.append({"question": question_contract(question), "sources": sources})
    if not items:
        return
    settings = source_support.load_source_support_settings()
    if len(items) == 1:
        single = items[0]
        verdict = await source_support.judge_source_support(
            question=single["question"],
            pages=single["sources"],
            config=config,
            settings=settings,
        )
        verdicts = {single["question"]["question_id"]: verdict}
    else:
        # One decision request carries every question and the shared pages.
        pages: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            for source in item["sources"]:
                key = json.dumps(source.get("ref") or {}, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    continue
                seen.add(key)
                pages.append(source)
                if len(pages) > 6:
                    raise AssessmentUnavailable(
                        "Assessment exceeds six source pages; split the question group."
                    )
        verdicts = await source_support.judge_source_support_batch(
            questions=[item["question"] for item in items],
            pages=pages,
            config=config,
            settings=settings,
        )
    for verdict in verdicts.values():
        if not verdict.accepted:
            raise AssessmentUnavailable(
                verdict.reason
                or "The selected source does not support this exact question and answer key."
            )
    # Commit only once every question in the group passed, so a refused member
    # never leaves a half-bound packet behind.
    by_id = {question.question_id: question for question in questions}
    for item in items:
        question_id = item["question"]["question_id"]
        # Citations come from the packet's own verified source refs, never from
        # model-authored quotes. Their indices stay local to this question's
        # sources so validate_question and _question_source_pages keep working.
        by_id[question_id].source_evidence["assessment_contract"] = {
            "fingerprint": fingerprint(question_contract(by_id[question_id])),
            "citations": [{"index": source["index"]} for source in item["sources"]],
        }


def validate_question(store, progress, question):
    from deeptutor.learning.lesson_evidence import LessonUnavailable, validate_evidence

    evidence = question.source_evidence
    binding = evidence.get("assessment_contract", {})
    # An issued question keeps its own source snapshot; only its cited pages
    # must still be published unchanged, not the whole index (#2650).
    validate_evidence(
        store,
        progress,
        question.knowledge_point_id,
        evidence,
        allow_partial=bool(binding),
        pinned_pages=True,
    )
    if binding and binding.get("fingerprint") != fingerprint(question_contract(question)):
        raise LessonUnavailable("The question or answer key changed since source verification.")
