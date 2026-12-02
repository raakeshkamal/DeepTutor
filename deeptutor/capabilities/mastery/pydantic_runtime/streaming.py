"""Translate PydanticAI run events into the existing turn event stream."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any

from pydantic_ai import (
    Agent,
    AgentRunResultEvent,
    CancellationToken,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartEndEvent,
    PartStartEvent,
    RunCancelled,
    RunTimedOut,
    UsageLimits,
)
from pydantic_ai.messages import (
    ModelMessage,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolCallPart,
)
from pydantic_ai_harness.detect_loops import LoopDetectedError

from deeptutor.runtime.stream_bus import StreamBus


@dataclass(slots=True)
class StreamRunOutcome:
    """The completed part of one run, including a deliberate stop."""

    status: str
    output: Any = None
    messages: list[ModelMessage] = field(default_factory=list)
    usage: Any = None


def _tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    try:
        return json.dumps(content, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(content)


class PydanticStreamAdapter:
    """Forward model parts without owning the turn's terminal ``done`` event."""

    def __init__(self, stream: StreamBus, *, source: str, stage: str) -> None:
        self._stream = stream
        self._source = source
        self._stage = stage
        self.forward_tools = True

    async def handle_event(self, event: Any) -> Any | None:
        """Publish one PydanticAI event and return a final result when present."""

        if isinstance(event, PartStartEvent):
            part = event.part
            # FunctionModel supplies complete text/thinking parts at start.
            # OpenAI normally starts empty and sends the content as deltas.
            if isinstance(part, TextPart) and part.content:
                await self._stream.content(part.content, source=self._source, stage=self._stage)
            elif isinstance(part, ThinkingPart) and part.content:
                await self._stream.thinking(part.content, source=self._source, stage=self._stage)
            return None

        if isinstance(event, PartDeltaEvent):
            delta = event.delta
            if isinstance(delta, TextPartDelta) and delta.content_delta:
                await self._stream.content(
                    delta.content_delta, source=self._source, stage=self._stage
                )
            elif isinstance(delta, ThinkingPartDelta) and delta.content_delta:
                await self._stream.thinking(
                    delta.content_delta, source=self._source, stage=self._stage
                )
            return None

        if self.forward_tools and isinstance(event, PartEndEvent) and isinstance(event.part, ToolCallPart):
            part = event.part
            await self._stream.tool_call(
                part.tool_name,
                part.args_as_dict(),
                source=self._source,
                stage=self._stage,
                metadata={"tool_call_id": part.tool_call_id, "part_index": event.index},
            )
            return None

        if self.forward_tools and isinstance(event, FunctionToolResultEvent):
            part = event.part
            await self._stream.tool_result(
                part.tool_name,
                _tool_result_text(part.content),
                source=self._source,
                stage=self._stage,
                metadata={"tool_call_id": part.tool_call_id, "outcome": getattr(part, "outcome", "error")},
            )
            return None

        if isinstance(event, AgentRunResultEvent):
            return event.result
        return None

    async def stopped(self, message: str, *, status: str) -> None:
        await self._stream.error(
            message,
            source=self._source,
            stage=self._stage,
            metadata={"turn_terminal": True, "status": status, "retryable": False},
        )


async def stream_agent_run(
    agent: Agent[Any, Any],
    prompt: str,
    stream: StreamBus,
    *,
    source: str = "mastery_path",
    stage: str = "responding",
    deps: Any = None,
    usage_limits: UsageLimits | None = None,
    timeout: float = 600.0,
    cancellation_token: CancellationToken | None = None,
) -> StreamRunOutcome:
    """Run one agent and publish its parts to the existing StreamBus.

    The orchestrator remains the only producer of ``done``. A deliberate stop
    becomes a plain terminal error with no instruction to try again.
    """

    adapter = PydanticStreamAdapter(stream, source=source, stage=stage)
    try:
        async with agent.run_stream_events(
            prompt,
            deps=deps,
            usage_limits=usage_limits,
            timeout=timeout,
            cancellation_token=cancellation_token,
        ) as events:
            async for event in events:
                result = await adapter.handle_event(event)
                if result is not None:
                    return StreamRunOutcome(
                        status="completed",
                        output=result.output,
                        messages=result.all_messages(),
                        usage=result.usage(),
                    )
    except RunTimedOut as exc:
        await adapter.stopped(
            "The tutor run reached its time limit. No grade was saved.", status="timed_out"
        )
        return StreamRunOutcome(status="timed_out", messages=exc.all_messages(), usage=exc.usage)
    except RunCancelled as exc:
        await adapter.stopped("The tutor run was stopped. No grade was saved.", status="cancelled")
        return StreamRunOutcome(status="cancelled", messages=exc.all_messages(), usage=exc.usage)
    except LoopDetectedError as exc:
        await adapter.stopped(
            "The tutor run stopped because it repeated the same action. No grade was saved.",
            status="loop_detected",
        )
        return StreamRunOutcome(status="loop_detected")

    return StreamRunOutcome(status="failed")


__all__ = ["PydanticStreamAdapter", "StreamRunOutcome", "stream_agent_run"]
