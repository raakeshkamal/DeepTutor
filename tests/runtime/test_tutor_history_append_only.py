"""Tutor model history is append-only, trimmed by a processor (LEAR-114).

The tutor used to receive only the last exchange. It now receives every
stored exchange, capped to the newest exchanges by ``_trim_history``.
"""

from __future__ import annotations

from types import SimpleNamespace

from deeptutor.capabilities.mastery.pydantic_runtime.tutor import (
    _history,
    _trim_history,
)


def _context(rows):
    return SimpleNamespace(conversation_history=rows)


def _rows(exchanges: int):
    rows = [{"role": "system", "content": "stored summary"}]
    for i in range(1, exchanges + 1):
        rows.append({"role": "user", "content": f"question {i}"})
        rows.append({"role": "assistant", "content": f"answer {i}"})
    return rows


def _texts(messages):
    return [message.parts[0].content for message in messages]


def test_history_passes_every_exchange_not_just_the_last():
    messages = _history(_context(_rows(5)))

    assert _texts(messages) == [
        text
        for i in range(1, 6)
        for text in (f"question {i}", f"answer {i}")
    ]


def test_history_skips_system_empty_and_nonstring_rows():
    rows = [
        {"role": "system", "content": "stored summary"},
        {"role": "user", "content": ""},
        {"role": "assistant", "content": 42},
        {"role": "user", "content": "real question"},
        {"role": "assistant", "content": "real answer"},
        {"content": "no role"},
    ]

    assert _texts(_history(_context(rows))) == ["real question", "real answer"]


def test_trim_keeps_newest_21_exchanges_turns_3_to_21_visible():
    trimmed = _trim_history(_history(_context(_rows(21))))

    assert len(trimmed) == 42
    assert _texts(trimmed)[0] == "question 1"
    assert _texts(trimmed)[-1] == "answer 21"


def test_trim_drops_oldest_whole_exchanges_only():
    trimmed = _trim_history(_history(_context(_rows(25))))

    texts = _texts(trimmed)
    assert len(texts) == 42
    assert texts[0] == "question 5"
    assert texts[-1] == "answer 25"
    assert "question 4" not in texts


def test_trim_is_append_only_as_conversation_grows():
    texts_25 = _texts(_trim_history(_history(_context(_rows(25)))))
    texts_26 = _texts(_trim_history(_history(_context(_rows(26)))))

    assert texts_26[:-2] == texts_25[2:]
    assert texts_26[-2:] == ["question 26", "answer 26"]


def test_trim_handles_orphan_leading_response():
    rows = [
        {"role": "assistant", "content": "orphan answer"},
        {"role": "user", "content": "question 1"},
        {"role": "assistant", "content": "answer 1"},
    ]

    trimmed = _trim_history(_history(_context(rows)), max_exchanges=1)

    assert _texts(trimmed) == ["question 1", "answer 1"]
