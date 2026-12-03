"""The one declarative contract for model inference in DeepTutor.

Application code names a *role* (``tutor``, ``assessor``, ``card_writer``,
``lesson``) and never names a model, a thinking effort, a provider capability,
a timeout, or a gateway header. Every one of those decisions lives in
``inference.yaml``.

The module gives you four things:

* A strict, typed Python definition of the YAML document (Pydantic ``BaseModel``
  with ``extra="forbid"``), plus a JSON Schema export for CI.
* ``InferencePort``, the black box interface the application depends on.
* ``ContractInferencePort``, the one implementation, which resolves a role into
  a validated ``ResolvedRole`` and checks capabilities before any request.
* ``ContractError`` for a bad or unsupported configuration. It fails at load
  time, never mid-turn.

Environment variables are expanded with ``${NAME}``. A missing variable is a
configuration error. Secrets stay in the environment, never in the YAML file.

CLI::

    python -m deeptutor.inference_contract --check
    python -m deeptutor.inference_contract --schema > inference.schema.json
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import sys
from typing import Any, Literal, Mapping, Protocol, Sequence, runtime_checkable

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_FILENAME = "inference.yaml"
CONTRACT_PATH_ENV = "DEEPTUTOR_INFERENCE_CONFIG"
SUPPORTED_SCHEMA_VERSION = 1

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Canonical order for effort rounding. A declared level outside this list
# still resolves exactly; only unknown requests need a direction.
_EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


class ContractError(RuntimeError):
    """The inference contract is invalid, missing, or internally inconsistent."""


class _Strict(BaseModel):
    """Reject typos. An unknown key is a config error, not a silent default."""

    model_config = ConfigDict(extra="forbid")


class GatewaySpec(_Strict):
    base_url: str
    api_key_file: str
    chat_completions_path: str = "/chat/completions"
    session_header: str
    session_placeholder: str
    referer_header: str
    referer_value: str
    title_header: str
    title_value: str


class PortSpec(_Strict):
    path: str
    streaming: bool = False


class AliasSpec(_Strict):
    capabilities: tuple[str, ...] = ()
    reasoning_effort_levels: tuple[str, ...] = ()
    context_window: int | None = None
    profile: dict[str, Any] = Field(default_factory=dict)
    custom_parameters: dict[str, Any] = Field(default_factory=dict)


class RoleSpec(_Strict):
    alias: str
    thinking: bool | str = False
    timeout_seconds: float = Field(gt=0)
    first_event_timeout_seconds: float = Field(default=20.0, gt=0)
    # Ceiling only. PydanticAI settings map this to max_tokens.
    max_output_tokens: int | None = Field(default=None, gt=0)


class RequestSpec(_Strict):
    max_retries: int = Field(default=0, ge=0)
    parallel_tool_calls: bool = False
    retries: int = Field(default=0, ge=0)
    effort_fallback: Literal["reject", "down"] = "reject"


class DecisionSpec(_Strict):
    model: str
    # One number decides: the probability that the source pages state the fact
    # the quiz answer key claims. No rubric and no second confidence gate.
    accept_probability: float = Field(default=0.65, gt=0, le=1)
    timeout_seconds: float = Field(default=20.0, gt=0)
    settings_filename: str
    max_source_pages: int = Field(default=6, ge=1)


class ThinkingStyleSpec(_Strict):
    patterns: tuple[str, ...]
    style: str


class ProviderThinkingSpec(_Strict):
    retry_reasoning_effort: str = "low"
    off_efforts: tuple[str, ...] = ("none", "minimal", "minimum")
    effort_levels: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")
    default_inferred_effort: str = "high"
    minimax_models: tuple[str, ...] = ()
    minimax_base_model: str = ""
    openrouter_flash_model: str = ""
    provider_styles: dict[str, str] = Field(default_factory=dict)
    provider_reasoning_patterns: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    default_off_patterns: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    minimal_not_off_patterns: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    custom_model_thinking_styles: tuple[ThinkingStyleSpec, ...] = ()
    disabled_by_default_models: tuple[str, ...] = ()
    disabled_by_default: tuple[tuple[str, str], ...] = ()


class ProxySpec(_Strict):
    go_model_names: tuple[str, ...] = ()
    go_api_base_prefix: str = ""
    request_side_status: tuple[int, ...] = ()
    primary_model_group: str = ""
    session_aliases: tuple[str, ...] = ()
    session_header: str = ""
    session_placeholder: str = ""
    go_route_host: str = ""
    openrouter_route_host: str = ""
    go_model_id_prefixes: tuple[str, ...] = ()
    openrouter_model_id_prefixes: tuple[str, ...] = ()
    openrouter_provider_name: str = ""
    user_agent: str = ""


class CatalogSpec(_Strict):
    chat_profile_name: str
    chat_model_name: str
    task_profile_name: str
    task_model_name: str
    task_model_route: str
    chat_vision: bool = True
    chat_context_window: int
    chat_reasoning_effort: str
    chat_alias: str
    openrouter_alias: str
    legacy_openrouter_model: str
    litellm_connection_id: str
    placeholder_session: str


class EmbeddingSpec(_Strict):
    model: str
    dimension: int = Field(gt=0)
    endpoint: str
    alias: str


class InferenceContract(_Strict):
    schema_version: int = Field(default=SUPPORTED_SCHEMA_VERSION, ge=1)
    gateway: GatewaySpec
    ports: dict[str, PortSpec] = Field(default_factory=dict)
    aliases: dict[str, AliasSpec]
    roles: dict[str, RoleSpec]
    request: RequestSpec = Field(default_factory=RequestSpec)
    decision: DecisionSpec
    provider_thinking: ProviderThinkingSpec = Field(default_factory=ProviderThinkingSpec)
    proxy: ProxySpec = Field(default_factory=ProxySpec)
    catalog: CatalogSpec
    embedding: EmbeddingSpec

    @model_validator(mode="after")
    def _check_references(self) -> InferenceContract:
        if self.schema_version != SUPPORTED_SCHEMA_VERSION:
            raise ValueError(
                f"Unsupported schema_version {self.schema_version}; "
                f"this build reads version {SUPPORTED_SCHEMA_VERSION}."
            )
        for role_name, role in self.roles.items():
            if role.alias not in self.aliases:
                raise ValueError(
                    f"roles.{role_name}.alias names {role.alias!r}, "
                    "which is not declared in aliases."
                )
        return self


@dataclass(frozen=True, slots=True)
class ResolvedRole:
    """Everything an application needs to run one named role."""

    name: str
    alias: str
    thinking: bool | str
    timeout_seconds: float
    first_event_timeout_seconds: float
    capabilities: tuple[str, ...]
    profile: Mapping[str, Any]
    custom_parameters: Mapping[str, Any]
    max_output_tokens: int | None = None


@runtime_checkable
class InferencePort(Protocol):
    """The black box. Application code depends on this, not on a provider."""

    @property
    def contract(self) -> InferenceContract: ...

    @property
    def base_url(self) -> str: ...

    def resolve(self, role: str) -> ResolvedRole: ...

    def endpoint(self, port: str = "chat") -> str: ...

    def supports(self, alias: str, capability: str) -> bool: ...


class ContractInferencePort:
    """Resolve a role against the declared capabilities, then hand back data."""

    def __init__(self, contract: InferenceContract) -> None:
        self._contract = contract

    @property
    def contract(self) -> InferenceContract:
        return self._contract

    @property
    def base_url(self) -> str:
        return self._contract.gateway.base_url

    def supports(self, alias: str, capability: str) -> bool:
        try:
            return capability in self._contract.aliases[alias].capabilities
        except KeyError as exc:
            raise ContractError(f"Unknown alias {alias!r}.") from exc

    def resolve(self, role: str) -> ResolvedRole:
        spec = self._contract.roles.get(role)
        if spec is None:
            raise ContractError(f"Unknown role {role!r}; declare it in inference.yaml.")
        alias = self._contract.aliases[spec.alias]

        thinking: bool | str = spec.thinking
        if isinstance(thinking, str) and alias.reasoning_effort_levels:
            if thinking not in alias.reasoning_effort_levels:
                thinking = self._fallback_effort(thinking, alias.reasoning_effort_levels, role)

        return ResolvedRole(
            name=role,
            alias=spec.alias,
            thinking=thinking,
            timeout_seconds=spec.timeout_seconds,
            first_event_timeout_seconds=spec.first_event_timeout_seconds,
            capabilities=tuple(alias.capabilities),
            profile=dict(alias.profile),
            custom_parameters=dict(alias.custom_parameters),
            max_output_tokens=spec.max_output_tokens,
        )

    def _fallback_effort(self, requested: str, declared: Sequence[str], role: str) -> str:
        policy = self._contract.request.effort_fallback
        if policy == "reject":
            raise ContractError(
                f"roles.{role}.thinking asks for {requested!r}, but alias "
                f"{self._contract.roles[role].alias!r} declares only "
                f"{list(declared)}. Set effort_fallback: down to round instead."
            )
        allowed = {(level, _EFFORT_ORDER.index(level)) for level in declared if level in _EFFORT_ORDER}
        if requested not in _EFFORT_ORDER or not allowed:
            raise ContractError(f"Cannot round effort {requested!r} into {list(declared)}.")
        target = _EFFORT_ORDER.index(requested)
        lower = [level for level, index in allowed if index <= target]
        if not lower:
            raise ContractError(f"No declared effort at or below {requested!r} in {list(declared)}.")
        return max(lower, key=lambda level: _EFFORT_ORDER.index(level))

    def endpoint(self, port: str = "chat") -> str:
        spec = self._contract.ports.get(port)
        if spec is None:
            raise ContractError(f"Unknown port {port!r}; declare it in inference.yaml.")
        return self._contract.gateway.base_url.rstrip("/") + spec.path


def _expand(value: Any, path: str = "") -> Any:
    """Expand ${NAME} recursively. A missing variable is a loud failure."""
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in os.environ:
                raise ContractError(
                    f"inference.yaml needs environment variable {name!r} at {path or 'root'}."
                )
            return os.environ[name]
        return _ENV_REF.sub(replace, value)
    if isinstance(value, dict):
        return {key: _expand(item, f"{path}.{key}" if path else str(key)) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand(item, f"{path}[{index}]") for index, item in enumerate(value)]
    return value


def contract_candidates() -> list[Path]:
    """Resolution order: explicit path, runtime home override, shipped default."""
    candidates: list[Path] = []
    explicit = os.environ.get(CONTRACT_PATH_ENV, "").strip()
    if explicit:
        candidates.append(Path(explicit).expanduser())
    home = os.environ.get("DEEPTUTOR_HOME", "").strip()
    if home:
        candidates.append(Path(home).expanduser() / "data" / "user" / "settings" / CONTRACT_FILENAME)
    # Beside this module, so ``pip install deeptutor`` ships the default too.
    candidates.append(Path(__file__).with_name(CONTRACT_FILENAME))
    return candidates


@lru_cache(maxsize=8)
def _load_path(path: str, stamp: tuple[int, int]) -> InferenceContract:
    del stamp  # included in the key so an edited file is re-read
    file = Path(path)
    try:
        raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ContractError(f"Cannot read inference contract {file}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ContractError(f"Inference contract {file} must be a YAML mapping.")
    try:
        return InferenceContract.model_validate(_expand(raw))
    except ValueError as exc:
        raise ContractError(f"Invalid inference contract {file}: {exc}") from exc


def load_contract(path: str | Path | None = None) -> InferenceContract:
    """Load and validate the contract. Raises ``ContractError`` on any problem."""
    if path is not None:
        candidates = [Path(path)]
    else:
        candidates = contract_candidates()
    first_error = ""
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            stat = candidate.stat()
            return _load_path(str(candidate.resolve()), (stat.st_mtime_ns, stat.st_size))
        except ContractError as exc:
            if not first_error:
                first_error = str(exc)
    raise ContractError(
        first_error or f"No inference.yaml found; looked in {[str(p) for p in candidates]}."
    )


@lru_cache(maxsize=1)
def get_inference_port() -> InferencePort:
    """The process-wide port. Tests may clear this cache to swap a config."""
    return ContractInferencePort(load_contract())


def contract_json_schema() -> dict[str, Any]:
    """Export the schema for offline CI validation of config files."""
    return InferenceContract.model_json_schema()


def _main(argv: Sequence[str]) -> int:
    if "--schema" in argv:
        print(json.dumps(contract_json_schema(), indent=2, sort_keys=True))
        return 0
    try:
        contract = load_contract()
    except ContractError as exc:
        print(f"inference contract: FAIL: {exc}", file=sys.stderr)
        return 1
    print(
        f"inference contract: OK (version {contract.schema_version}, "
        f"{len(contract.aliases)} aliases, {len(contract.roles)} roles, "
        f"{len(contract.ports)} ports)"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - small CLI surface
    raise SystemExit(_main(sys.argv[1:]))


__all__ = [
    "AliasSpec",
    "CatalogSpec",
    "ContractError",
    "ContractInferencePort",
    "DecisionSpec",
    "EmbeddingSpec",
    "GatewaySpec",
    "InferenceContract",
    "InferencePort",
    "PortSpec",
    "ProviderThinkingSpec",
    "ProxySpec",
    "RequestSpec",
    "ResolvedRole",
    "RoleSpec",
    "contract_json_schema",
    "get_inference_port",
    "load_contract",
]
