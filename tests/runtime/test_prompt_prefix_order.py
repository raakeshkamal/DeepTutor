"""Prompt prefix stability: stable head first, volatile blocks last (LEAR-112).

Repeated turns must share one long identical system-prompt prefix. The
per-turn status brief and card seed therefore ride the newest user
message instead of sitting inside the system instructions.
"""

from __future__ import annotations

from types import SimpleNamespace

from deeptutor.capabilities.mastery.pydantic_runtime.tutor import (
    _INSTRUCTIONS,
    _stable_instructions,
    _with_volatile_blocks,
)


def _context(metadata=None):
    return SimpleNamespace(
        knowledge_bases=["kb1", "kb2"],
        source_manifest="MANIFEST",
        sidebar_context="SIDEBAR",
        metadata=metadata or {},
    )


def test_stable_head_order_is_instructions_kb_manifest_summary():
    parts = _stable_instructions(_context(), "SUMMARY TEXT")
    joined = [part for part in parts if part]

    assert joined[0] == _INSTRUCTIONS
    assert joined[1].startswith("Knowledge bases attached to this lesson:")
    assert "kb1, kb2" in joined[1]
    assert joined[2] == "MANIFEST"
    assert joined[3] == "[Conversation summary]\nSUMMARY TEXT"
    assert all(
        "[Current-turn mastery_status snapshot]" not in part for part in joined
    )


def test_stable_head_is_identical_across_turns():
    first = _stable_instructions(_context(), "SUMMARY TEXT")
    second = _stable_instructions(_context(), "SUMMARY TEXT")
    assert first == second


def test_conditional_lines_stay_at_the_tail():
    parts = _stable_instructions(
        _context({"mastery_session_mode": "outline", "mastery_card_grade": {"x": 1}}),
        "",
    )
    joined = [part for part in parts if part]
    assert "outline conversation" in joined[-2]
    assert "feedback on the engine's receipt" in joined[-1]


def test_volatile_blocks_append_to_string_prompt():
    prompt = _with_volatile_blocks("learner text", "BRIEF", "SEED")
    assert prompt == "learner text\n\nBRIEF\n\nSEED"


def test_volatile_blocks_append_after_attachments():
    prompt = _with_volatile_blocks(["learner text", "ATTACHMENT"], "BRIEF", "")
    assert prompt == ["learner text", "ATTACHMENT", "BRIEF"]


def test_no_volatile_blocks_keeps_prompt_unchanged():
    assert _with_volatile_blocks("learner text", "", "") == "learner text"
    parts = ["learner text"]
    assert _with_volatile_blocks(parts, "", "") is parts
