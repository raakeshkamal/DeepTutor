"""Reading source-preparation JSON from reasoning-model replies (#2367)."""

from __future__ import annotations

import asyncio

import pytest

from deeptutor.learning import lesson_evidence as lessons
from deeptutor.learning.lesson_evidence import LessonUnavailable, _json_response
from deeptutor.services.llm.config import LLMConfig
from deeptutor.services.llm.reasoning_params import RETRY_REASONING_EFFORT

PAYLOAD = {"queries": ["membrane lipid bilayer"]}


@pytest.mark.parametrize(
    "reply",
    [
        '{"queries": ["membrane lipid bilayer"]}',
        '<think>Draft: {"queries": ["draft"]}</think>\n{"queries": ["membrane lipid bilayer"]}',
        '<THINKING>\nI could return {"queries": []}.\n</THINKING>{"queries": ["membrane lipid bilayer"]}',
        'Here are the queries: {"queries": ["membrane lipid bilayer"]}',
        'Sources {as requested}: {"queries": ["membrane lipid bilayer"]}',
        'Sure.\n```json\n{"queries": ["membrane lipid bilayer"]}\n```\nLet me know.',
        'See [1].\n```\n{"queries": ["membrane lipid bilayer"]}\n```',
    ],
    ids=["plain", "think", "thinking", "prose", "prose-brace", "fence", "array-before-fence"],
)
def test_reads_the_object_around_reasoning_prose_and_fences(reply):
    assert _json_response(reply) == PAYLOAD


def test_nested_braces_inside_strings_survive():
    reply = 'Result: {"note": "use {braces}, \\"}\\" and ```", "n": {"m": [1, {"k": 2}]}} done.'
    assert _json_response(reply) == {
        "note": 'use {braces}, "}" and ```',
        "n": {"m": [1, {"k": 2}]},
    }


def test_a_complete_reply_keeps_tags_inside_its_strings():
    reply = '{"note": "<think>kept</think>"}'
    assert _json_response(reply) == {"note": "<think>kept</think>"}


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "I cannot help with that.",
        '{"queries": ["membrane", "lip',  # truncated by the token budget
        '{"sources": [{"id": 1}, {"id": 2}, {"id"',  # never a nested fragment
        '<think>Still reasoning, maybe {"queries": ["draft"]}',  # cut off mid-thought
    ],
    ids=["empty", "prose", "truncated", "truncated-nested", "unclosed-think"],
)
def test_invalid_replies_still_raise_lesson_unavailable(reply):
    with pytest.raises(LessonUnavailable, match="invalid source-selection response"):
        _json_response(reply)


@pytest.mark.parametrize("reply", ['[{"queries": []}]', "Here: [1, 2]", '"text"'])
def test_non_object_replies_are_rejected(reply):
    with pytest.raises(LessonUnavailable, match="not an object"):
        _json_response(reply)


def _config() -> LLMConfig:
    return LLMConfig(model="vision-test", api_key="k", binding="openai", reasoning_effort="max")
