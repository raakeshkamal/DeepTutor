"""Resolve the mastery path and run its tutor under the existing path lease."""

from __future__ import annotations

import asyncio
import contextlib
from typing import cast
import uuid

from deeptutor.capabilities.mastery.pydantic_runtime.tutor import run_mastery_tutor
from deeptutor.core.capability_protocol import (
    StreamBusProtocol,
    TurnCapability,
)
from deeptutor.core.context import UnifiedContext
from deeptutor.learning.identity import resolve_mastery_path_binding
from deeptutor.runtime.bootstrap.builtin_capabilities import builtin_capability_manifest
from deeptutor.runtime.stream_bus import StreamBus


def resolve_mastery_path_id(context: UnifiedContext) -> str:
    """Resolve which learner-path the turn operates on.

    Prefers an explicit ``mastery_path_id`` set by the frontend (so the tutor
    and the build wizard / dashboard agree on one storage key), then a book
    reference, then the session id for an ad-hoc path built inside a chat.
    """
    binding = resolve_mastery_path_binding(
        configured_path_id=str(context.metadata.get("mastery_path_id") or ""),
        book_references=(context.metadata or {}).get("book_references", []),
        session_id=str(context.session_id or ""),
    )
    return binding.path_id


class MasteryPathCapability(TurnCapability):
    manifest = builtin_capability_manifest("mastery_path")

    async def run(self, context: UnifiedContext, stream: StreamBusProtocol) -> None:
        binding = resolve_mastery_path_binding(
            configured_path_id=str(context.metadata.get("mastery_path_id") or ""),
            book_references=(context.metadata or {}).get("book_references", []),
            session_id=str(context.session_id or ""),
        )
        context.metadata["mastery_mode"] = True
        context.metadata["mastery_path_id"] = binding.path_id
        concrete_stream = cast(StreamBus, stream)
        if context.metadata.get("mastery_path_lease_managed"):
            await run_mastery_tutor(context, concrete_stream)
            return

        # CLI and SDK calls bypass TurnRuntimeManager, so the capability owns
        # the same path lease for those entry points. Runtime-managed web turns
        # keep their lease until message/event persistence has also completed.
        from deeptutor.learning.storage import LearningStore

        store = LearningStore()
        turn_id = str(context.metadata.get("turn_id") or f"direct-{uuid.uuid4().hex}")
        context.metadata["turn_id"] = turn_id
        await asyncio.to_thread(
            store.bind_session,
            binding.path_id,
            str(context.session_id or "direct"),
            owns_path=binding.owned_by_session,
        )
        await asyncio.to_thread(
            store.acquire_path_lease,
            binding.path_id,
            str(context.session_id or "direct"),
            turn_id,
        )
        try:
            await run_mastery_tutor(context, concrete_stream)
        finally:
            # Released by turn: ``mastery_switch`` may have moved this turn onto
            # a different path since the lease was taken.
            with contextlib.suppress(Exception):
                await asyncio.shield(asyncio.to_thread(store.release_leases_for_turn, turn_id))


__all__ = ["MasteryPathCapability", "resolve_mastery_path_id"]
