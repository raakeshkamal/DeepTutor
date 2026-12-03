"""The PydanticAI assessor is the one grading path used by mastery tools."""

from __future__ import annotations

import inspect

from deeptutor.learning import semantic_assessment
from deeptutor.learning.service import LearningService


def test_legacy_json_judge_is_removed() -> None:
    assert not hasattr(semantic_assessment, "judge_answers")
    assert not hasattr(semantic_assessment, "_request")


def test_service_requires_the_pydanticai_assessor() -> None:
    source = inspect.getsource(LearningService.assess_qualitative_semantic)
    assert "_assessment_judge" in source
    assert "semantic.judge_answers" not in source
