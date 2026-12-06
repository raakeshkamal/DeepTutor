"""Per-role accounting for the PydanticAI mastery runs.

The legacy LiteLLM stack records every model call on the durable usage ledger.
The PydanticAI runs used to record nothing, so nobody could tell which role
spent a turn's tokens or whether the prompt cache was warm. This module maps a
``RunUsage`` onto the same ledger fields and writes it best-effort: a
measurement failure must never fail a lesson.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)


def usage_call(
    usage: Any,
    *,
    model: str = "",
    provider: str = "",
    ttft_seconds: float | None = None,
    duration_seconds: float | None = None,
) -> dict[str, Any]:
    """Map a pydantic-ai ``RunUsage`` onto the ledger's call fields."""
    call = {
        "call_id": f"pydantic-{uuid4().hex}",
        "model": str(model or ""),
        "provider": str(provider or ""),
        "status": "success",
        # TurnUsage.summary reads this key unconditionally.
        "estimated": False,
        "prompt_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "output_tokens", 0) or 0),
        "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
        "cache_read_input_tokens": int(getattr(usage, "cache_read_tokens", 0) or 0),
        "cache_creation_input_tokens": int(getattr(usage, "cache_write_tokens", 0) or 0),
        "reasoning_tokens": int(getattr(usage, "output_reasoning_tokens", 0) or 0),
        "requests": int(getattr(usage, "requests", 0) or 0),
    }
    cost = getattr(usage, "cost", None)
    if cost is not None:
        call["cost"] = float(cost)
    if ttft_seconds is not None:
        call["ttft_seconds"] = round(float(ttft_seconds), 3)
    if duration_seconds is not None:
        call["duration_seconds"] = round(float(duration_seconds), 3)
    return call


def record_agent_usage(
    role: str,
    usage: Any,
    *,
    session_id: str = "",
    turn_id: str = "",
    model: str = "",
    started_at: float | None = None,
    ttft_seconds: float | None = None,
    duration_seconds: float | None = None,
) -> None:
    """Write one agent run to the usage ledger. Never raises."""
    if usage is None:
        return
    call = usage_call(
        usage,
        model=model,
        ttft_seconds=ttft_seconds,
        duration_seconds=duration_seconds,
    )
    _attach_to_turn(call)
    try:
        from deeptutor.services.llm import usage_ledger

        usage_ledger.record_call(
            usage_ledger.ledger_path(),
            call,
            started_at=time.time() if started_at is None else started_at,
            session_id=str(session_id or ""),
            turn_id=str(turn_id or ""),
            source=str(role or ""),
        )
    except Exception:
        logger.debug("Could not record %s agent usage", role, exc_info=True)


def _attach_to_turn(call: dict[str, Any]) -> None:
    """Feed the live turn collector, which is what the chat footer reads."""
    try:
        from deeptutor.services.llm.metrics import current_usage

        collector = current_usage.get()
        if collector is not None:
            collector.calls.append(call)
    except Exception:
        logger.debug("Could not attach agent usage to the turn", exc_info=True)


__all__ = ["record_agent_usage", "usage_call"]
