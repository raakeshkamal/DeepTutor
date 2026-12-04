"""The assessor prompt must name the learner's answer exactly once.

A real turn refused to grade two submitted choice answers ("No answer was
submitted for this item") while the receipt recorded those same answers. The
payload sent a bare ``answer`` key next to the question and its key, so the
model read it as the tutor's own answer. These tests pin the corrected shape.
"""

from __future__ import annotations

from deeptutor.capabilities.mastery.pydantic_runtime.assessor import (
    _prompt_items,
    _submitted_choice_label,
)

_ITEM = {
    "question_id": "q1",
    "knowledge_point_id": "kp1",
    "module_id": "m1",
    "prompt": "Which command runs a native_sim sample?",
    "question_type": "choice",
    "expected_answer": "A",
    "explanation": "west build -t run executes it.",
    "accepted_answers": [],
    "options": {"A": "west build -t run", "B": "west debug"},
    "answer": "A",
}


def test_prompt_names_the_learner_answer_and_never_a_bare_answer_key():
    shaped = _prompt_items([_ITEM])[0]

    assert shaped["learner_answer"] == "A"
    assert shaped["stored_answer_key"] == "A"
    assert "answer" not in shaped
    assert "expected_answer" not in shaped
    assert shaped["question"] == _ITEM["prompt"]
    assert shaped["options"] == _ITEM["options"]


def test_a_blank_learner_answer_stays_blank_and_is_never_invented():
    shaped = _prompt_items([{**_ITEM, "answer": ""}])[0]

    assert shaped["learner_answer"] == ""
    assert shaped["stored_answer_key"] == "A"


def test_submitted_choice_label_resolves_a_letter_inside_learner_text():
    assert _submitted_choice_label(_ITEM) == "A"
    assert _submitted_choice_label({**_ITEM, "answer": "I pick A"}) == "A"
    assert _submitted_choice_label({**_ITEM, "answer": ""}) == ""
    assert _submitted_choice_label({**_ITEM, "answer": "something else entirely"}) == ""


def test_a_non_choice_item_is_never_treated_as_a_submitted_choice():
    item = {**_ITEM, "question_type": "short", "answer": "A"}

    assert _submitted_choice_label(item) == ""
