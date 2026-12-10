"""Labelled taps grade locally against the verified key (LEAR-132)."""

from __future__ import annotations

import pytest

from deeptutor.learning.pending import resolve_choice_submission
from deeptutor.learning.service import _local_choice_verdict, _local_first_choice_judge
from deeptutor.learning.semantic_assessment import Verdict

OPTIONS = {"A": "Mercury", "B": "Venus", "C": "Earth", "D": "Mars"}


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("C", "C"),
        ("`C`", "C"),
        ("*B*", "B"),
        ("__A__", "A"),
        ("$D$", "D"),
        ("**`C`**", "C"),
        ("`Earth`", "C"),
        ("*Venus*", "B"),
    ],
)
def test_wrapped_labels_resolve(answer, expected):
    assert resolve_choice_submission(answer, OPTIONS) == expected


def _item(answer: str, expected: str = "Earth") -> dict:
    return {
        "question_id": "q1",
        "question_type": "choice",
        "options": dict(OPTIONS),
        "answer": answer,
        "expected_answer": expected,
    }


def test_labelled_tap_matches_key_locally():
    verdict = _local_choice_verdict(_item("C"))
    assert verdict is not None
    assert verdict.result == "correct"
    assert verdict.confidence == 1.0


def test_wrong_label_is_incorrect_against_the_key():
    verdict = _local_choice_verdict(_item("*`A`*"))
    assert verdict is not None
    assert verdict.result == "incorrect"


def test_ambiguous_key_stays_unresolved():
    dupes = {"A": "Same", "B": "Same", "C": "Earth"}
    item = _item("A", expected="Same")
    item["options"] = dupes
    assert _local_choice_verdict(item) is None


def test_prose_answer_stays_unresolved():
    assert _local_choice_verdict(_item("I think it is the third planet")) is None


@pytest.mark.asyncio
async def test_local_first_judge_only_delegates_unresolved():
    seen: list[list[str]] = []

    async def fake_judge(_config, items):
        seen.append([item["question_id"] for item in items])
        return {
            item["question_id"]: Verdict(
                result="correct", confidence=0.9, feedback="assessor"
            )
            for item in items
        }

    wrapped = _local_first_choice_judge(fake_judge)
    verdicts = await wrapped(
        None,
        [_item("C"), {**_item("some long prose answer"), "question_id": "q2"}],
    )

    assert verdicts["q1"].result == "correct"
    assert verdicts["q1"].confidence == 1.0
    assert verdicts["q2"].feedback == "assessor"
    assert seen == [["q2"]]
