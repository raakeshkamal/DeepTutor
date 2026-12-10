"""Learner-visible failures carry mapped messages, never raw text (LEAR-135)."""

from __future__ import annotations

import sqlite3

from deeptutor.services.session._turn_runtime_shared import (
    LEARNER_FAILURE_MESSAGES,
    _resolve_turn_outcome,
    is_storage_locked_error,
    learner_failure_message,
)


def test_storage_locked_maps_to_saved_and_retry():
    message = learner_failure_message("storage_locked", "database is locked")
    assert message == LEARNER_FAILURE_MESSAGES["storage_locked"]
    assert "saved" in message and "retry" in message


def test_locked_raw_text_maps_without_a_code():
    message = learner_failure_message("", "sqlite3.OperationalError: database is locked")
    assert message == LEARNER_FAILURE_MESSAGES["storage_locked"]


def test_unknown_failure_never_leaks_raw_text():
    message = learner_failure_message("internal_error", "boom at /Users/x/secret.db unified_abc123")
    assert message == LEARNER_FAILURE_MESSAGES["internal_error"]
    assert "secret" not in message
    assert "unified_" not in message


def test_safe_specific_message_survives():
    message = learner_failure_message("mastery_agent_failed", "The tutor reached its time limit.")
    assert message == "The tutor reached its time limit."


def test_locked_error_detection():
    assert is_storage_locked_error(sqlite3.OperationalError("database is locked"))
    assert not is_storage_locked_error(ValueError("no such table: turns"))


def test_resolved_outcome_sanitizes_raw_terminal_text():
    events = [
        {
            "type": "error",
            "content": "database is locked in /Users/x/deeptutor/data.db",
            "metadata": {"turn_terminal": True, "status": "failed"},
        }
    ]
    status, error = _resolve_turn_outcome(events, None)
    assert status == "failed"
    assert error == LEARNER_FAILURE_MESSAGES["storage_locked"]
    assert "/Users/" not in error
