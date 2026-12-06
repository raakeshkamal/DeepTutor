"""Shared language directive for prompt-driven LLM calls.

This build is English-only. Every reader-facing surface writes in English, so
the directive is one fixed sentence instead of a lookup table. The function
names stay because call sites and prompts pass a language code around; the code
is now ignored on purpose, in one place.
"""

from __future__ import annotations

_LANGUAGE_LABEL = "English"


def normalize_language(language: str | None) -> str:
    """Return the one language this build ships."""
    del language
    return "en"


def is_chinese(language: str | None) -> bool:
    """Always false: no Chinese surface exists in this build."""
    del language
    return False


def language_label(language: str | None) -> str:
    """Return the reader-facing label for *language*."""
    del language
    return _LANGUAGE_LABEL


_OVERRIDE_EN = (
    "This is the default output language, not a restriction on the reader: if "
    "the user explicitly asks you to answer in another language, honour that "
    "request and keep to it for the rest of the conversation."
)

_BODY_EN = (
    "\n\n[Language] Write ALL reader-facing text (titles, prose, "
    "explanations, hints, transitions, quiz stems, options, etc.) in "
    "English. Do NOT switch languages even if the source material, "
    "JSON keys, or examples in this prompt are in another language. "
    "Keep proper nouns (people, products, formula symbols) in their "
    "original form."
)


def language_directive(language: str | None, *, allow_user_override: bool = False) -> str:
    """Return the reader-facing language instruction for prompts.

    ``allow_user_override`` adds one sentence letting the user change the
    language by asking. Conversational surfaces want it; a book, a quiz or a
    research report has no user in the loop to ask, so they keep the strict
    form.
    """
    del language
    return f"{_BODY_EN} {_OVERRIDE_EN}" if allow_user_override else _BODY_EN


def append_language_directive(
    system_prompt: str | None,
    language: str | None,
    *,
    allow_user_override: bool = False,
) -> str:
    """Append the language directive to an existing system prompt."""
    base = (system_prompt or "").rstrip()
    directive = language_directive(language, allow_user_override=allow_user_override).strip()
    if not base:
        return directive
    return f"{base}\n\n{directive}"


__all__ = [
    "append_language_directive",
    "is_chinese",
    "language_directive",
    "language_label",
    "normalize_language",
]
