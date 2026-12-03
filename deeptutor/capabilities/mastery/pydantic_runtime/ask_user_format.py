"""Render the ``ask_user`` tool's payload and the learner's reply.

These four functions used to live in the deleted agent-loop host. The tutor
imports them directly now, so the loop package is gone and this is the only
copy.
"""

from __future__ import annotations

from typing import Any

from deeptutor.services.prompt.lookup import prompt_text as _prompt_text


def normalise_user_reply(raw: Any) -> tuple[str, list[dict[str, str]] | None]:
    """Split a learner reply into free text and any structured answers."""
    if isinstance(raw, str):
        return raw, None
    if isinstance(raw, dict):
        text = str(raw.get("text") or "")
        answers_raw = raw.get("answers")
        if isinstance(answers_raw, list) and answers_raw:
            answers: list[dict[str, str]] = []
            for entry in answers_raw:
                if not isinstance(entry, dict):
                    continue
                qid = str(entry.get("questionId") or entry.get("id") or "").strip()
                if qid:
                    answers.append({"questionId": qid, "text": str(entry.get("text") or "")})
            return text, answers or None
        return text, None
    return str(raw or ""), None


def format_user_reply_body(
    text: str,
    answers: list[dict[str, str]] | None,
    ask_user_payload: dict[str, Any],
    *,
    prompts: dict[str, Any] | None = None,
) -> str:
    """Render the learner's reply as one prompt block."""
    prompt_map = prompts or {}
    empty = _prompt_text(prompt_map, ("empty", "empty_reply"), "(empty reply)")
    skipped = _prompt_text(prompt_map, ("empty", "skipped_reply"), "(skipped)")
    question_fallback = _prompt_text(prompt_map, ("empty", "question_fallback"), "(question)")
    user_answered = _prompt_text(prompt_map, ("empty", "user_answered"), "User answered:")
    if answers:
        prompts_by_id: dict[str, str] = {}
        for q in ask_user_payload.get("questions") or []:
            if isinstance(q, dict):
                qid = str(q.get("id") or "")
                prompts_by_id[qid] = str(q.get("prompt") or qid)
        lines = [user_answered]
        for entry in answers:
            qid = entry.get("questionId", "")
            prompt = prompts_by_id.get(qid) or qid or question_fallback
            value = (entry.get("text") or "").strip() or skipped
            lines.append(f"- {prompt}\n  -> {value}")
        return "\n".join(lines)
    flat = (text or "").strip() or empty
    return f"{user_answered} {flat}"


def format_ask_user_prompt(ask_user_payload: dict[str, Any]) -> str:
    """Render the ask_user payload as a prompt event-stream clients can show."""
    intro = str(ask_user_payload.get("intro") or "").strip()
    lines: list[str] = []
    for index, question in enumerate(ask_user_payload.get("questions") or [], 1):
        if not isinstance(question, dict):
            continue
        header = str(question.get("header") or "").strip()
        prompt = str(question.get("prompt") or "").strip()
        lines.append(f"{index}. {header + ': ' if header else ''}{prompt}")
    body = "\n".join(lines)
    if intro and body:
        return f"{intro}\n\n{body}"
    return body or intro or _flatten_ask_user_summary(ask_user_payload)


def _flatten_ask_user_summary(ask_user_payload: dict[str, Any]) -> str:
    questions = ask_user_payload.get("questions") or []
    if isinstance(questions, list) and questions:
        prompts = [str(q.get("prompt") or "") for q in questions if isinstance(q, dict)]
        prompts = [p for p in prompts if p]
        if prompts:
            return " | ".join(prompts)
    return str(ask_user_payload.get("question") or "")


__all__ = [
    "format_ask_user_prompt",
    "format_user_reply_body",
    "normalise_user_reply",
]
