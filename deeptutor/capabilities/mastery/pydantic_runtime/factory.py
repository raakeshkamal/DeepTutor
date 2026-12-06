"""One construction point for every PydanticAI mastery agent.

This module contains no model names, effort levels, timeouts, or capability
flags. It asks :mod:`deeptutor.inference_contract` to resolve a role and uses
whatever the validated ``inference.yaml`` declares.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import hashlib
from typing import Any, Literal

from pydantic_ai import Agent, UsageLimits
from pydantic_ai.capabilities import Thinking
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai_harness import DetectLoops

from deeptutor.inference_contract import ResolvedRole, get_inference_port
from deeptutor.learning.semantic_assessment import Verdict
from deeptutor.services.llm.inference_router import (
    ROUTER_BASE_URL,
    ROUTER_LOCAL_KEY,
    router_http_client,
)


# Agent roles are application concepts, not model decisions. The set stays in
# code; everything each role *means* is declared in inference.yaml.
AgentRole = Literal["tutor", "assessor", "card_writer", "lesson", "context_compactor"]


@dataclass(frozen=True, slots=True)
class GatewaySettings:
    """Where the model lives. LiteLLM runs in this process, so it is a name.

    No address and no credential travel here. The router client is bound to an
    in-memory transport, and `api_key` is a fixed non-secret marker that the
    OpenAI client requires but the router never checks.
    """

    base_url: str = field(default_factory=lambda: ROUTER_BASE_URL)
    api_key: str = field(default=ROUTER_LOCAL_KEY, repr=False)

    @classmethod
    def from_runtime(cls) -> GatewaySettings:
        return cls()


@dataclass(frozen=True, slots=True)
class RunBudget:
    """The two independent limits for one agent run."""

    usage_limits: UsageLimits | None
    timeout: float


def resolved_session_header(session_id: str, *, owner_id: str = "", workspace_id: str = "") -> str:
    """Return the gateway's required resolved session identity.

    This mirrors the existing OpenAI client's ``dt_`` header rule. A worker
    passes its own stable session name. The placeholder is never a valid
    learner or worker identity.
    """

    placeholder = get_inference_port().contract.session.placeholder
    candidate = session_id.strip()
    if not candidate or candidate == placeholder:
        raise ValueError("A resolved session id is required for a mastery agent.")
    identity = f"{owner_id}:{workspace_id}:{candidate}"
    return "dt_" + hashlib.sha256(identity.encode()).hexdigest()


def _profile_kwargs(resolved: ResolvedRole) -> dict[str, Any]:
    """Turn declared profile data into provider-model constructor arguments."""
    return {
        key: tuple(value) if isinstance(value, list) else value
        for key, value in resolved.profile.items()
    }


class AgentFactory:
    """Build tutor, assessor, card-writer and lesson agents from one contract."""

    def __init__(
        self,
        gateway: GatewaySettings | None = None,
        *,
        tutor_model: str | None = None,
        worker_model: str | None = None,
    ) -> None:
        self._gateway = gateway
        # Explicit overrides survive for out-of-tree callers. The defaults now
        # come from the role declaration, not from a Python literal.
        self._tutor_model = tutor_model
        self._worker_model = worker_model

    @staticmethod
    def budget(role: AgentRole) -> RunBudget:
        resolved = get_inference_port().resolve(role)
        # Usage limits are declared once for every role in the contract. An
        # empty declaration means the wall clock is the only guard.
        return RunBudget(None, resolved.timeout_seconds)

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
        max_output_tokens: int | None = None,
    ) -> Agent[Any, Any]:
        """Build one agent. Tests inject ``TestModel`` or ``FunctionModel``."""

        port = get_inference_port()
        resolved = port.resolve(role)
        request = port.contract.request
        session_spec = port.contract.session

        if model is None:
            gateway = self._gateway or GatewaySettings.from_runtime()
            # A legacy explicit override wins; otherwise the declared alias.
            override = (
                self._tutor_model
                if role in {"tutor", "assessor", "lesson", "context_compactor"}
                else self._worker_model
            )
            model = OpenAIChatModel(
                override or resolved.alias,
                provider=OpenAIProvider(
                    base_url=gateway.base_url,
                    api_key=gateway.api_key,
                    # The transport hands every request straight to the
                    # in-process LiteLLM router; no socket is opened.
                    http_client=router_http_client(),
                ),
                profile=OpenAIModelProfile(**_profile_kwargs(resolved)),
                settings=ModelSettings(
                    extra_headers={
                        session_spec.header: resolved_session_header(
                            session_id, owner_id=owner_id, workspace_id=workspace_id
                        )
                    }
                ),
            )
        budget = self.budget(role)
        capabilities = [
            Thinking(effort=resolved.thinking),
            DetectLoops(action="error"),
            *extra_capabilities,
        ]
        model_settings: dict[str, Any] = {
            "first_event_timeout": resolved.first_event_timeout_seconds,
            "request_timeout": budget.timeout,
            "max_retries": request.max_retries,
            "parallel_tool_calls": request.parallel_tool_calls,
        }
        output_limit = (
            max_output_tokens
            if max_output_tokens is not None
            else resolved.max_output_tokens
        )
        if output_limit is not None:
            model_settings["max_tokens"] = output_limit
        kwargs: dict[str, Any] = {
            "model": model,
            "name": f"mastery_{role}",
            "instructions": instructions,
            "capabilities": capabilities,
            "retries": request.retries,
            "model_settings": ModelSettings(**model_settings),
        }
        if role == "assessor":
            kwargs["output_type"] = Verdict
        elif role == "context_compactor":
            from deeptutor.capabilities.mastery.pydantic_runtime.context_compactor import (
                MemorySnapshot,
            )

            kwargs["output_type"] = MemorySnapshot
        return Agent(**kwargs)


__all__ = [
    "AgentFactory",
    "AgentRole",
    "GatewaySettings",
    "RunBudget",
    "resolved_session_header",
]
