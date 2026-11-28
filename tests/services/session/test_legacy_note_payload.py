"""Mastery-only regression: deleted note/co-writer actions degrade cleanly.

The cleanup removed ``deeptutor.capabilities.notes``, but a legacy turn payload
can still carry ``note_document_id`` / ``note_generation``. The executor must
not raise ModuleNotFoundError on either path.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.session.turn_runtime import TurnRuntimeManager


@pytest.mark.asyncio
async def test_legacy_note_payload_does_not_import_deleted_capability(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = SQLiteSessionStore(tmp_path / "legacy-notes.db")
    runtime = TurnRuntimeManager(store)

    class FakeOrchestrator:
        async def handle(self, _context):
            yield StreamEvent(
                type=StreamEventType.CONTENT,
                source="mastery_path",
                stage="responding",
                content="fixture answer",
            )
            yield StreamEvent(type=StreamEventType.DONE, source="mastery_path")

    monkeypatch.setattr(
        "deeptutor.services.llm.config.get_llm_config", lambda: SimpleNamespace()
    )
    monkeypatch.setattr("deeptutor.runtime.orchestrator.ChatOrchestrator", FakeOrchestrator)

    # Spy on the executor logger: this proves both branches are REACHED, not
    # merely that the turn happens to survive.
    from deeptutor.services.session.turns import executor as executor_module

    debug_messages: list[str] = []
    monkeypatch.setattr(
        executor_module.logger, "debug", lambda msg, *a, **kw: debug_messages.append(str(msg))
    )

    session, turn = await runtime.start_turn(
        {
            "type": "start_turn",
            "content": "legacy note payload",
            "capability": "quiz",
            "language": "en",
            "tools": [],
            "knowledge_bases": [],
            "attachments": [],
            "config": {},
            "note_document_id": "0c2d24985c4f",
            "note_generation": {"block_id": "legacy-block-fixture"},
        }
    )
    events = [event async for event in runtime.subscribe_turn(turn["id"], after_seq=0)]
    assert any(event.get("type") == "done" for event in events)
    assert not any(event.get("type") == "error" for event in events)
    assert any("Ignoring legacy note_document_id" in m for m in debug_messages), debug_messages
    assert any("Ignoring legacy note generation payload" in m for m in debug_messages), debug_messages
    messages = await store.get_messages(session["id"])
    assert [row["role"] for row in messages] == ["user", "assistant"]


def test_executor_has_no_dead_note_imports() -> None:
    """Guard against reintroducing the deleted notes/co-writer feature."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[3] / "deeptutor/services/session/turns/executor.py"
    text = source.read_text()
    assert "deeptutor.capabilities.notes" not in text
    assert 'require_module("co-writer")' not in text
