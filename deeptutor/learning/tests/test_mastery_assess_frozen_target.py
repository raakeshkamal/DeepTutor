"""A retry is graded against the first reference answer, not a new one."""

from __future__ import annotations

import pytest

from deeptutor.capabilities.mastery.mode import STUDY
from deeptutor.learning import semantic_assessment
from deeptutor.learning.storage import LearningStore
from deeptutor.tools.mastery_tool import MasteryAssessTool, MasteryBuildTool

EXPLANATION = "The stack bump adds headroom but hides the real cause."
CLARIFICATION = "The sentinel reports corruption without preventing writes."
REFERENCE_V1 = "Core reference: headroom now, cause still unknown, keep detection on."
REFERENCE_V2 = REFERENCE_V1 + " Also discuss sentinel timing and hardware guards."
BAD_REFERENCE = "The sensor produced a 96-byte reading that corruption may explain."
TUTOR_REFERENCE = "96 means 96 unused stack bytes; headroom now, cause still unknown."


@pytest.fixture
def path_id(tmp_path, monkeypatch):
    def _init(self, root_arg=None):
        self._root = tmp_path / "learning"
        self._root.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(LearningStore, "__init__", _init)
    return "frozen_path"


@pytest.fixture
def scripted(monkeypatch):
    """Inject a judge that returns scripted verdicts and records each item."""
    from deeptutor.learning.service import LearningService

    state = {"items": [], "verdicts": []}

    async def judge(_config, items):
        state["items"].extend(dict(item) for item in items)
        verdict = state["verdicts"].pop(0)
        return {item["question_id"]: verdict for item in items}

    original = LearningService.assess_qualitative_semantic

    async def wrapped(self, *args, **kwargs):
        if kwargs.get("_assessment_judge") is None:
            kwargs["_assessment_judge"] = judge
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(LearningService, "assess_qualitative_semantic", wrapped)
    return state


async def _build(path_id):
    await MasteryBuildTool().execute(
        _mastery_path_id=path_id,
        _mastery_session_mode="outline",
        path_name="Stacks",
        modules=[
            {
                "name": "Stack sizing",
                "objective": "Explain stack sizing trade-offs",
                "knowledge_points": [{"name": "Headroom versus diagnosis", "type": "concept"}],
            }
        ],
    )
    return f"{path_id}_m0_kp0"


async def _assess(path_id, kp, message, *, session="s1", turn, reference_answer=None):
    call = {
        "_mastery_path_id": path_id,
        "_mastery_session_mode": STUDY,
        "_session_id": session,
        "_turn_id": turn,
        "knowledge_point_id": kp,
        "_learner_message": message,
    }
    if reference_answer is not None:
        call["reference_answer"] = reference_answer
    result = await MasteryAssessTool().execute(**call)
    assert result.success, result.content
    import json

    return json.loads(result.content)


@pytest.mark.asyncio
async def test_retry_after_partial_uses_the_first_reference(path_id, scripted):
    kp = await _build(path_id)
    scripted["verdicts"] = [
        semantic_assessment.Verdict(
            result="partial",
            confidence=0.9,
            feedback="Missing the detection point.",
            reference_answer=REFERENCE_V1,
        ),
        semantic_assessment.Verdict(
            result="correct",
            confidence=0.95,
            feedback="Complete explanation.",
            reference_answer=REFERENCE_V2,
        ),
    ]

    first = await _assess(path_id, kp, EXPLANATION, turn="t1")
    assert first["result"] == "partial" and first["final"] is True
    assert scripted["items"][0]["frozen_reference_answer"] == ""

    second = await _assess(path_id, kp, CLARIFICATION, turn="t2")
    assert second["result"] == "correct" and second["final"] is True
    assert scripted["items"][1]["frozen_reference_answer"] == REFERENCE_V1
    assert second["reference_answer"] == REFERENCE_V1

    evidence = LearningStore().load(path_id).learning_evidence
    assert evidence[-1].reference_answer == REFERENCE_V1
    assert EXPLANATION in evidence[-1].learner_answer
    assert CLARIFICATION in evidence[-1].learner_answer


@pytest.mark.asyncio
async def test_ungraded_first_attempt_freezes_reference_for_clarification(path_id, scripted):
    kp = await _build(path_id)
    scripted["verdicts"] = [
        semantic_assessment.Verdict(
            result="ungraded",
            confidence=0.4,
            feedback="Say how detection helps.",
            reference_answer=REFERENCE_V1,
        ),
        semantic_assessment.Verdict(
            result="correct",
            confidence=0.95,
            feedback="Complete explanation.",
            reference_answer=REFERENCE_V2,
        ),
    ]

    first = await _assess(path_id, kp, EXPLANATION, turn="t1")
    assert first["needs_clarification"] is True and first["final"] is False

    second = await _assess(path_id, kp, CLARIFICATION, turn="t2")
    assert second["result"] == "correct" and second["final"] is True
    assert scripted["items"][1]["frozen_reference_answer"] == REFERENCE_V1
    assert second["reference_answer"] == REFERENCE_V1


@pytest.mark.asyncio
async def test_partial_evidence_freezes_target_in_a_new_session(path_id, scripted):
    kp = await _build(path_id)
    scripted["verdicts"] = [
        semantic_assessment.Verdict(
            result="partial",
            confidence=0.9,
            feedback="Missing the detection point.",
            reference_answer=REFERENCE_V1,
        ),
        semantic_assessment.Verdict(
            result="correct",
            confidence=0.95,
            feedback="Complete explanation.",
            reference_answer=REFERENCE_V2,
        ),
    ]

    await _assess(path_id, kp, EXPLANATION, session="s1", turn="t1")
    second = await _assess(path_id, kp, CLARIFICATION, session="s2", turn="t2")

    assert second["result"] == "correct" and second["final"] is True
    assert scripted["items"][1]["frozen_reference_answer"] == REFERENCE_V1
    assert second["reference_answer"] == REFERENCE_V1


def test_prompt_items_carry_the_frozen_reference_only_when_present():
    from deeptutor.capabilities.mastery.pydantic_runtime.assessor import _prompt_items

    base = {"question_id": "q1", "answer": "because reasons", "assessment_type": "qualitative"}
    shaped = _prompt_items([dict(base), {**base, "frozen_reference_answer": REFERENCE_V1}])

    assert "frozen_reference_answer" not in shaped[0]
    assert shaped[1]["frozen_reference_answer"] == REFERENCE_V1


@pytest.mark.asyncio
async def test_tutor_reference_overrides_assessor_invented_target(path_id, scripted):
    kp = await _build(path_id)
    scripted["verdicts"] = [
        semantic_assessment.Verdict(
            result="partial",
            confidence=0.9,
            feedback="Missing the detection point.",
            reference_answer=BAD_REFERENCE,
        ),
        semantic_assessment.Verdict(
            result="correct",
            confidence=0.95,
            feedback="Complete explanation.",
            reference_answer=REFERENCE_V2,
        ),
    ]

    first = await _assess(path_id, kp, EXPLANATION, turn="t1")
    assert first["result"] == "partial" and first["final"] is True
    assert first["reference_answer"] == BAD_REFERENCE

    second = await _assess(
        path_id, kp, CLARIFICATION, turn="t2", reference_answer=TUTOR_REFERENCE
    )
    assert second["result"] == "correct" and second["final"] is True
    assert scripted["items"][1]["frozen_reference_answer"] == TUTOR_REFERENCE
    assert scripted["items"][1]["expected_answer"] == TUTOR_REFERENCE
    assert second["reference_answer"] == TUTOR_REFERENCE

    evidence = LearningStore().load(path_id).learning_evidence
    assert evidence[-1].reference_answer == TUTOR_REFERENCE


def test_grade_receipt_and_turn_context_are_typed():
    receipt = semantic_assessment.Verdict(
        result="correct", confidence=0.95, feedback="Done.", reference_answer=REFERENCE_V1
    ).receipt()
    assert receipt["result"] == "correct" and receipt["final"] is True
    assert receipt["reference_answer"] == REFERENCE_V1
    context = semantic_assessment.MasteryTurnContext.from_call(
        {"session_id": "s1", "turn_id": "t1"}, question="Why?", reference_answer="Ref."
    )
    assert context.session_id == "s1" and context.turn_id == "t1"
    assert context.question == "Why?" and context.reference_answer == "Ref."


def test_assess_tool_definition_asks_tutor_for_the_reference():
    definition = MasteryAssessTool().get_definition()
    params = {param.name: param for param in definition.parameters}
    assert "reference_answer" in params
    assert "lesson" in params["reference_answer"].description
    assert "cannot see" in definition.description
