"""The mastery turn producer. The shared runtime still owns turn completion."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from uuid import uuid4

from pydantic import BaseModel
from pydantic_ai import AgentRunError, CancellationToken, RunTimedOut, ToolOutput
from pydantic_ai.exceptions import ModelAPIError, UsageLimitExceeded
from pydantic_ai.messages import (
    ImageUrl,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)

from deeptutor.capabilities.mastery.loop import MasteryLoopCapability
from deeptutor.capabilities.mastery.pydantic_runtime.assessor import topic_knowledge_bases
from deeptutor.capabilities.mastery.pydantic_runtime.factory import AgentFactory
from deeptutor.capabilities.mastery.pydantic_runtime.streaming import PydanticStreamAdapter
from deeptutor.capabilities.mastery.pydantic_runtime.tutor_tools import (
    FINISH_TOOL,
    SOURCE,
    STAGE,
    MasteryTools,
)
from deeptutor.core.context import UnifiedContext
from deeptutor.inference_contract import get_inference_port
from deeptutor.runtime.stream_bus import StreamBus
from deeptutor.services.session.scope import current_owner_id
from deeptutor.services.workspace.context import current_workspace_id
from deeptutor.services.workspace.knowledge import learning_source_access

logger = logging.getLogger(__name__)


def tutor_role_supports_vision() -> bool:
    """Whether the alias serving the tutor role declares the vision capability.

    The declarative contract is the only source (LEAR-90): a hardcoded True
    sent page images to whatever model happened to be configured.
    """
    try:
        return "vision" in get_inference_port().resolve("tutor").capabilities
    except Exception:  # noqa: BLE001 - an unresolved contract must not send pixels
        logger.warning("Could not resolve the tutor role; treating it as text only")
        return False


_INSTRUCTIONS = """You are the mastery tutor. Answer the learner's current request only.
Use current mastery state, not an older snapshot, for the objective and pending question.
Never switch to review mode or start a spaced review. Revisit a lesson only when asked.
If a study question is open and the learner answered it, grade the saved answer.
If they asked for help instead, leave the question open and answer their request.
When an answer is saved, grade it before preparing a lesson for that objective.
Use the available source tools to choose and inspect material. Do not claim to have read
material that you did not inspect. Do not teach from a knowledge base with a stale index.
When mastery_prepare_lesson returns a ready packet, teach from that packet now. Do not
call rag again for the same objective in this turn. Do not search for a better page.
Use mastery_quiz for assessed questions; it ends the turn after posting the card.
Write any lead-in before calling it. Never expose an answer key for an open question.
Keep grading and recorded mastery in the tools. Never claim a grade was saved without a receipt.
If a step fails, report the result and stop that step when it is not retryable.
When a tool result starts with "Retryable error:", correct only the named arguments
and retry that same tool once in this turn. Do not repeat an unchanged call, and do
not retry after a card was posted or a grade was saved.
For mastery_quiz choice questions, expected_answer may be the option label or the
exact option body. Any fenced code in an option body counts as a code choice, even
a short snippet or single call; set code_task on that question, and inside a
questions group put it on each code question leaf.
Ask about learner preferences only when the current request needs clarification.
Use ordinary text for the final reply. Do not call finish_mastery_turn yourself.
"""


class _ToolFinish(BaseModel):
    response: str


class TutorRunFailed(RuntimeError):
    """A safe error for the orchestrator to publish to the learner."""

    error_code = "mastery_agent_failed"
    retryable = False


def _summary(context: UnifiedContext) -> str:
    """The stored conversation summary arrives as a stable system row."""
    for row in context.conversation_history:
        if row.get("role") == "system" and isinstance(row.get("content"), str):
            return row["content"]
    return ""


def _history(context: UnifiedContext) -> list[ModelMessage]:
    """Append-only model history: every stored exchange converts.

    The full conversation history rides along so the prompt prefix stays
    byte-stable turn to turn (provider cache hits). `_trim_history` is
    the only trim point; the conversation summary in the instructions
    still carries whatever the trim drops.
    """
    messages: list[ModelMessage] = []
    rows = [
        row
        for row in context.conversation_history
        if row.get("role") in {"user", "assistant"}
        and isinstance(row.get("content"), str)
        and row["content"]
    ]
    for row in rows:
        content = row["content"]
        if row["role"] == "user":
            messages.append(ModelRequest(parts=[UserPromptPart(content)]))
        else:
            messages.append(ModelResponse(parts=[TextPart(content)]))
    return messages


_MAX_HISTORY_EXCHANGES = 21


def _trim_history(
    messages: list[ModelMessage], max_exchanges: int = _MAX_HISTORY_EXCHANGES
) -> list[ModelMessage]:
    """History processor: keep the newest exchanges, drop oldest whole pairs.

    The installed pydantic-ai (2.77) exposes no history_processors hook on
    Agent or its run methods, so the tutor applies this processor at its
    single call site. Trimming removes only from the front, keeping the
    surviving prefix append-only and cache-stable. The cap matches the
    context builder's verbatim window (RAW_RECENT_TURNS).
    """
    if max_exchanges <= 0 or not messages:
        return messages
    groups: list[list[ModelMessage]] = []
    for message in messages:
        if isinstance(message, ModelResponse):
            if not groups:
                groups.append([])
            groups[-1].append(message)
        else:
            groups.append([message])
    if len(groups) <= max_exchanges:
        return messages
    return [message for group in groups[-max_exchanges:] for message in group]


async def _record_teaching(context, stream, mastery, tools, brief) -> None:
    """Record a delivered explanation with the engine's own evidence.

    The engine already holds the published text. It picks the quote and runs
    the same proof-of-delivery check. The tutor spends no model round here.
    """
    if "mastery_prepare_lesson" not in tools.tool_names:
        return
    if context.metadata.get("mastery_card_grade"):
        return
    if context.metadata.get("mastery_session_mode") == "outline":
        return
    if brief is None:
        return
    published = "".join(
        text for _, _, text in stream.public_content_snapshot(source=SOURCE, stage=STAGE)
    )
    quote = published[:2000].strip()
    if len(quote) < 24:
        return
    try:
        raw = brief.content
        status = json.loads(raw[raw.find("{") :])
        kp_id = str(status["next"]["knowledge_point_id"])
    except (ValueError, KeyError, TypeError):
        return
    from deeptutor.capabilities.mastery.tools import MasteryNoteExplainedTool

    bound = mastery.augment_kwargs(
        "mastery_note_explained",
        {
            "knowledge_point_id": kp_id,
            "summary": published[:500],
            "explanation_quote": quote,
        },
        context,
    )
    try:
        outcome = await MasteryNoteExplainedTool().execute(**bound)
    except Exception as exc:
        logger.warning("Teaching record failed: %s", type(exc).__name__)
        return
    if not outcome.success:
        logger.warning("Teaching record refused: %s", str(outcome.content)[:200])


def _stable_instructions(context: UnifiedContext, summary: str) -> list[str]:
    """System-prompt head, ordered most-stable first (LEAR-112).

    Instructions, the knowledge-base list, the source manifest, and the
    conversation summary lead so repeated turns share one long cacheable
    prefix. Per-turn material (the status brief and the card seed) is
    excluded here; it rides the newest user message instead. The short
    conditional mode and card-grade lines keep the tail.
    """
    parts = [
        _INSTRUCTIONS,
        "Knowledge bases attached to this lesson: "
        + (", ".join(context.knowledge_bases) or "none"),
        context.source_manifest,
        f"[Conversation summary]\n{summary}" if summary else "",
        context.sidebar_context,
    ]
    if context.metadata.get("mastery_session_mode") == "outline":
        parts.append("This is an outline conversation. Do not teach or grade a lesson here.")
    if context.metadata.get("mastery_card_grade"):
        parts.append(
            "The current job is feedback on the engine's receipt. Do not grade it again, "
            "start a new lesson, or pose another card in this turn."
        )
    return parts


def _with_volatile_blocks(prompt: str | list[Any], brief_content: str, seed: str):
    """Append per-turn blocks to the newest user message (LEAR-112).

    The status brief changes every turn; keeping it out of the system
    prompt is what lets the stable head stay byte-identical across turns.
    """
    blocks = [block for block in (brief_content, seed) if block]
    if not blocks:
        return prompt
    suffix = "\n\n".join(blocks)
    if isinstance(prompt, list):
        return [*prompt, suffix]
    return f"{prompt}\n\n{suffix}" if prompt else suffix


def _user_prompt(context: UnifiedContext) -> str | list[Any]:
    parts: list[Any] = [context.user_message]
    for attachment in context.attachments:
        if attachment.extracted_text:
            parts.append(f"Attached document: {attachment.filename}\n{attachment.extracted_text}")
        if attachment.type == "image" and attachment.base64:
            url = attachment.base64
            if not url.startswith("data:image/"):
                mime = attachment.mime_type or "image/png"
                if not mime.startswith("image/"):
                    continue
                url = f"data:{mime};base64,{url}"
            parts.append(ImageUrl(url=url))
    return parts if len(parts) > 1 else context.user_message


async def run_mastery_tutor(context: UnifiedContext, stream: StreamBus) -> None:
    path_id = str(context.metadata.get("mastery_path_id") or "")
    if context.metadata.get("mastery_session_mode") == "review":
        context.metadata["mastery_session_mode"] = "study"
    refs = await topic_knowledge_bases(path_id)
    context.knowledge_bases = list(dict.fromkeys([*context.knowledge_bases, *refs]))
    with learning_source_access(refs):
        async with stream.stage(STAGE, source=SOURCE):
            await _run_agent(context, stream)


async def _run_agent(context: UnifiedContext, stream: StreamBus) -> None:
    import time

    started = time.time()
    first_event_at: float | None = None
    mastery = MasteryLoopCapability()
    brief = await mastery.pre_loop(context, stream)
    summary = _summary(context)
    instructions = _stable_instructions(context, summary)
    user_prompt = _with_volatile_blocks(
        _user_prompt(context),
        brief.content if brief is not None else "",
        mastery.pre_loop_seed(context),
    )
    context.extension("published_assistant_content")["snapshot"] = lambda: (
        stream.public_content_snapshot(source=SOURCE, stage=STAGE)
    )
    token = CancellationToken()
    tools = MasteryTools(
        context,
        stream,
        mastery,
        cancellation_token=token,
        vision_supported=tutor_role_supports_vision(),
    )
    factory = AgentFactory()
    budget = factory.budget("tutor")
    adapter = PydanticStreamAdapter(stream, source=SOURCE, stage=STAGE)
    adapter.forward_tools = False  # Existing dispatcher owns the public tool events.
    try:
        agent = factory.build(
            "tutor",
            session_id=context.session_id or uuid4().hex,
            owner_id=current_owner_id(),
            workspace_id=current_workspace_id(),
            instructions="\n\n".join(part for part in instructions if part),
        )
        async with agent.run_stream_events(
            user_prompt,
            message_history=_trim_history(_history(context)),
            toolsets=[tools],
            output_type=[str, ToolOutput(_ToolFinish, name=FINISH_TOOL)],
            usage_limits=budget.usage_limits,
            # No run-level clock: waiting for the learner inside ask_user is
            # not model time. Each request keeps its own request_timeout, and
            # the step budget still bounds a runaway loop.
            cancellation_token=token,
        ) as events:
            result = None
            async for event in events:
                if first_event_at is None:
                    first_event_at = time.time()
                if final := await adapter.handle_event(event):
                    result = final
    except asyncio.CancelledError:
        token.cancel()
        raise
    except (RunTimedOut, TimeoutError):
        logger.warning("Tutor run timed out after %ss.", budget.timeout)
        raise TutorRunFailed("The tutor reached its time limit.") from None
    except UsageLimitExceeded as exc:
        # A spent step budget stops the round; it is not a crash. Whatever the
        # tutor already wrote stays with the learner.
        logger.warning("Tutor stopped at its step budget: %s", exc)
        result = None
    except (AgentRunError, ModelAPIError, OSError) as exc:
        logger.warning("Tutor run failed: %s: %s", type(exc).__name__, exc)
        raise TutorRunFailed("The tutor did not finish this turn.") from None
    if result is not None:
        from deeptutor.capabilities.mastery.pydantic_runtime.usage import record_agent_usage

        record_agent_usage(
            "tutor",
            result.usage(),
            session_id=context.session_id or "",
            turn_id=str(getattr(context, "turn_id", "") or ""),
            model=str(getattr(agent.model, "model_name", "") or ""),
            started_at=started,
            ttft_seconds=(first_event_at - started) if first_event_at is not None else None,
            duration_seconds=time.time() - started,
        )
    if result is None:
        if not stream.public_content_snapshot(source=SOURCE, stage=STAGE):
            raise TutorRunFailed("The tutor did not return a result.")
        await _record_teaching(context, stream, mastery, tools, brief)
        await stream.result(
            {"completed": True, "engine": "pydantic_ai", "stopped_at_budget": True}, source=SOURCE
        )
        return
    if isinstance(result.output, _ToolFinish) and result.output.response:
        await stream.content(result.output.response, source=SOURCE, stage=STAGE)
    if tools.sources:
        await stream.sources(tools.sources, source=SOURCE, stage=STAGE)
    public_text = "".join(
        text for _, _, text in stream.public_content_snapshot(source=SOURCE, stage=STAGE)
    )
    await _record_teaching(context, stream, mastery, tools, brief)
    await stream.result(
        {"completed": True, "response": public_text, "engine": "pydantic_ai"}, source=SOURCE
    )
