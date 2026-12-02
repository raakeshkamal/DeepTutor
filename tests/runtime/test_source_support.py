"""Option A source-support guard. Every test uses a fake decision transport."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from deeptutor.learning import source_support
from deeptutor.learning.semantic_assessment import (
    AssessmentUnavailable,
    bind_questions,
    validate_question,
)
from deeptutor.learning.source_support import (
    SourceSupportSettings,
    default_settings,
    judge_source_support,
    judge_source_support_batch,
)


@pytest.fixture(autouse=True)
def _openrouter_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only-key")


def _pages(count: int = 2) -> list[dict]:
    return [
        {
            "index": index,
            "ref": {
                "kb_ref": "kb-rust",
                "document_key": "rust.pdf",
                "page_index": index,
                "source_digest": f"digest-{index}",
            },
            "text": f"Source page {index} states the underlying fact.",
            "quote": "",
            "supports": "",
        }
        for index in range(count)
    ]


def _question() -> dict:
    return {
        "question_id": "q1",
        "prompt": "Explain the fact in your own words.",
        "question_type": "qualitative",
        "expected_answer": "The fact is stated on the page.",
        "accepted_answers": ["A fair restatement"],
        "explanation": "",
        "visual_context": {},
        "options": {},
    }


def _score(value: float, confidence: float = 0.9, kind: str = "score"):
    return SimpleNamespace(
        type=kind, score=value, confidence=confidence, probabilities={str(int(value)): 1.0}
    )


def _choice(value: str = "adapted"):
    return SimpleNamespace(
        type="choice", choice=value, confidence=0.9, probabilities={value: 1.0}
    )


class FakeTransport:
    def __init__(self, answers: dict | None = None, error: Exception | None = None):
        self.answers = answers or {}
        self.error = error
        self.calls: list[dict] = []

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(answers=self.answers)


def _judge(
    answers: dict | None = None,
    *,
    error: Exception | None = None,
    settings: SourceSupportSettings | None = None,
    page_count: int = 2,
):
    pages = _pages(page_count)
    urls = [f"data:image/png;base64,AA{index}" for index in range(page_count)]
    transport = FakeTransport(answers=answers, error=error)
    verdict = asyncio.run(
        judge_source_support(
            question=_question(),
            pages=pages,
            settings=settings or default_settings(),
            transport=transport,
            image_urls=urls,
        )
    )
    return verdict, transport


def test_paraphrased_restatement_is_accepted():
    verdict, _ = _judge({"key_supported": _score(3.0), "provenance": _choice("adapted")})
    assert verdict.accepted is True
    assert verdict.score == 3.0
    assert verdict.provenance == "adapted"


def test_absent_fact_is_refused():
    verdict, _ = _judge({"key_supported": _score(1.0), "provenance": _choice()})
    assert verdict.accepted is False


def test_contradiction_is_refused():
    verdict, _ = _judge({"key_supported": _score(0.0), "provenance": _choice()})
    assert verdict.accepted is False


def test_refusal_or_missing_answer_is_refused():
    refusal, _ = _judge({"key_supported": SimpleNamespace(type="refusal")})
    assert refusal.accepted is False
    missing, _ = _judge({})
    assert missing.accepted is False


def test_transport_error_is_refused():
    verdict, _ = _judge(error=RuntimeError("upstream unavailable"))
    assert verdict.accepted is False
    assert "RuntimeError" in verdict.reason


def test_low_confidence_is_refused_even_when_score_passes():
    verdict, _ = _judge(
        {"key_supported": _score(3.0, confidence=0.4), "provenance": _choice()}
    )
    assert verdict.accepted is False
    assert "confidence" in verdict.reason


def test_choice_quiz_sends_option_bodies_with_the_letter_key():
    """A bare letter answer key must not be the only description of the key."""
    question = dict(
        _question(),
        question_type="choice",
        expected_answer="B",
        options={
            "A": "The SDK is installed and the build produced zephyr.elf.",
            "B": "The firmware was flashed and is running on the board.",
            "C": "All available toolchains are installed.",
        },
    )
    transport = FakeTransport(
        answers={"key_supported": _score(3.0), "provenance": _choice()}
    )
    verdict = asyncio.run(
        judge_source_support(
            question=question,
            pages=_pages(2),
            settings=default_settings(),
            transport=transport,
            image_urls=["data:image/png;base64,AA0", "data:image/png;base64,AA1"],
        )
    )
    assert verdict.accepted is True
    state = transport.calls[0]["state"]
    options_text = next(part for part in state if isinstance(part, str) and part.startswith("ANSWER OPTIONS"))
    assert "B: The firmware was flashed and is running on the board." in options_text
    assert "A: The SDK is installed" in options_text
    assert "ANSWER KEY (private)\nB" in state
    # Option bodies are text, never nested image parts. The provider rejects those.
    assert len([part for part in state if isinstance(part, dict)]) == 2


def test_qualitative_quiz_has_no_options_text():
    _, transport = _judge({"key_supported": _score(3.0), "provenance": _choice()})
    state = transport.calls[0]["state"]
    assert not any(
        isinstance(part, str) and "ANSWER OPTIONS" in part for part in state
    )
    assert len(state) == 3 + 3 * 2  # three text items, then label/image/text per page


def test_request_shape_has_one_top_level_image_per_page():
    _, transport = _judge(
        {"key_supported": _score(3.0), "provenance": _choice()}, page_count=3
    )
    assert len(transport.calls) == 1
    state = transport.calls[0]["state"]
    images = [part for part in state if isinstance(part, dict)]
    assert len(images) == 3
    assert [part["image_url"]["url"] for part in images] == [
        "data:image/png;base64,AA0",
        "data:image/png;base64,AA1",
        "data:image/png;base64,AA2",
    ]
    assert all(part["type"] == "image_url" for part in images)
    assert all(isinstance(part, str) for part in state if not isinstance(part, dict))
    assert "image_url" not in json.dumps(transport.calls[0]["questions"])
    assert transport.calls[0]["model"] == "openrouter/google/gemini-decision-1"


def test_assessment_contract_keeps_citations_and_provenance(monkeypatch):
    import deeptutor.learning.lesson_evidence as lesson_evidence
    from deeptutor.learning.service import _question_source_pages

    monkeypatch.setattr(lesson_evidence, "validate_evidence", lambda *a, **k: None)
    monkeypatch.setattr(
        source_support,
        "_render_page_images",
        lambda pages: [f"data:image/png;base64,AA{index}" for index in range(len(pages))],
    )

    async def fake_call(**kwargs):
        return SimpleNamespace(
            answers={"key_supported": _score(3.0), "provenance": _choice("original")}
        )

    monkeypatch.setattr(source_support, "_call_decision_model", fake_call)

    class FakeStore:
        def list_interactions(self, path_id):
            return []

    class FakeProgress:
        book_id = "book-1"
        current_stage = "learn"

        def __init__(self, evidence):
            self.lesson_evidence = {"kp-1": evidence}

    evidence = {"sources": _pages(2), "status": "ready"}
    store = FakeStore()
    progress = FakeProgress(evidence)
    question = SimpleNamespace(
        question_id="q1",
        knowledge_point_id="kp-1",
        module_id="m1",
        prompt="Explain the fact in your own words.",
        question_type="qualitative",
        expected_answer="The fact is stated on the page.",
        explanation="",
        accepted_answers=["A fair restatement"],
        visual_context={},
        choice_map={},
        source_evidence=None,
    )

    asyncio.run(bind_questions(store, progress, [question]))

    contract = question.source_evidence["assessment_contract"]
    assert contract["fingerprint"]
    assert contract["citations"] == [{"index": 0}, {"index": 1}]
    assert contract["provenance"] == "original"
    validate_question(store, progress, question)
    assert len(_question_source_pages(question)) == 2


def test_threshold_boundaries():
    refused, _ = _judge({"key_supported": _score(1.99), "provenance": _choice()})
    accepted, _ = _judge({"key_supported": _score(2.0), "provenance": _choice()})
    assert refused.accepted is False
    assert accepted.accepted is True


def test_batch_sends_one_request_for_the_whole_group():
    questions = [dict(_question(), question_id=f"q{index}") for index in range(3)]
    pages = _pages(2)
    urls = [f"data:image/png;base64,AA{index}" for index in range(2)]
    transport = FakeTransport(
        answers={
            "key_supported_0": _score(3.0),
            "provenance_0": _choice("original"),
            "key_supported_1": _score(1.0),
            "provenance_1": _choice(),
            "key_supported_2": _score(4.0),
            "provenance_2": _choice("adapted"),
        }
    )
    verdicts = asyncio.run(
        judge_source_support_batch(
            questions=questions,
            pages=pages,
            settings=default_settings(),
            transport=transport,
            image_urls=urls,
        )
    )
    assert len(transport.calls) == 1
    assert set(verdicts) == {"q0", "q1", "q2"}
    assert verdicts["q0"].accepted is True
    assert verdicts["q0"].provenance == "original"
    assert verdicts["q1"].accepted is False
    assert verdicts["q2"].accepted is True
    state = transport.calls[0]["state"]
    assert len([part for part in state if isinstance(part, dict)]) == 2
    assert len(transport.calls[0]["questions"]) == 6


def test_bind_questions_uses_one_request_for_a_group(monkeypatch):
    import deeptutor.learning.lesson_evidence as lesson_evidence

    monkeypatch.setattr(lesson_evidence, "validate_evidence", lambda *a, **k: None)
    monkeypatch.setattr(
        source_support,
        "_render_page_images",
        lambda pages: [f"data:image/png;base64,AA{index}" for index in range(len(pages))],
    )

    async def fake_call(**kwargs):
        answers = {}
        for index in range(3):
            answers[f"key_supported_{index}"] = _score(3.0)
            answers[f"provenance_{index}"] = _choice()
        return SimpleNamespace(answers=answers)

    calls = []

    async def counted(**kwargs):
        calls.append(kwargs)
        return await fake_call(**kwargs)

    monkeypatch.setattr(source_support, "_call_decision_model", counted)

    class FakeStore:
        def list_interactions(self, path_id):
            return []

    class FakeProgress:
        book_id = "book-1"
        current_stage = "learn"

        def __init__(self, evidence):
            self.lesson_evidence = {"kp-1": evidence}

    def _leaf(index):
        return SimpleNamespace(
            question_id=f"q{index}",
            knowledge_point_id="kp-1",
            module_id="m1",
            prompt=f"Question {index}",
            question_type="qualitative",
            expected_answer=f"Answer {index}",
            explanation="",
            accepted_answers=[],
            visual_context={},
            choice_map={},
            source_evidence=None,
        )

    leaves = [_leaf(index) for index in range(3)]
    progress = FakeProgress({"sources": _pages(2), "status": "ready"})
    asyncio.run(bind_questions(FakeStore(), progress, leaves))
    assert len(calls) == 1
    for leaf in leaves:
        assert leaf.source_evidence["assessment_contract"]["citations"] == [
            {"index": 0},
            {"index": 1},
        ]


def test_refusal_raises_out_of_bind_questions(monkeypatch):
    import deeptutor.learning.lesson_evidence as lesson_evidence

    monkeypatch.setattr(lesson_evidence, "validate_evidence", lambda *a, **k: None)
    monkeypatch.setattr(
        source_support,
        "_render_page_images",
        lambda pages: [f"data:image/png;base64,AA{index}" for index in range(len(pages))],
    )

    async def fake_call(**kwargs):
        return SimpleNamespace(answers={"key_supported": SimpleNamespace(type="refusal")})

    monkeypatch.setattr(source_support, "_call_decision_model", fake_call)

    class FakeStore:
        def list_interactions(self, path_id):
            return []

    class FakeProgress:
        book_id = "book-1"
        current_stage = "learn"

        def __init__(self, evidence):
            self.lesson_evidence = {"kp-1": evidence}

    question = SimpleNamespace(
        question_id="q1",
        knowledge_point_id="kp-1",
        module_id="m1",
        prompt="Explain the fact in your own words.",
        question_type="qualitative",
        expected_answer="The fact is stated on the page.",
        explanation="",
        accepted_answers=[],
        visual_context={},
        choice_map={},
        source_evidence=None,
    )
    progress = FakeProgress({"sources": _pages(2), "status": "ready"})

    with pytest.raises(AssessmentUnavailable):
        asyncio.run(bind_questions(FakeStore(), progress, [question]))
    assert "assessment_contract" not in question.source_evidence
