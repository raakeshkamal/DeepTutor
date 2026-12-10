"""Reasoning/thinking parameters for OpenAI-compatible provider calls."""

from __future__ import annotations

from typing import Any

from deeptutor.inference_contract import get_inference_port

# Every model-family decision is declared in inference.yaml. Only the wire
# shapes (how a style name becomes a provider payload) stay as code below.
# The tables load lazily on first use (LEAR-84): importing this module
# must not load the contract or resolve any secret, so test collection
# works with no router key set. External importers still get plain
# module constants through __getattr__ below.
_TABLES = None
_TABLES_LOADED = False
RETRY_REASONING_EFFORT: str
_THINKING_OFF_EFFORTS: frozenset[str]
_EFFORT_LEVELS: frozenset[str]
_PROVIDER_THINKING_STYLES: dict[str, str]
_PROVIDER_REASONING_PATTERNS: dict[str, tuple[str, ...]]
_PROVIDER_DEFAULT_OFF_PATTERNS: dict[str, tuple[str, ...]]
_MINIMAL_NOT_OFF_PATTERNS: dict[str, tuple[str, ...]]
_CUSTOM_MODEL_THINKING_STYLES: tuple[tuple[tuple[str, ...], str], ...]
_THINKING_DISABLED_BY_DEFAULT_MODELS: tuple[str, ...]
_THINKING_DISABLED_BY_DEFAULT: tuple[tuple[str, str], ...]

_LAZY_CONSTANTS = frozenset({
    "RETRY_REASONING_EFFORT",
    "_THINKING_OFF_EFFORTS",
    "_EFFORT_LEVELS",
    "_PROVIDER_THINKING_STYLES",
    "_PROVIDER_REASONING_PATTERNS",
    "_PROVIDER_DEFAULT_OFF_PATTERNS",
    "_MINIMAL_NOT_OFF_PATTERNS",
    "_CUSTOM_MODEL_THINKING_STYLES",
    "_THINKING_DISABLED_BY_DEFAULT_MODELS",
    "_THINKING_DISABLED_BY_DEFAULT",
})


def _load_tables() -> None:
    global _TABLES, _TABLES_LOADED
    global RETRY_REASONING_EFFORT, _THINKING_OFF_EFFORTS, _EFFORT_LEVELS
    global _PROVIDER_THINKING_STYLES, _PROVIDER_REASONING_PATTERNS
    global _PROVIDER_DEFAULT_OFF_PATTERNS, _MINIMAL_NOT_OFF_PATTERNS
    global _CUSTOM_MODEL_THINKING_STYLES, _THINKING_DISABLED_BY_DEFAULT_MODELS
    global _THINKING_DISABLED_BY_DEFAULT
    if _TABLES_LOADED:
        return
    _TABLES = get_inference_port().contract.provider_thinking
    RETRY_REASONING_EFFORT = _TABLES.retry_reasoning_effort
    _THINKING_OFF_EFFORTS = frozenset(_TABLES.off_efforts)
    _EFFORT_LEVELS = frozenset(_TABLES.effort_levels)
    _PROVIDER_THINKING_STYLES = dict(_TABLES.provider_styles)
    _PROVIDER_REASONING_PATTERNS = {
        name: tuple(patterns) for name, patterns in _TABLES.provider_reasoning_patterns.items()
    }
    _PROVIDER_DEFAULT_OFF_PATTERNS = {
        name: tuple(patterns) for name, patterns in _TABLES.default_off_patterns.items()
    }
    _MINIMAL_NOT_OFF_PATTERNS = {
        name: tuple(patterns) for name, patterns in _TABLES.minimal_not_off_patterns.items()
    }
    _CUSTOM_MODEL_THINKING_STYLES = tuple(
        (tuple(entry.patterns), entry.style) for entry in _TABLES.custom_model_thinking_styles
    )
    _THINKING_DISABLED_BY_DEFAULT_MODELS = tuple(_TABLES.disabled_by_default_models)
    _THINKING_DISABLED_BY_DEFAULT = tuple(
        (provider, model) for provider, model in _TABLES.disabled_by_default
    )
    _TABLES_LOADED = True


def __getattr__(name: str) -> Any:
    if name in _LAZY_CONSTANTS:
        _load_tables()
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_THINKING_STYLE_MAP = {
    "thinking_type": lambda enabled: {"thinking": {"type": "enabled" if enabled else "disabled"}},
    "enable_thinking": lambda enabled: {"enable_thinking": enabled},
    "reasoning_split": lambda enabled: {"reasoning_split": enabled},
}


def minimax_reasoning_kwargs(
    model: str, effort: str, *, anthropic: bool = False
) -> dict[str, Any] | None:
    """Map current MiniMax models without changing saved legacy/custom requests.

    See https://platform.minimax.io/docs/api-reference/text-openai-api and
    https://platform.minimax.io/docs/api-reference/text-anthropic-api.
    """
    _load_tables()
    name = model.lower()
    if name not in set(_TABLES.minimax_models):
        return None
    if name == _TABLES.minimax_base_model:
        if not effort and not anthropic:
            # Omission retains each protocol's own default, including when an
            # agentic OpenAI facade forwards this request to Anthropic Messages.
            return {}
        enabled = effort not in _THINKING_OFF_EFFORTS if effort else not anthropic
        thinking = {"type": "adaptive" if enabled else "disabled"}
        return {"thinking": thinking} if anthropic else {"extra_body": {"thinking": thinking}}
    # Flash always uses adaptive reasoning. Saved off/binary values fall back
    # to the vendor default effort rather than sending an unsupported mode.
    thinking = {"type": "adaptive"}
    result: dict[str, Any] = (
        {"thinking": thinking}
        if anthropic
        else {"extra_body": {"thinking": thinking, "reasoning_split": True}}
    )
    if effort in _EFFORT_LEVELS:
        if anthropic:
            result["output_config"] = {"effort": effort}
        else:
            result["reasoning_effort"] = effort
    return result


def _spec_name(spec: Any, binding: str | None) -> str:
    return str(getattr(spec, "name", None) or binding or "").strip().lower()


def _matches(model_name: str, patterns: tuple[str, ...]) -> bool:
    model_lower = model_name.lower()
    return any(pattern.lower() in model_lower for pattern in patterns)


def _custom_thinking_style(model_name: str) -> tuple[str, tuple[str, ...]]:
    for patterns, style in _CUSTOM_MODEL_THINKING_STYLES:
        if _matches(model_name, patterns):
            return style, patterns
    # A model listed as thinking-off needs a style to express that in, but it
    # must NOT inherit the high-effort patterns used by pro/reasoner.
    if any(pattern in model_name.lower() for pattern in _THINKING_DISABLED_BY_DEFAULT_MODELS):
        return "thinking_type", ()
    return "", ()


def _disable_thinking_by_default(provider_name: str, model_name: str) -> bool:
    normalized = model_name.strip().lower()
    if any(pattern in normalized for pattern in _THINKING_DISABLED_BY_DEFAULT_MODELS):
        return True
    return any(
        provider_name == provider and pattern in normalized
        for provider, pattern in _THINKING_DISABLED_BY_DEFAULT
    )


def default_reasoning_effort_for(provider: str | None, model: str | None) -> str | None:
    _load_tables()
    """Return the implicit ``reasoning_effort`` for ``provider``/``model``, if any.

    Used by callers that don't go through :func:`build_openai_compatible_reasoning_kwargs`.
    Returns ``None`` when no default applies — the caller should leave the field
    unset in that case.

    The single source of truth is :data:`_PROVIDER_DEFAULT_OFF_PATTERNS` so every
    execution path agrees on which models need thinking disabled by default.
    """
    provider_name = (provider or "").strip().lower()
    off_patterns = _PROVIDER_DEFAULT_OFF_PATTERNS.get(provider_name)
    if off_patterns and _matches(model or "", off_patterns):
        if _matches(model or "", _MINIMAL_NOT_OFF_PATTERNS.get(provider_name, ())):
            return "minimal"
        return "none"
    return None


def thinking_off_effort_for(provider: str | None, model: str | None) -> str:
    _load_tables()
    """The lowest effort *model* actually accepts as "thinking off".

    ``"none"`` for almost everything, ``"minimal"`` for the families that
    answer HTTP 400 to it (#734). The rule already existed inside
    :func:`default_reasoning_effort_for`, but that function is consulted only
    when the caller says nothing — so a caller that asks for ``"none"``
    itself, as the reader-facing book blocks do, skipped the narrowing and got
    the 400 the table exists to prevent. Naming it here keeps it beside
    :data:`_MINIMAL_NOT_OFF_PATTERNS`, so adding a family to that table is
    still an obvious prompt to check this one.
    """
    provider_name = (provider or "").strip().lower()
    if _matches(model or "", _MINIMAL_NOT_OFF_PATTERNS.get(provider_name, ())):
        return "minimal"
    return "none"


def build_openai_compatible_reasoning_kwargs(
    *,
    spec: Any,
    binding: str | None,
    model: str | None,
    reasoning_effort: str | None,
) -> dict[str, Any]:
    """Return reasoning kwargs for OpenAI-compatible Chat Completions calls.

    Some OpenAI-compatible providers expose thinking controls through
    ``extra_body`` instead of the top-level ``reasoning_effort`` field.  Direct
    ``custom`` bindings need model-family inference because their endpoint is
    user supplied and therefore cannot be identified by provider name alone.
    """
    _load_tables()
    provider_name = _spec_name(spec, binding)
    model_name = model or ""
    # Declared in inference.yaml: providers that take a neutral `reasoning`
    # object instead of a top-level `reasoning_effort`.
    neutral_reasoning = provider_name in _TABLES.reasoning_object_providers
    if provider_name == "minimax":
        minimax = minimax_reasoning_kwargs(model_name, (reasoning_effort or "").strip().lower())
        if minimax is not None:
            return minimax
    if (
        neutral_reasoning
        and model_name.lower() == _TABLES.flash_model
        and reasoning_effort in _THINKING_OFF_EFFORTS
    ):
        return {}
    if reasoning_effort == "":
        return {}
    thinking_style = str(getattr(spec, "thinking_style", "") or "")
    patterns = tuple(getattr(spec, "reasoning_model_patterns", ()) or ())

    if not thinking_style:
        thinking_style = _PROVIDER_THINKING_STYLES.get(provider_name, "")
    if not patterns:
        patterns = _PROVIDER_REASONING_PATTERNS.get(provider_name, ())
    # Infer style from the model id when the binding has none of its own —
    # covers ``custom`` endpoints and ``openai`` bindings aimed at DeepSeek /
    # Qwen gateways (#1058).
    if not thinking_style:
        custom_style, custom_patterns = _custom_thinking_style(model_name)
        if custom_style:
            thinking_style = custom_style
            if not patterns:
                patterns = custom_patterns

    # Qwen Instruct variants do not implement thinking controls, even when a
    # caller explicitly requests an effort. Do not replace the unsupported
    # native parameter with the equally unsupported top-level effort field.
    model_tokens = model_name.lower().replace("_", "-").split("-")
    if thinking_style == "enable_thinking" and "instruct" in model_tokens:
        return {}

    resolved_effort = reasoning_effort
    if resolved_effort is None:
        if patterns and _matches(model_name, patterns):
            resolved_effort = _TABLES.default_inferred_effort
        else:
            resolved_effort = default_reasoning_effort_for(provider_name, model_name)
    elif str(resolved_effort).strip().lower() == "none":
        # An explicit "off" is subject to the same vendor limit as an inferred
        # one — see ``thinking_off_effort_for``.
        resolved_effort = thinking_off_effort_for(provider_name, model_name)

    semantic_effort: str | None = None
    if isinstance(resolved_effort, str):
        semantic_effort = resolved_effort.lower()
        if semantic_effort == "minimum":
            semantic_effort = "minimal"

    kwargs: dict[str, Any] = {}
    # OpenRouter exposes a provider-neutral reasoning object.  Keep the
    # explicit off request and exclude any reasoning trace from the response;
    # this is important for models whose gateway response otherwise uses the
    # ``reasoning`` field alongside ``content``.
    if neutral_reasoning and semantic_effort == "none":
        kwargs["extra_body"] = {
            "reasoning": {"effort": "none", "exclude": True},
        }
    if resolved_effort:
        suppress_top_level = bool(
            thinking_style
            and (semantic_effort in _THINKING_OFF_EFFORTS or thinking_style == "enable_thinking")
        )
        if not suppress_top_level and not (neutral_reasoning and semantic_effort == "none"):
            kwargs["reasoning_effort"] = resolved_effort

    if (
        thinking_style
        and resolved_effort is not None
        and not (neutral_reasoning and semantic_effort == "none")
    ):
        thinking_enabled = semantic_effort not in _THINKING_OFF_EFFORTS
        extra = _THINKING_STYLE_MAP.get(thinking_style, lambda _enabled: None)(thinking_enabled)
        if extra:
            kwargs.setdefault("extra_body", {}).update(extra)
    elif thinking_style and _disable_thinking_by_default(provider_name, model_name):
        extra = _THINKING_STYLE_MAP.get(thinking_style, lambda _enabled: None)(False)
        if extra:
            kwargs.setdefault("extra_body", {}).update(extra)

    return kwargs


__all__ = [
    "RETRY_REASONING_EFFORT",
    "build_openai_compatible_reasoning_kwargs",
    "default_reasoning_effort_for",
]
