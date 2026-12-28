"""Run existing mastery tools with their private and public results separated."""

from __future__ import annotations

import base64
from copy import deepcopy
import json
from typing import Any

from jsonschema import Draft202012Validator
from pydantic_ai import CancellationToken, RunContext
from pydantic_ai.messages import BinaryContent
from pydantic_ai.tools import ToolDefinition, ToolReturn
from pydantic_ai.toolsets import AbstractToolset, ToolsetTool
from pydantic_core import SchemaValidator, core_schema

from deeptutor.agents._shared.tool_composition import MASTERY_TOOL_NAMES
from deeptutor.capabilities.mastery.loop import MasteryLoopCapability
from deeptutor.capabilities.mastery.pydantic_runtime.assessor import judge_saved_answers
from deeptutor.core.context import UnifiedContext
from deeptutor.core.stream import StreamEvent, StreamEventType
from deeptutor.runtime.agentic.tool_dispatch import DispatchOutcome, dispatch_tool_calls
from deeptutor.runtime.registry.tool_registry import get_tool_registry
from deeptutor.runtime.stream_bus import StreamBus


# --- merged from deeptutor.capabilities.mastery.pydantic_runtime.ask_user_format ---


from typing import Any

from deeptutor.services.prompt.lookup import prompt_text as _prompt_text


def normalise_user_reply(raw: Any) -> tuple[str, list[dict[str, str]] | None]:
    """Split a learner reply into free text and any structured answers."""
    if isinstance(raw, str):
        return raw, None
    if isinstance(raw, dict):
        text = str(raw.get("text") or "")
        answers_raw = raw.get("answers")
        if isinstance(answers_raw, list) and answers_raw:
            answers: list[dict[str, str]] = []
            for entry in answers_raw:
                if not isinstance(entry, dict):
                    continue
                qid = str(entry.get("questionId") or entry.get("id") or "").strip()
                if qid:
                    answers.append({"questionId": qid, "text": str(entry.get("text") or "")})
            return text, answers or None
        return text, None
    return str(raw or ""), None


def format_user_reply_body(
    text: str,
    answers: list[dict[str, str]] | None,
    ask_user_payload: dict[str, Any],
    *,
    prompts: dict[str, Any] | None = None,
) -> str:
    """Render the learner's reply as one prompt block."""
    prompt_map = prompts or {}
    empty = _prompt_text(prompt_map, ("empty", "empty_reply"), "(empty reply)")
    skipped = _prompt_text(prompt_map, ("empty", "skipped_reply"), "(skipped)")
    question_fallback = _prompt_text(prompt_map, ("empty", "question_fallback"), "(question)")
    user_answered = _prompt_text(prompt_map, ("empty", "user_answered"), "User answered:")
    if answers:
        prompts_by_id: dict[str, str] = {}
        for q in ask_user_payload.get("questions") or []:
            if isinstance(q, dict):
                qid = str(q.get("id") or "")
                prompts_by_id[qid] = str(q.get("prompt") or qid)
        lines = [user_answered]
        for entry in answers:
            qid = entry.get("questionId", "")
            prompt = prompts_by_id.get(qid) or qid or question_fallback
            value = (entry.get("text") or "").strip() or skipped
            lines.append(f"- {prompt}\n  -> {value}")
        return "\n".join(lines)
    flat = (text or "").strip() or empty
    return f"{user_answered} {flat}"


def format_ask_user_prompt(ask_user_payload: dict[str, Any]) -> str:
    """Render the ask_user payload as a prompt event-stream clients can show."""
    intro = str(ask_user_payload.get("intro") or "").strip()
    lines: list[str] = []
    for index, question in enumerate(ask_user_payload.get("questions") or [], 1):
        if not isinstance(question, dict):
            continue
        header = str(question.get("header") or "").strip()
        prompt = str(question.get("prompt") or "").strip()
        lines.append(f"{index}. {header + ': ' if header else ''}{prompt}")
    body = "\n".join(lines)
    if intro and body:
        return f"{intro}\n\n{body}"
    return body or intro or _flatten_ask_user_summary(ask_user_payload)


def _flatten_ask_user_summary(ask_user_payload: dict[str, Any]) -> str:
    questions = ask_user_payload.get("questions") or []
    if isinstance(questions, list) and questions:
        prompts = [str(q.get("prompt") or "") for q in questions if isinstance(q, dict)]
        prompts = [p for p in prompts if p]
        if prompts:
            return " | ".join(prompts)
    return str(ask_user_payload.get("question") or "")

SOURCE = "chat"
STAGE = "responding"
FINISH_TOOL = "finish_mastery_turn"
_ARGS = SchemaValidator(core_schema.dict_schema(keys_schema=core_schema.str_schema()))


def _binary_parts(outcome: DispatchOutcome) -> list[BinaryContent]:
    """Private image parts from a dispatch outcome as BinaryContent.

    The dispatcher carries retrieved source pixels as base64 image_url
    parts on the private model message. Returning them inside a
    ToolReturn is what puts the pixels in front of the model
    (LEAR-111); the plain text result alone dropped them.
    """
    parts: list[BinaryContent] = []
    for message in getattr(outcome, "model_messages", None) or []:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "image_url":
                continue
            url = str((part.get("image_url") or {}).get("url") or "")
            if not url.startswith("data:") or ";base64," not in url:
                continue
            header, payload = url.split(",", 1)
            media_type = header[len("data:") :].split(";")[0] or "image/png"
            try:
                parts.append(BinaryContent(data=base64.b64decode(payload), media_type=media_type))
            except ValueError:
                continue
    return parts


def _argument_error(schema: dict[str, Any], args: dict[str, Any], error: Any) -> str:
    """Return a tool result that names the invalid field so the model can correct it."""
    path = [str(part) for part in error.absolute_path]
    where = ".".join(path) or "arguments"
    if error.validator == "additionalProperties":
        target = error.instance if isinstance(error.instance, dict) else {}
        props = (error.schema or {}).get("properties", {}) if isinstance(error.schema, dict) else {}
        unknown = sorted(str(key) for key in target if key not in props)
        if unknown:
            allowed = ", ".join(sorted(str(key) for key in props)) or "none"
            return (
                f"Unknown argument(s) at {where}: {', '.join(unknown)}. "
                f"Allowed fields: {allowed}. No action was taken."
            )
    return (
        f"Invalid tool arguments at {where}: {error.message}. "
        "No action was taken."
    )


class MasteryTools(AbstractToolset[None]):
    """Expose only registered mastery tools and keep the existing event projections."""

    def __init__(
        self,
        context: UnifiedContext,
        stream: StreamBus,
        mastery: MasteryLoopCapability,
        *,
        cancellation_token: CancellationToken | None = None,
        vision_supported: bool = False,
    ) -> None:
        self.context = context
        self.stream = stream
        self.mastery = mastery
        self.cancellation_token = cancellation_token
        # Read from the resolved role's declared capabilities, never assumed:
        # a text-only model must not receive page pixels it cannot read.
        self.vision_supported = vision_supported
        self.registry = get_tool_registry()
        self.finished = False
        self.assessment_attempted = False
        self.calls = 0
        self.tool_names: set[str] = set()
        self.sources: list[dict[str, Any]] = []

    @property
    def id(self) -> str:
        return "deeptutor-mastery"

    async def get_tools(self, ctx: RunContext[None]) -> dict[str, ToolsetTool[None]]:
        tools = {}
        for definition in self.registry.get_definitions(list(MASTERY_TOOL_NAMES)):
            # The engine records delivered teaching itself. Exposing this tool
            # only costs the tutor a whole model round to write a quote.
            if definition.name == "mastery_note_explained":
                continue
            # A seeded status snapshot already answers the first status read,
            # so exposing the tool only invites a duplicate round
            # (LEAR-116). Outline mode keeps it: there the brief is the full
            # map the tutor must be able to refresh. The call_tool intercept
            # stays as the safety net for any other path.
            if (
                definition.name == "mastery_status"
                and self.context.extension("mastery").get("status_snapshot")
                and self.context.metadata.get("mastery_session_mode") != "outline"
            ):
                continue
            schema = deepcopy(definition.to_openai_schema()["function"]["parameters"])
            schema["additionalProperties"] = False
            if definition.name == "mastery_mode":
                schema["properties"]["mode"].update(
                    enum=["outline", "study"], description="outline | study"
                )
                description = "Switch between outline and study when the learner asks."
            else:
                description = definition.description
            tools[definition.name] = ToolsetTool(
                toolset=self,
                tool_def=ToolDefinition(
                    name=definition.name,
                    description=description,
                    parameters_json_schema=schema,
                    sequential=True,
                    strict=False,
                ),
                args_validator=_ARGS,
                # A malformed argument gets one correction round. The tools
                # return their own failures, so this only covers validation.
                max_retries=1,
            )
        return tools

    def _bind(self, name: str, args: dict[str, Any], context: UnifiedContext) -> dict[str, Any]:
        bound = self.mastery.augment_kwargs(name, args, context)
        if name == "rag":
            bound.setdefault("mode", "hybrid")
            bound["_vision_supported"] = self.vision_supported
        return bound

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: RunContext[None], tool: ToolsetTool[None]
    ) -> str | ToolReturn:
        if self.finished:
            return "The turn is finished. No action was taken."
        args = {key: value for key, value in tool_args.items() if not key.startswith("_")}
        schema = tool.tool_def.parameters_json_schema
        errors = sorted(
            Draft202012Validator(schema).iter_errors(args),
            key=lambda error: [str(part) for part in error.absolute_path],
        )
        if errors:
            return _argument_error(schema, args, errors[0])
        if name == "rag" and args.get("kb_name") not in self.context.knowledge_bases:
            return "That knowledge base was not attached to this turn."

        if name in {"mastery_grade", "mastery_assess"}:
            if self.assessment_attempted or self.context.metadata.get("mastery_card_grade"):
                return "No new grade was saved. This turn already has an assessment outcome."
            # The attempted flag is set only after dispatch saves an
            # assessment outcome (LEAR-133). Setting it here consumed the
            # turn's only attempt on refusals that ask for a retry.

        async def judge(_config, items):
            return await judge_saved_answers(
                items,
                session_id=self.context.session_id or ctx.run_id,
                knowledge_bases=tuple(self.context.knowledge_bases),
                usage=ctx.usage,
                cancellation_token=self.cancellation_token,
            )

        def bind(tool_name, tool_args, context):
            bound = self._bind(tool_name, tool_args, context)
            if tool_name in {"mastery_grade", "mastery_assess"}:
                bound["_assessment_judge"] = judge
                bound["_learner_message"] = context.metadata.get(
                    "mastery_learner_message", context.user_message
                )
            return bound

        if (
            name == "mastery_status"
            and self.calls == 0
            and not args.get("full_map")
            and self.context.extension("mastery").get("status_snapshot")
        ):
            # pre_loop already read status without a model call and injected
            # the working brief. Do not pay for the same read twice.
            return (
                "The current-turn mastery_status snapshot is already in your "
                "instructions. Use it. No new read was made."
            )
        self.calls += 1
        self.tool_names.add(name)
        outcome = await dispatch_tool_calls(
            tool_calls=[
                {
                    "name": name,
                    "arguments": json.dumps(args, ensure_ascii=False),
                    "id": ctx.tool_call_id,
                }
            ],
            context=self.context,
            stream=self.stream,
            source=SOURCE,
            stage=STAGE,
            iteration_index=self.calls,
            registry=self.registry,
            kwarg_augmenter=bind,
            tool_error_message_factory=lambda name, cause: (
                "The tool failed. No result is available."
            ),
        )
        self.sources.extend(outcome.sources)
        result = str(outcome.tool_messages[0]["content"])
        if name in {"mastery_grade", "mastery_assess"}:
            # A refusal returns without tool metadata, so the model keeps
            # its retry this turn; a saved receipt carries the tool's
            # meta key and consumes the attempt (LEAR-133).
            meta = outcome.tool_metadata_by_id.get(ctx.tool_call_id) or {}
            if name in meta:
                self.assessment_attempted = True
        if outcome.pause:
            reply = await self._await_reply(outcome)
            if reply is not None:
                binary = _binary_parts(outcome)
                return ToolReturn([reply, *binary]) if binary else reply
            await self._finish(ctx)
        else:
            final = self.mastery.final_text_override(self.context, "")
            if final is not None or outcome.terminate:
                await self._finish(ctx, final or "")

        # Public events were already projected by the dispatcher; never stream
        # the raw PydanticAI tool return. Retrieved source pixels ride the
        # ToolReturn as BinaryContent so the model actually sees them
        # (LEAR-111).
        binary = _binary_parts(outcome)
        return ToolReturn([result, *binary]) if binary else result

    async def _finish(self, ctx: RunContext[None], response: str = "") -> None:
        self.finished = True
        await ctx.submit_output(FINISH_TOOL, {"response": response})

    async def _await_reply(self, dispatch: DispatchOutcome) -> str | None:
        questions = (dispatch.pause_payload or {}).get("ask_user") or {}
        waiter = self.context.runtime.wait_for_user_reply
        if waiter is None:
            return None
        await self.stream.emit(
            StreamEvent(
                type=StreamEventType.WAIT_FOR_INPUT,
                source=SOURCE,
                stage=STAGE,
                content=format_ask_user_prompt(questions),
                metadata={"ask_user": questions, "tool_call_id": dispatch.pause_tool_call_id},
            )
        )
        raw = await waiter()
        if raw is None:
            return None
        reply, answers = normalise_user_reply(raw)
        await self.stream.progress(
            "",
            source=SOURCE,
            stage=STAGE,
            metadata={
                "trace_kind": "user_reply",
                "ask_user_resolved": True,
                "ask_user_tool_call_id": dispatch.pause_tool_call_id,
                "reply_preview": reply[:200],
                **({"answers": answers} if answers else {}),
            },
        )
        if self.context.interaction.end_loop:
            return None
        return format_user_reply_body(reply, answers, questions)
