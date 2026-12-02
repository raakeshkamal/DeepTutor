"""Judge quiz source support with one decision-model question.

The old guard asked a chat model to copy source quotes, then checked each quote
word for word. This module replaces both steps with one yes/no probability
question to a decision model. The learning engine still owns the answer key,
the evidence checks, and the question fingerprint. The decision model only
answers whether the pages state the fact the key claims.

One question, one number, one threshold. There is no rubric, no expected
value, and no second confidence gate: an indifferent answer cannot slip
through on a mid-scale average.

Every failure refuses the quiz. A refusal, a missing answer, an unexpected
answer type, an unrenderable page, or a transport error all produce
``SupportVerdict(accepted=False)``.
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
SUPPORT_ACCEPT_PROBABILITY = _DECISION.accept_probability
SETTINGS_FILENAME = _DECISION.settings_filename
MAX_SOURCE_PAGES = _DECISION.max_source_pages

DEFAULT_SETTINGS: dict[str, Any] = {
    "decision_model": _DECISION.model,
    "accept_probability": _DECISION.accept_probability,
    "timeout_seconds": _DECISION.timeout_seconds,
}

_SUPPORT_INSTRUCTIONS = (
    "The state holds a quiz question, its private answer key, and the source pages the "
    "question was drawn from. Decide whether the source pages state the underlying fact "
    "that the answer key claims. Judge meaning, not wording: a key that fairly restates "
    "the pages is supported. A question that asks the learner to answer in their own words "
    "is supported when the pages state the fact the key encodes. Do not count a claim that "
    "appears only in the question text. Answer true only when the pages support both the "
    "question and this exact key."
)
_SUPPORT_CRITERIA = {
    "true": (
        "The pages state the fact the question asks about and the private answer key is a "
        "fair restatement of that fact."
    ),
    "false": (
        "The pages contradict the key, never state the asked fact, or state it only inside "
        "the question text rather than in the source material."
    ),
}


@dataclass(frozen=True)
class SourceSupportSettings:
    decision_model: str
    accept_probability: float
    timeout_seconds: float


@dataclass(frozen=True)
class SupportVerdict:
    accepted: bool
    probability: float
    reason: str


def default_settings() -> SourceSupportSettings:
    """The seeded settings, used when the settings file is absent or broken."""
    return SourceSupportSettings(
        decision_model=str(DEFAULT_SETTINGS["decision_model"]),
        accept_probability=float(DEFAULT_SETTINGS["accept_probability"]),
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
        accept_probability=_number("accept_probability", 0.0, 1.0, base.accept_probability),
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
    """One yes/no probability question for one quiz."""
    return {
        "supported": {
            "type": "noul",
            "instructions": _SUPPORT_INSTRUCTIONS,
            "criteria": dict(_SUPPORT_CRITERIA),
        }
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
        option_bodies = _option_bodies(question)
        if option_bodies:
            state.append(
                option_bodies.replace(
                    "ANSWER OPTIONS (private)", f"ANSWER OPTIONS {index} (private)"
                )
            )
    for index, (page, url) in enumerate(zip(pages, image_urls), 1):
        ref = page.get("ref") or {}
        state.append(f"SOURCE PAGE {index} of {len(pages)} - {_page_label(ref)}")
        state.append({"type": "image_url", "image_url": {"url": url}})
        state.append(f"SOURCE PAGE {index} TEXT\n{page.get('text') or page.get('quote') or ''}")
    return state


def batch_decision_questions(count: int) -> dict[str, dict[str, Any]]:
    """One yes/no probability question per quiz question."""
    out: dict[str, dict[str, Any]] = {}
    for index in range(count):
        out[f"supported_{index}"] = {
            "type": "noul",
            "instructions": (
                f"Answer for quiz question {index + 1} of {count}, using its own private "
                "answer key and the source pages in the state. " + _SUPPORT_INSTRUCTIONS
            ),
            "criteria": dict(_SUPPORT_CRITERIA),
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


def _refused(reason: str, probability: float = 0.0) -> SupportVerdict:
    return SupportVerdict(accepted=False, probability=probability, reason=reason)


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
    key: str,
    settings: SourceSupportSettings,
) -> SupportVerdict:
    """Refuse closed on every shape the provider can return.

    The ``noul`` answer is the probability that the pages state the fact the
    private key claims. Acceptance is that one number against one threshold.
    """
    answer = answers.get(key)
    if answer is None:
        return _refused("The decision model did not answer the support question.")
    if _field(answer, "type") != "noul":
        return _refused("The decision model refused the support question.")
    probability = _number(_field(answer, "probability"))
    if probability is None:
        # Providers differ on the field name for this one number.
        probability = _number(_field(answer, "noul"))
    if probability is None:
        return _refused("The decision model returned no support probability.")
    if probability < settings.accept_probability:
        # Name both numbers. A refusal with no figures is unreadable in a log.
        return _refused(
            "The source pages do not state the fact this question and answer key "
            f"claim ({probability:.2f} below the {settings.accept_probability:.2f} bar).",
            probability,
        )
    return SupportVerdict(
        accepted=True,
        probability=probability,
        reason=(
            f"Support probability {probability:.2f} meets the "
            f"{settings.accept_probability:.2f} bar."
        ),
    )


def _verdict(response: Any, settings: SourceSupportSettings) -> SupportVerdict:
    return _verdict_for(_answers(response), "supported", settings)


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
        question["question_id"]: _verdict_for(answers, f"supported_{index}", active)
        for index, question in enumerate(questions)
    }
