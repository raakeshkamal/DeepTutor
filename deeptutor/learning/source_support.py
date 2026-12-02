"""Judge quiz source support with one decision-model request.

The old guard asked a chat model to copy source quotes, then checked each quote
word for word. This module replaces both steps with one score question to a
decision model. The learning engine still owns the answer key, the evidence
checks, and the question fingerprint. The decision model only returns a score.

Every failure refuses the quiz. A refusal, a missing answer, an unexpected
answer type, an unrenderable page, a transport error, or a low confidence all
produce ``SupportVerdict(accepted=False)``.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deeptutor.inference_contract import get_inference_port

# Every default is declared in inference.yaml. A missing runtime settings file
# still works, because the contract is the seed.
_DECISION = get_inference_port().contract.decision
SUPPORT_ACCEPT_THRESHOLD = _DECISION.accept_threshold
SETTINGS_FILENAME = _DECISION.settings_filename
MAX_SOURCE_PAGES = _DECISION.max_source_pages

DEFAULT_SETTINGS: dict[str, Any] = {
    "decision_model": _DECISION.model,
    "accept_threshold": _DECISION.accept_threshold,
    "min_confidence": _DECISION.min_confidence,
    "timeout_seconds": _DECISION.timeout_seconds,
}

_SCORE_INSTRUCTIONS = (
    "The state holds a quiz question, its answer key, and the source pages it was drawn from. "
    "Decide how well the source pages support this exact question together with this exact "
    "answer key. Judge meaning, not wording. A question that asks the learner to answer in "
    "their own words is supported when the source states the underlying fact the key encodes. "
    "Do not reward a claim that appears only in the question text."
)
_SCORE_CRITERIA = [
    "Contradicted, or about a different topic than the pages.",
    "The pages touch on the topic but state neither the asked fact nor the key.",
    "The pages state the asked fact, but not at the depth or wording the key needs.",
    "The pages state the asked fact and the key is a fair restatement of them.",
    "The pages state the asked fact and the key matches them closely.",
]
_PROVENANCE_INSTRUCTIONS = "How does the answer key relate to the source pages?"
_PROVENANCE_CRITERIA = {
    "original": "The key is close to the source wording.",
    "adapted": "The key is a fair restatement, not the source wording.",
}


@dataclass(frozen=True)
class SourceSupportSettings:
    decision_model: str
    accept_threshold: float
    min_confidence: float
    timeout_seconds: float


@dataclass(frozen=True)
class SupportVerdict:
    accepted: bool
    score: float
    confidence: float
    provenance: str
    reason: str


def default_settings() -> SourceSupportSettings:
    """The seeded settings, used when the settings file is absent or broken."""
    return SourceSupportSettings(
        decision_model=str(DEFAULT_SETTINGS["decision_model"]),
        accept_threshold=float(DEFAULT_SETTINGS["accept_threshold"]),
        min_confidence=float(DEFAULT_SETTINGS["min_confidence"]),
        timeout_seconds=float(DEFAULT_SETTINGS["timeout_seconds"]),
    )


def load_source_support_settings(project_root: Path | None = None) -> SourceSupportSettings:
    """Read ``data/user/settings/source_support.json`` at call time.

    A missing file is the normal state of an existing runtime home. An unknown
    key or a bad value falls back to the seeded default instead of taking
    teaching down.
    """
    from deeptutor.services.config.loader import get_runtime_settings_dir

    raw = dict(DEFAULT_SETTINGS)
    try:
        path = get_runtime_settings_dir(project_root) / SETTINGS_FILENAME
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            raw.update({key: value for key, value in data.items() if key in DEFAULT_SETTINGS})
    except (OSError, ValueError, TypeError):
        pass
    base = default_settings()

    def _number(key: str, low: float, high: float, fallback: float) -> float:
        try:
            value = float(raw[key])
        except (TypeError, ValueError):
            return fallback
        return value if math.isfinite(value) and low <= value <= high else fallback

    model = str(raw.get("decision_model") or "").strip() or base.decision_model
    return SourceSupportSettings(
        decision_model=model,
        accept_threshold=_number("accept_threshold", 0.0, 4.0, base.accept_threshold),
        min_confidence=_number("min_confidence", 0.0, 1.0, base.min_confidence),
        timeout_seconds=_number("timeout_seconds", 1.0, 120.0, base.timeout_seconds),
    )


def _api_key() -> str:
    """Resolve the OpenRouter key the same way the proxy bootstrap does."""
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    try:
        from deeptutor.services.config.loader import get_runtime_settings_dir

        catalog = json.loads(
            (get_runtime_settings_dir() / "model_catalog.json").read_text(encoding="utf-8")
        )
        connection = next(
            (row for row in catalog.get("connections", []) if row.get("id") == "conn-openrouter"),
            {},
        )
        return str(connection.get("api_key") or "").strip()
    except (OSError, ValueError, TypeError, AttributeError):
        return ""


def _page_label(ref: dict[str, Any]) -> str:
    document = str(ref.get("document_key") or "unknown document")
    page = ref.get("page_index")
    number = page + 1 if type(page) is int else "?"
    return f"{document} page {number}"


def _render_page_images(pages: list[dict[str, Any]]) -> list[str]:
    """Render the verified original pages as data URLs, in page order."""
    from deeptutor.learning.lesson_evidence import image_message
    from deeptutor.services.workspace.knowledge import learning_source_access

    if not 1 <= len(pages) <= MAX_SOURCE_PAGES:
        return []
    kb_refs = [
        str(ref.get("kb_ref"))
        for ref in (page.get("ref") or {} for page in pages)
        if ref.get("kb_ref")
    ]
    try:
        with learning_source_access(kb_refs):
            message = image_message(pages)
        urls = [
            part["image_url"]["url"]
            for part in message["content"]
            if part.get("type") == "image_url"
            and isinstance(part.get("image_url"), dict)
            and isinstance(part["image_url"].get("url"), str)
        ]
    except Exception:
        # A stale index or an invalid page ref must refuse the quiz, never leak
        # a validation error out of the mastery tool.
        return []
    return urls if len(urls) == len(pages) else []


def _option_bodies(question: dict[str, Any]) -> str:
    """Render choice option bodies so a letter answer key has meaning.

    ``question_contract`` supplies ``options`` as ``{label: body}``. A choice
    question stores only a label in ``expected_answer``, so the judge sees a
    bare letter unless the bodies are sent too. Qualitative questions have no
    options and return an empty string.
    """
    options = question.get("options")
    if isinstance(options, dict):
        pairs = [(str(label), str(body)) for label, body in options.items()]
    elif isinstance(options, (list, tuple)):
        pairs = [
            (str(item.get("label", "")), str(item.get("body", "")))
            for item in options
            if isinstance(item, dict)
        ]
    else:
        return ""
    lines = [f"{label}: {body}" for label, body in pairs if label and body]
    return "ANSWER OPTIONS (private)\n" + "\n".join(lines) if lines else ""


def build_state(
    question: dict[str, Any], pages: list[dict[str, Any]], image_urls: list[str]
) -> list[Any]:
    """Build the top-level state array.

    Text items are plain strings. Each page contributes its label, its rendered
    image, and its text, in that order. Image parts sit directly in this array.
    A nested image part inside a question returns 400 on this model.
    """
    accepted = question.get("accepted_answers") or []
    if not isinstance(accepted, (list, tuple, set)):
        accepted = [accepted]
    state: list[Any] = [
        "QUIZ QUESTION\n" + str(question.get("prompt") or ""),
        "ANSWER KEY (private)\n" + str(question.get("expected_answer") or ""),
        "ACCEPTED EQUIVALENT TERMS\n" + ", ".join(str(value) for value in accepted),
    ]
    option_bodies = _option_bodies(question)
    if option_bodies:
        state.append(option_bodies)
    for index, (page, url) in enumerate(zip(pages, image_urls), 1):
        ref = page.get("ref") or {}
        state.append(f"SOURCE PAGE {index} of {len(pages)} - {_page_label(ref)}")
        state.append({"type": "image_url", "image_url": {"url": url}})
        state.append(f"SOURCE PAGE {index} TEXT\n{page.get('text') or page.get('quote') or ''}")
    return state


def decision_questions() -> dict[str, dict[str, Any]]:
    """Both facets of one quiz go in one request."""
    return {
        "key_supported": {
            "type": "score",
            "instructions": _SCORE_INSTRUCTIONS,
            "criteria": list(_SCORE_CRITERIA),
        },
        "provenance": {
            "type": "choice",
            "instructions": _PROVENANCE_INSTRUCTIONS,
            "criteria": dict(_PROVENANCE_CRITERIA),
        },
    }


def build_batch_state(
    questions: list[dict[str, Any]], pages: list[dict[str, Any]], image_urls: list[str]
) -> list[Any]:
    """One state array for a whole quiz group.

    Every question text comes first, then the shared source pages. One request
    carries every facet, so no page image is sent twice.
    """
    state: list[Any] = []
    for index, question in enumerate(questions, 1):
        accepted = question.get("accepted_answers") or []
        if not isinstance(accepted, (list, tuple, set)):
            accepted = [accepted]
        state.append(
            f"QUIZ QUESTION {index} of {len(questions)}\n{question.get('prompt') or ''}"
        )
        state.append(
            f"ANSWER KEY {index} (private)\n{question.get('expected_answer') or ''}"
        )
        state.append(
            f"ACCEPTED EQUIVALENT TERMS {index}\n"
            + ", ".join(str(value) for value in accepted)
        )
    for index, (page, url) in enumerate(zip(pages, image_urls), 1):
        ref = page.get("ref") or {}
        state.append(f"SOURCE PAGE {index} of {len(pages)} - {_page_label(ref)}")
        state.append({"type": "image_url", "image_url": {"url": url}})
        state.append(f"SOURCE PAGE {index} TEXT\n{page.get('text') or page.get('quote') or ''}")
    return state


def batch_decision_questions(count: int) -> dict[str, dict[str, Any]]:
    """One score question and one provenance question per quiz question."""
    out: dict[str, dict[str, Any]] = {}
    for index in range(count):
        out[f"key_supported_{index}"] = {
            "type": "score",
            "instructions": (
                f"Decide for quiz question {index + 1} of {count}, using its own answer key "
                "and the source pages in the state. " + _SCORE_INSTRUCTIONS
            ),
            "criteria": list(_SCORE_CRITERIA),
        }
        out[f"provenance_{index}"] = {
            "type": "choice",
            "instructions": (
                f"For quiz question {index + 1} of {count}: " + _PROVENANCE_INSTRUCTIONS
            ),
            "criteria": dict(_PROVENANCE_CRITERIA),
        }
    return out


async def _call_decision_model(
    *,
    model: str,
    state: list[Any],
    questions: dict[str, dict[str, Any]],
    api_key: str,
    timeout: float,
) -> Any:
    """Option A: call LiteLLM in-process. No proxy and no chat completion."""
    import litellm

    return await litellm.asystemone(
        model=model,
        state=state,
        questions=questions,
        api_key=api_key,
        timeout=timeout,
    )


def _refused(reason: str, score: float = 0.0, confidence: float = 0.0) -> SupportVerdict:
    return SupportVerdict(
        accepted=False,
        score=score,
        confidence=confidence,
        provenance="adapted",
        reason=reason,
    )


def _field(answer: Any, name: str, default: Any = None) -> Any:
    if isinstance(answer, dict):
        return answer.get(name, default)
    return getattr(answer, name, default)


def _number(value: Any, default: float | None = None) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _answers(response: Any) -> dict[str, Any]:
    if isinstance(response, dict):
        answers = response.get("answers")
    else:
        answers = getattr(response, "answers", None)
    return answers if isinstance(answers, dict) else {}


def _verdict_for(
    answers: dict[str, Any],
    score_key: str,
    provenance_key: str,
    settings: SourceSupportSettings,
) -> SupportVerdict:
    """Refuse closed on every shape the provider can return."""
    score_answer = answers.get(score_key)
    if score_answer is None:
        return _refused("The decision model did not answer the support question.")
    if _field(score_answer, "type") != "score":
        return _refused("The decision model refused the support question.")
    score = _number(_field(score_answer, "score"))
    if score is None:
        return _refused("The decision model returned no support score.")
    confidence = _number(_field(score_answer, "confidence"), 0.0)
    confidence = 0.0 if confidence is None else confidence
    if confidence < settings.min_confidence:
        return _refused(
            "The decision model answer is below the confidence floor.", score, confidence
        )
    if score < settings.accept_threshold:
        return _refused(
            "The selected source does not support this exact question and answer key.",
            score,
            confidence,
        )
    provenance_answer = answers.get(provenance_key)
    original = (
        provenance_answer is not None
        and _field(provenance_answer, "type") == "choice"
        and _field(provenance_answer, "choice") == "original"
    )
    return SupportVerdict(
        accepted=True,
        score=score,
        confidence=confidence,
        provenance="original" if original else "adapted",
        reason=f"Support score {score:.2f} meets the {settings.accept_threshold:.2f} bar.",
    )


def _verdict(response: Any, settings: SourceSupportSettings) -> SupportVerdict:
    return _verdict_for(_answers(response), "key_supported", "provenance", settings)


async def judge_source_support(
    *,
    question: dict[str, Any],
    pages: list[dict[str, Any]],
    config: Any = None,
    settings: SourceSupportSettings | None = None,
    transport: Any = None,
    image_urls: list[str] | None = None,
) -> SupportVerdict:
    """One decision-model request for one quiz question.

    ``config`` keeps the call-site signature of the old guard. Option A talks to
    OpenRouter directly and does not use the chat provider config. ``transport``
    and ``image_urls`` exist so tests can run without a network or a KB.
    """
    del config
    active = settings or load_source_support_settings()
    urls = image_urls if image_urls is not None else _render_page_images(pages)
    if not urls or len(urls) != len(pages):
        return _refused("The source pages could not be rendered as images.")
    state = build_state(question, pages, urls)
    questions = decision_questions()
    api_key = _api_key()
    if not api_key:
        return _refused("OPENROUTER_API_KEY is not configured for the decision model.")
    call = transport or _call_decision_model
    try:
        response = await call(
            model=active.decision_model,
            state=state,
            questions=questions,
            api_key=api_key,
            timeout=active.timeout_seconds,
        )
    except Exception as exc:
        return _refused(f"Decision model request failed: {type(exc).__name__}.")
    return _verdict(response, active)


async def judge_source_support_batch(
    *,
    questions: list[dict[str, Any]],
    pages: list[dict[str, Any]],
    config: Any = None,
    settings: SourceSupportSettings | None = None,
    transport: Any = None,
    image_urls: list[str] | None = None,
) -> dict[str, SupportVerdict]:
    """One decision request for a whole quiz group.

    Each question gets its own score and provenance answer. The source pages
    are sent once. A failure refuses the entire group.
    """
    del config
    active = settings or load_source_support_settings()
    urls = image_urls if image_urls is not None else _render_page_images(pages)
    if not urls or len(urls) != len(pages):
        reason = "The source pages could not be rendered as images."
        return {q["question_id"]: _refused(reason) for q in questions}
    api_key = _api_key()
    if not api_key:
        reason = "OPENROUTER_API_KEY is not configured for the decision model."
        return {q["question_id"]: _refused(reason) for q in questions}
    state = build_batch_state(questions, pages, urls)
    prompt_questions = batch_decision_questions(len(questions))
    call = transport or _call_decision_model
    try:
        response = await call(
            model=active.decision_model,
            state=state,
            questions=prompt_questions,
            api_key=api_key,
            timeout=active.timeout_seconds,
        )
    except Exception as exc:
        reason = f"Decision model request failed: {type(exc).__name__}."
        return {q["question_id"]: _refused(reason) for q in questions}
    answers = _answers(response)
    return {
        question["question_id"]: _verdict_for(
            answers, f"key_supported_{index}", f"provenance_{index}", active
        )
        for index, question in enumerate(questions)
    }
