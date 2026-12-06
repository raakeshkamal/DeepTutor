"""Mastery Path LLM prompt templates.

The prompt text lives in ``deeptutor/learning/prompts/en.yaml``. The
module-level constants remain for older tests and imports.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from deeptutor.services.config import parse_language
from deeptutor.services.prompt.language import append_language_directive

_PROMPT_DIR = Path(__file__).with_name("prompts")


def _get_nested(data: dict[str, Any], path: str, default: str = "") -> str:
    value: Any = data
    for part in path.split("."):
        if not isinstance(value, dict):
            return default
        value = value.get(part)
    return value if isinstance(value, str) else default


@lru_cache(maxsize=1)
def get_learning_prompts(language: str = "en") -> dict[str, Any]:
    """Load the Mastery Path LLM prompts.

    One prompt pack ships. *language* is accepted so call sites do not change,
    and it is ignored: the answer language comes from the directive, not from a
    second translation of the same file.
    """
    del language
    path = _PROMPT_DIR / "en.yaml"
    if path.exists():
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {}


def prompt_text(language: str, path: str, default: str = "") -> str:
    return _get_nested(get_learning_prompts(language), path, default)


def notebook_generation_prompts(language: str, records_json: str) -> tuple[str, str]:
    prompts = get_learning_prompts(language)
    system_prompt = _get_nested(prompts, "notebook.system", NOTEBOOK_SYSTEM)
    user_template = _get_nested(prompts, "notebook.user", NOTEBOOK_USER)
    system_prompt = append_language_directive(system_prompt, language)
    return system_prompt, user_template.format(records_json=records_json)


#: What a regeneration says when the learner asked for specific documents to
#: be included. Kept beside the templates rather than inside them because an
#: ordinary first draft must not carry an empty header for it.
_MUST_COVER_HEADER = (
    "The previous route left these documents out. This one must give every "
    "single one of them a place:"
)


def _must_cover_block(must_cover: list[str]) -> str:
    if not must_cover:
        return ""
    header = _MUST_COVER_HEADER
    listed = "\n".join(f"- {name}" for name in must_cover[:40])
    return f"\n{header}\n{listed}\n"


def topic_generation_prompts(
    language: str,
    *,
    name: str,
    goal: str,
    sources_json: str,
    module_limit: int = 8,
    must_cover: list[str] | None = None,
) -> tuple[str, str]:
    prompts = get_learning_prompts(language)
    system_prompt = _get_nested(
        prompts,
        "topic.system",
        "You design coherent mastery-learning routes and return JSON only.",
    )
    user_template = _get_nested(
        prompts,
        "topic.user",
        "Design a route for {name}: {goal}. Sources: {sources_json}",
    )
    system_prompt = append_language_directive(system_prompt, language)
    # The cap travels in the prompt as well as being enforced after the fact:
    # a model told "3-8 modules" will not offer fourteen, so raising the
    # server-side limit alone would change nothing.
    system_prompt = system_prompt.replace("{module_limit}", str(max(3, int(module_limit or 8))))
    return system_prompt, user_template.format(
        name=name,
        goal=goal,
        sources_json=sources_json,
        must_cover_block=_must_cover_block(must_cover or []),
    )


def default_module_name(language: str, index: int) -> str:
    template = prompt_text(language, "notebook.default_module_name", "Module {index}")
    return template.format(index=index)


DIAGNOSTIC_SYSTEM = prompt_text("en", "diagnostic.system")
DIAGNOSTIC_USER = prompt_text("en", "diagnostic.user")
EXPLAIN_SYSTEM = prompt_text("en", "explain.system")
EXPLAIN_USER = prompt_text("en", "explain.user")
FEYNMAN_SYSTEM = prompt_text("en", "feynman.system")
FEYNMAN_USER = prompt_text("en", "feynman.user")
PRACTICE_SYSTEM = prompt_text("en", "practice.system")
PRACTICE_USER = prompt_text("en", "practice.user")
ERROR_DIAGNOSIS_SYSTEM = prompt_text("en", "error_diagnosis.system")
ERROR_DIAGNOSIS_USER = prompt_text("en", "error_diagnosis.user")
REVIEW_SYSTEM = prompt_text("en", "review.system")
REVIEW_USER = prompt_text("en", "review.user")
NOTEBOOK_SYSTEM = prompt_text("en", "notebook.system")
NOTEBOOK_USER = prompt_text("en", "notebook.user")


__all__ = [
    "DIAGNOSTIC_SYSTEM",
    "DIAGNOSTIC_USER",
    "ERROR_DIAGNOSIS_SYSTEM",
    "ERROR_DIAGNOSIS_USER",
    "EXPLAIN_SYSTEM",
    "EXPLAIN_USER",
    "FEYNMAN_SYSTEM",
    "FEYNMAN_USER",
    "NOTEBOOK_SYSTEM",
    "NOTEBOOK_USER",
    "PRACTICE_SYSTEM",
    "PRACTICE_USER",
    "REVIEW_SYSTEM",
    "REVIEW_USER",
    "default_module_name",
    "get_learning_prompts",
    "notebook_generation_prompts",
    "prompt_text",
    "topic_generation_prompts",
]
