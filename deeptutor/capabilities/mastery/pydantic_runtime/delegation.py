"""Independent assessment through a hand-written, server-fed delegate tool."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from typing import Any, Protocol

from pydantic_ai import Agent, CancellationToken, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.settings import ModelSettings

from deeptutor.capabilities.mastery.pydantic_runtime.factory import RunBudget
from deeptutor.learning.semantic_assessment import Verdict


ASSESSMENT_TOOL_NAME = "grade_study_answer"
NOT_GRADED = "Not graded. No grade was saved."


class AssessmentStore(Protocol):
    """Server-owned reads and the single engine commit seam."""

    async def load_answer(self, turn_id: str) -> str: ...

    async def load_objective(self, objective_id: str) -> str: ...

    async def load_question_contract(self, objective_id: str) -> dict[str, Any]: ...

    async def load_equivalent_terms(self, objective_id: str) -> list[str]: ...

    async def commit_grade(self, turn_id: str, verdict: Verdict) -> str: ...


@dataclass(slots=True)
class StudyAssessment:
    """Everything the delegate needs; nothing comes from tutor prose."""

    store: AssessmentStore
    turn_id: str
    objective_id: str
    knowledge_bases: tuple[str, ...] = ()
    cancellation_token: CancellationToken | None = None


class ForceFirstToolCall(AbstractCapability):
    """Force one named tool before the tutor can write its feedback."""

    def __init__(self, tool_name: str, *, required: bool = True) -> None:
        self._tool_name = tool_name
        self._required = required

    def get_model_settings(self):
        def settings(ctx: RunContext) -> ModelSettings:
            if not self._required:
                return ModelSettings()
            returned = any(
                isinstance(part, ToolReturnPart) and part.tool_name == self._tool_name
                for message in ctx.messages
                if isinstance(message, ModelRequest)
                for part in message.parts
            )
            return ModelSettings() if returned else ModelSettings(tool_choice=[self._tool_name])

        return settings


def build_assessor_prompt(
    *,
    answer: str,
    objective: str,
    question_contract: dict[str, Any],
    equivalent_terms: list[str],
    knowledge_bases: tuple[str, ...],
) -> str:
    """Build the delegate's complete input without tutor or chat history."""

    return "\n\n".join(
        (
            "Grade one learner answer against one objective. Read only the "
            "knowledge bases named below. Propose a Verdict; the engine commits it.",
            f"Objective, verbatim:\n{objective}",
            f"Learner answer, verbatim:\n{answer}",
            "Stored question contract:\n"
            + json.dumps(question_contract, ensure_ascii=False, sort_keys=True),
            "Accepted equivalent terms:\n"
            + json.dumps(equivalent_terms, ensure_ascii=False),
            "Knowledge bases you may search:\n"
            + (", ".join(knowledge_bases) if knowledge_bases else "none"),
        )
    )


def attach_study_assessor(
    tutor: Agent[Any, Any],
    assessor: Agent[Any, Any],
    deps: StudyAssessment,
    budget: RunBudget,
) -> None:
    """Mount the one-call delegate on a tutor agent.

    The model supplies no arguments. A failed attempt is final for the turn.
    """

    attempted: set[str] = set()
    attempt_lock = asyncio.Lock()

    @tutor.tool(name=ASSESSMENT_TOOL_NAME, retries=0)
    async def grade_study_answer(ctx: RunContext[StudyAssessment]) -> str:
        """Grade the saved study answer once. Never request another attempt."""

        run_deps = deps
        async with attempt_lock:
            if run_deps.turn_id in attempted:
                return "Not graded. This answer already had one assessment attempt."
            attempted.add(run_deps.turn_id)
        try:
            answer = await run_deps.store.load_answer(run_deps.turn_id)
            objective = await run_deps.store.load_objective(run_deps.objective_id)
            contract = await run_deps.store.load_question_contract(run_deps.objective_id)
            terms = await run_deps.store.load_equivalent_terms(run_deps.objective_id)
            prompt = build_assessor_prompt(
                answer=answer,
                objective=objective,
                question_contract=contract,
                equivalent_terms=terms,
                knowledge_bases=run_deps.knowledge_bases,
            )
            result = await assessor.run(
                prompt,
                usage=ctx.usage,
                usage_limits=budget.usage_limits,
                timeout=budget.timeout,
                cancellation_token=run_deps.cancellation_token,
            )
            if not isinstance(result.output, Verdict):
                return NOT_GRADED
            return await run_deps.store.commit_grade(run_deps.turn_id, result.output)
        except Exception:
            # A failure is an outcome, not an instruction to the tutor model.
            return NOT_GRADED


__all__ = [
    "ASSESSMENT_TOOL_NAME",
    "NOT_GRADED",
    "AssessmentStore",
    "ForceFirstToolCall",
    "StudyAssessment",
    "attach_study_assessor",
    "build_assessor_prompt",
]
