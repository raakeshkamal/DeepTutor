"""The one declarative contract for model inference in DeepTutor.

Application code names a *role* (``tutor``, ``assessor``, ``card_writer``,
``lesson``) and never names a model, a thinking effort, a provider capability,
a timeout, or a credential. Every one of those decisions lives in
``inference.yaml``.

The module gives you four things:

* A strict, typed Python definition of the YAML document (Pydantic ``BaseModel``
  with ``extra="forbid"``), plus a JSON Schema export for CI.
* ``InferencePort``, the black box interface the application depends on.
* ``ContractInferencePort``, the one implementation, which resolves a role into
  a validated ``ResolvedRole`` and checks capabilities before any request.
* ``ContractError`` for a bad or unsupported configuration. It fails at load
  time, never mid-turn.

The ``router`` block is handed to ``litellm.Router`` unchanged. This module
never interprets it, so adding a provider or a deployment is a YAML edit.

Environment variables are expanded with ``${NAME}``. A missing variable is a
configuration error. Secrets stay out of the YAML file: the ``secrets`` block
names each environment variable and where its value comes from at runtime, and
the loader copies that value into the process environment before expanding.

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
SUPPORTED_SCHEMA_VERSION = 2
HOME_ENV = "DEEPTUTOR_HOME"

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_INDEXED = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\[([^\]]+)\]$")
# Canonical order for effort rounding. A declared level outside this list
# still resolves exactly; only unknown requests need a direction.
_EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


class ContractError(RuntimeError):
    """The inference contract is invalid, missing, or internally inconsistent."""


class _Strict(BaseModel):
    """Reject typos. An unknown key is a config error, not a silent default."""

    model_config = ConfigDict(extra="forbid")


class SessionSpec(_Strict):
    """The one identity header the router forwards upstream per conversation."""

    header: str
    placeholder: str


class AttributionSpec(_Strict):
    """The one OpenRouter attribution sent on chat, embedding, and rerank calls."""

    referer: str
    title: str


class ModelPriceSpec(_Strict):
    """USD price per million tokens for one deployment alias (LEAR-117)."""

    input_per_million: float = Field(ge=0)
    output_per_million: float = Field(ge=0)
    cache_read_per_million: float = Field(default=0.0, ge=0)


class PricingSpec(_Strict):
    """Per-alias price table used to cost ledger rows when the provider
    response carries no cost of its own. Keyed by deployment model_name."""

    models: dict[str, ModelPriceSpec] = Field(default_factory=dict)


class SecretSource(_Strict):
    """One place a credential may come from. The first that yields wins."""

    env: str | None = None
    # Relative to ``DEEPTUTOR_HOME`` unless absolute or ``~``-prefixed.
    file: str | None = None
    # Dotted JSON path. ``list[name]`` selects the element whose ``id`` is name.
    path: str | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> SecretSource:
        if self.env and (self.file or self.path):
            raise ValueError("A secret source names either `env` or `file`+`path`, not both.")
        if bool(self.file) != bool(self.path):
            raise ValueError("A `file` secret source also needs a `path`.")
        if not (self.env or self.file):
            raise ValueError("A secret source needs `env` or `file`+`path`.")
        return self


class SecretSpec(_Strict):
    """One environment variable the contract reads, and its runtime sources."""

    env: str
    sources: tuple[SecretSource, ...] = ()


class DeploymentSpec(_Strict):
    """One ``model_list`` entry, passed to ``litellm.Router`` unchanged."""

    model_name: str
    litellm_params: dict[str, Any] = Field(default_factory=dict)
    model_info: dict[str, Any] = Field(default_factory=dict)


class RouterSpec(_Strict):
    """What the in-process router may serve and how it behaves."""

    deployments: tuple[DeploymentSpec, ...] = ()
    # Handed to ``litellm.Router(**settings)``. Keeping the fallbacks here
    # means the fallback exists only while YAML declares it.
    settings: dict[str, Any] = Field(default_factory=dict)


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


class RerankSpec(_Strict):
    """A hosted rerank endpoint used when a model name carries a vendor slash."""

    model: str
    base_url: str
    # The environment variable the rerank call authenticates with. It is
    # resolved through `secrets`, so code never names a provider.
    api_key_env: str
    timeout_seconds: float = Field(default=20.0, gt=0)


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
    # The model that must not receive an effort level while it is off.
    flash_model: str = ""
    # Providers that take a neutral reasoning object instead of a top-level
    # reasoning_effort. Declared as data so no module names a vendor.
    reasoning_object_providers: tuple[str, ...] = ()
    provider_styles: dict[str, str] = Field(default_factory=dict)
    provider_reasoning_patterns: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    default_off_patterns: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    minimal_not_off_patterns: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    custom_model_thinking_styles: tuple[ThinkingStyleSpec, ...] = ()
    disabled_by_default_models: tuple[str, ...] = ()
    disabled_by_default: tuple[tuple[str, str], ...] = ()


class InferenceContract(_Strict):
    schema_version: int = Field(default=SUPPORTED_SCHEMA_VERSION, ge=1)
    session: SessionSpec
    # Optional for runtime override files written before LEAR-85. The shipped
    # inference.yaml always declares the block; rerank and the direct HTTP
    # client read attribution from here instead of naming a referer.
    attribution: AttributionSpec = Field(
        default_factory=lambda: AttributionSpec(
            referer="https://github.com/raakeshkamal/DeepTutor",
            title="DeepTutor",
        )
    )
    # Optional for override files written before LEAR-117; deployments
    # without a price simply record no cost.
    pricing: PricingSpec = Field(default_factory=PricingSpec)
    secrets: tuple[SecretSpec, ...] = ()
    router: RouterSpec
    aliases: dict[str, AliasSpec]
    roles: dict[str, RoleSpec]
    request: RequestSpec = Field(default_factory=RequestSpec)
    # Optional: a deployment with no hosted reranker omits this block and only
    # local cross-encoders remain usable.
    rerank: RerankSpec | None = None
    provider_thinking: ProviderThinkingSpec = Field(default_factory=ProviderThinkingSpec)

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

        served = [deployment.model_name for deployment in self.router.deployments]
        duplicates = {name for name in served if served.count(name) > 1}
        if duplicates:
            raise ValueError(
                f"router.deployments repeats model_name {sorted(duplicates)}; "
                "declare one entry per deployment instead."
            )
        for alias in self.aliases:
            if alias not in served:
                raise ValueError(
                    f"aliases.{alias} has no router.deployments entry with that model_name."
                )
        for name in served:
            if name not in self.aliases:
                raise ValueError(
                    f"router.deployments declares {name!r}, which is not an alias. "
                    "Declare its capabilities under aliases first."
                )

        fallbacks = self.router.settings.get("fallbacks")
        if fallbacks is None:
            fallbacks = []
        if not isinstance(fallbacks, list):
            raise ValueError("router.settings.fallbacks must be a list of single-key maps.")
        for rule in fallbacks:
            if not isinstance(rule, dict) or len(rule) != 1:
                raise ValueError(
                    "Each router.settings.fallbacks entry maps one model group to a list."
                )
            for source, targets in rule.items():
                if source not in self.aliases:
                    raise ValueError(f"router.settings.fallbacks names unknown group {source!r}.")
                if not isinstance(targets, list):
                    raise ValueError(f"Fallback targets for {source!r} must be a list.")
                for target in targets:
                    if target not in self.aliases:
                        raise ValueError(
                            f"router.settings.fallbacks sends {source!r} to {target!r}, "
                            "which is not a declared alias."
                        )

        for alias in self.pricing.models:
            if alias not in self.aliases:
                raise ValueError(
                    f"pricing.models names {alias!r}, which is not a declared alias."
                )
        declared_secrets = {secret.env for secret in self.secrets}
        if self.rerank is not None and self.rerank.api_key_env not in declared_secrets:
            raise ValueError(
                f"rerank.api_key_env names {self.rerank.api_key_env!r}, "
                "which is not declared under secrets."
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

    def resolve(self, role: str) -> ResolvedRole: ...

    def supports(self, alias: str, capability: str) -> bool: ...


class ContractInferencePort:
    """Resolve a role against the declared capabilities, then hand back data."""

    def __init__(self, contract: InferenceContract) -> None:
        self._contract = contract

    @property
    def contract(self) -> InferenceContract:
        return self._contract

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


def _expand(
    value: Any,
    secrets: Mapping[str, str] | None = None,
    path: str = "",
    defer_names: frozenset[str] = frozenset(),
) -> Any:
    """Expand ${NAME} recursively. A missing variable is a loud failure.

    Lookup order is the process environment first, then the resolved
    secret values from resolve_secrets. Nothing is copied into
    os.environ (LEAR-105); expansion is where file-sourced credentials
    enter deployment params, as literal values. Names in ``defer_names``
    that resolve nowhere stay literal: deployment credentials expand
    only when a model is first used (LEAR-84), so loading the contract
    for its shape never needs a key present.
    """
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name in os.environ:
                return os.environ[name]
            if secrets and name in secrets:
                return secrets[name]
            if name in defer_names:
                return match.group(0)
            raise ContractError(
                f"inference.yaml needs environment variable {name!r} at {path or 'root'}."
            )
        return _ENV_REF.sub(replace, value)
    if isinstance(value, dict):
        return {key: _expand(item, secrets, f"{path}.{key}" if path else str(key), defer_names) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand(item, secrets, f"{path}[{index}]", defer_names) for index, item in enumerate(value)]
    return value


def _runtime_file(name: str) -> Path:
    """Resolve a secret source file: absolute, ``~``-prefixed, or runtime-home."""
    candidate = Path(name).expanduser()
    if candidate.is_absolute():
        return candidate
    home = os.environ.get(HOME_ENV, "").strip() or str(Path.home() / "deeptutor")
    return Path(home).expanduser() / candidate


def _walk(document: Any, path: str) -> str:
    """Read one dotted JSON path. ``list[name]`` selects an element by its id."""
    node = document
    for step in path.split("."):
        indexed = _INDEXED.match(step)
        key = indexed.group(1) if indexed else step
        if isinstance(node, dict):
            node = node.get(key)
        elif isinstance(node, list):
            node = next(
                (item for item in node if isinstance(item, dict) and item.get("id") == key),
                None,
            )
        else:
            return ""
        if indexed:
            wanted = indexed.group(2)
            if not isinstance(node, list):
                return ""
            node = next(
                (item for item in node if isinstance(item, dict) and item.get("id") == wanted),
                None,
            )
        if node is None:
            return ""
    return str(node).strip() if isinstance(node, (str, int, float)) else ""


def _resolve_secret_sources(sources: Any) -> str:
    """First non-empty value across one secret's declared sources."""
    for source in sources or ():
        if not isinstance(source, dict):
            continue
        value = ""
        if source.get("env"):
            value = os.environ.get(str(source["env"]), "").strip()
        elif source.get("file") and source.get("path"):
            try:
                text = _runtime_file(str(source["file"])).read_text(encoding="utf-8")
                value = _walk(json.loads(text), str(source["path"]))
            except (OSError, ValueError):
                value = ""
        if value:
            return value
    return ""


def resolve_secrets(raw: Mapping[str, Any]) -> dict[str, str]:
    """Resolve each declared credential to its value, in priority order.

    Runs before ``${NAME}`` expansion, which substitutes from the
    returned mapping. Nothing is copied into os.environ (LEAR-105):
    a credential with no available source stays unresolved, and
    expansion then fails with the variable's name. Other readers ask
    secret_value() by name instead of reading a primed environment.
    """
    resolved: dict[str, str] = {}
    for entry in raw.get("secrets") or ():
        if not isinstance(entry, dict):
            continue
        target = str(entry.get("env") or "").strip()
        if not target:
            continue
        value = _resolve_secret_sources(entry.get("sources") or ())
        if value:
            resolved[target] = value
    return resolved


def secret_value(name: str) -> str:
    """One declared credential by name, resolved on demand (LEAR-105)."""
    direct = os.environ.get(name, "").strip()
    if direct:
        return direct
    try:
        contract = get_inference_port().contract
    except Exception:
        return ""
    for spec in contract.secrets:
        if spec.env == name:
            return _resolve_secret_sources(
                [source.model_dump() for source in spec.sources]
            )
    return ""


def contract_candidates() -> list[Path]:
    """Resolution order: explicit path, runtime home override, shipped default."""
    candidates: list[Path] = []
    explicit = os.environ.get(CONTRACT_PATH_ENV, "").strip()
    if explicit:
        candidates.append(Path(explicit).expanduser())
    home = os.environ.get(HOME_ENV, "").strip()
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
    declared_secrets = frozenset(
        str(entry.get("env"))
        for entry in raw.get("secrets") or ()
        if isinstance(entry, dict) and entry.get("env")
    )
    try:
        # Declared credentials stay literal until first model use
        # (LEAR-84): loading the contract reads no secret files and
        # needs no key present. expanded_model_list resolves them when
        # the router is built.
        return InferenceContract.model_validate(
            _expand(raw, None, defer_names=declared_secrets)
        )
    except ValueError as exc:
        raise ContractError(f"Invalid inference contract {file}: {exc}") from exc


def expanded_model_list(contract: InferenceContract) -> list[dict[str, Any]]:
    """Router model_list with credentials substituted at first use (LEAR-84).

    Secret-backed references stay literal in the loaded contract so
    importing and reading configuration never needs a key. Building the
    router is the first model use, so expansion — and the loud failure
    for a missing credential — happens here instead.
    """
    secrets: dict[str, str] = {}
    for spec in contract.secrets:
        value = _resolve_secret_sources([source.model_dump() for source in spec.sources])
        if value:
            secrets[spec.env] = value
    return [
        {
            "model_name": deployment.model_name,
            "litellm_params": _expand(dict(deployment.litellm_params), secrets),
            "model_info": dict(deployment.model_info),
        }
        for deployment in contract.router.deployments
    ]


def load_contract(path: str | Path | None = None) -> InferenceContract:
    """Load and validate the contract. Raises ``ContractError`` on any problem."""
    explicit = path is not None or bool(os.environ.get(CONTRACT_PATH_ENV, "").strip())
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
            # A contract the operator pointed at is never silently replaced by
            # another file. Only the runtime-home override may fall through.
            if explicit:
                raise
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
        "inference contract: OK "
        f"(schema {contract.schema_version}, "
        f"{len(contract.router.deployments)} deployments, "
        f"{len(contract.aliases)} aliases, {len(contract.roles)} roles)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
