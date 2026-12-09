"""Regression tests for the latent crash bundle (LEAR-129).

The status-tool None crash lives in deeptutor/learning/tests/test_mastery_tools.py
beside the other status tests, where the path fixture already exists.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.capabilities.mastery.pydantic_runtime import assessor as assessor_module
from deeptutor.learning.semantic_assessment import AssessmentUnavailable


class _FakeEvent:
    def __init__(self, output):
        self.result = SimpleNamespace(output=output)


class _FakeAgent:
    def __init__(self, outputs):
        self._outputs = outputs
        self.calls = 0

    @asynccontextmanager
    async def run_stream_events(self, _sent, **_kwargs):
        self.calls += 1
        output = self._outputs[self.calls - 1]

        async def stream():
            yield _FakeEvent(output)

        yield stream()


class _FakeFactory:
    outputs: list = []

    def budget(self, _role):
        return SimpleNamespace(timeout=5.0, usage_limits=None)

    def build(self, _role, **_kwargs):
        return _FakeAgent(self.outputs)


def _verdict(question_id: str, result: str):
    return assessor_module._KeyedVerdict(
        question_id=question_id, result=result, confidence=0.9, feedback="feedback"
    )


@pytest.mark.asyncio
async def test_assessor_correction_with_wrong_question_ids_refuses_cleanly(monkeypatch):
    # The correction re-run returns verdicts keyed by ids nobody asked for.
    # Without the identity guard after the correction run, the refused-item
    # scan raised an uncaught KeyError instead of AssessmentUnavailable.
    items = [
        {
            "question_id": "q1",
            "knowledge_point_id": "kp1",
            "question_type": "choice",
            "prompt": "One plus one?",
            "options": {"A": "two", "B": "three"},
            "answer": "A",
            "expected_answer": "A",
        },
        {
            "question_id": "q2",
            "knowledge_point_id": "kp2",
            "question_type": "choice",
            "prompt": "Two plus two?",
            "options": {"A": "three", "B": "four"},
            "answer": "B",
            "expected_answer": "B",
        },
    ]
    _FakeFactory.outputs = [
        assessor_module._BatchVerdicts(
            verdicts=[_verdict("q1", "ungraded"), _verdict("q2", "ungraded")]
        ),
        assessor_module._BatchVerdicts(
            verdicts=[_verdict("wrong-1", "correct"), _verdict("wrong-2", "correct")]
        ),
    ]
    monkeypatch.setattr(assessor_module, "AgentFactory", _FakeFactory)
    monkeypatch.setattr(assessor_module, "AgentRunResultEvent", _FakeEvent)

    with pytest.raises(AssessmentUnavailable):
        await assessor_module.judge_saved_answers(
            items, session_id="session-1", knowledge_bases=()
        )


def test_turn_executor_has_no_unimported_notebook_manager_call():
    # The dead notebook block called get_notebook_manager without an import.
    # The block is deleted; this guard keeps the name out of the executor.
    source = (
        Path(__file__).resolve().parents[2]
        / "deeptutor/services/session/turns/executor.py"
    ).read_text(encoding="utf-8")
    assert "get_notebook_manager" not in source
