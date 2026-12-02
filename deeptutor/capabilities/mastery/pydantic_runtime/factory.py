"""One construction point for every PydanticAI mastery agent."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
from typing import Any, Literal

from pydantic_ai import Agent, UsageLimits
from pydantic_ai.capabilities import Thinking
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai_harness import DetectLoops

from deeptutor.learning.semantic_assessment import Verdict


AgentRole = Literal["tutor", "assessor", "card_writer", "lesson"]
_PLACEHOLDER_SESSION = "__deeptutor_conversation__"
_GATEWAY_URL = "http://127.0.0.1:4000/v1"


@dataclass(frozen=True, slots=True)
class GatewaySettings:
    """Connection details for the existing local LiteLLM gateway."""

    base_url: str = _GATEWAY_URL
    api_key: str = field(default="", repr=False)

    @classmethod
    def from_runtime(cls) -> GatewaySettings:
        home = Path(os.environ.get("DEEPTUTOR_HOME", str(Path.home() / "deeptutor")))
        key_path = home / "litellm" / "proxy.key"
        key = key_path.read_text(encoding="utf-8").strip()
        if not key:
            raise RuntimeError("The LiteLLM gateway key is empty.")
        return cls(api_key=key)


@dataclass(frozen=True, slots=True)
class RunBudget:
    """The two independent limits for one agent run."""

    usage_limits: UsageLimits | None
    timeout: float


# The wall clock is the only guard. Counting tool calls or model requests stops
# a turn before it writes an answer: one preparation plus a few searches plus a
# final reply already exceeds a small limit. Agents still get DetectLoops, so an
# identical repeated tool call is caught without a numeric cap.
_BUDGETS: dict[AgentRole, RunBudget] = {
    "tutor": RunBudget(None, 300.0),
    "assessor": RunBudget(None, 180.0),
    "card_writer": RunBudget(None, 180.0),
    "lesson": RunBudget(None, 180.0),
}


def resolved_session_header(session_id: str, *, owner_id: str = "", workspace_id: str = "") -> str:
    """Return the gateway's required resolved session identity.

    This mirrors the existing OpenAI client's ``dt_`` header rule. A worker
    passes its own stable session name. The placeholder is never a valid
    learner or worker identity.
    """

    candidate = session_id.strip()
    if not candidate or candidate == _PLACEHOLDER_SESSION:
        raise ValueError("A resolved session id is required for a mastery agent.")
    identity = f"{owner_id}:{workspace_id}:{candidate}"
    return "dt_" + hashlib.sha256(identity.encode()).hexdigest()


class AgentFactory:
    """Build tutor, assessor, card-writer and lesson agents with one policy."""

    def __init__(
        self,
        gateway: GatewaySettings | None = None,
        *,
        tutor_model: str = "deeptutor-chat",
        worker_model: str = "deeptutor-worker",
    ) -> None:
        self._gateway = gateway
        self._tutor_model = tutor_model
        self._worker_model = worker_model

    @staticmethod
    def budget(role: AgentRole) -> RunBudget:
        return _BUDGETS[role]

    def build(
        self,
        role: AgentRole,
        *,
        session_id: str,
        instructions: str,
        owner_id: str = "",
        workspace_id: str = "",
        model: Model | None = None,
        extra_capabilities: Sequence[Any] = (),
    ) -> Agent[Any, Any]:
        """Build one agent. Tests inject ``TestModel`` or ``FunctionModel``."""

        if model is None:
            gateway = self._gateway or GatewaySettings.from_runtime()
            model_name = (
                self._tutor_model
                if role in {"tutor", "assessor", "lesson"}
                else self._worker_model
            )
            model = OpenAIChatModel(
                model_name,
                provider=OpenAIProvider(base_url=gateway.base_url, api_key=gateway.api_key),
                # This is a gateway alias. The SDK cannot infer Hy4's features
                # from its name. The gateway accepts max for this alias.
                profile=OpenAIModelProfile(
                    supports_thinking=True,
                    openai_supports_reasoning=True,
                    openai_chat_supports_max_reasoning_effort=True,
                    openai_reasoning_efforts=("none", "high", "max"),
                ),
                settings=ModelSettings(
                    extra_headers={
                        "x-opencode-session": resolved_session_header(
                            session_id, owner_id=owner_id, workspace_id=workspace_id
                        )
                    }
                ),
            )
        budget = self.budget(role)
        # The lesson agent selects sources, so it thinks at the same level as
        # the tutor and assessor. Only the card writer stays on a short,
        # unthinking structured pass.
        capabilities = [
            Thinking(effort=False if role == "card_writer" else "max"),
            DetectLoops(action="error"),
            *extra_capabilities,
        ]
        kwargs: dict[str, Any] = {
            "model": model,
            "name": f"mastery_{role}",
            "instructions": instructions,
            "capabilities": capabilities,
            "retries": 0,
            "model_settings": ModelSettings(
                first_event_timeout=20.0,
                request_timeout=budget.timeout,
                max_retries=0,
                parallel_tool_calls=False,
            ),
        }
        if role == "assessor":
            kwargs["output_type"] = Verdict
        return Agent(**kwargs)


__all__ = [
    "AgentFactory",
    "AgentRole",
    "GatewaySettings",
    "RunBudget",
    "resolved_session_header",
]
