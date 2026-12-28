"""LLM service shared pieces.

Every mastery agent's model call goes through PydanticAI and the in-process
LiteLLM router (:mod:`deeptutor.services.llm.inference_router`) built from
``deeptutor/inference.yaml``. The modules re-exported here are the shared
helpers around that path: capability flags, resolved config, context-window
utilities, usage metering and small text/URL helpers.
"""

from .capabilities import (
    DEFAULT_CAPABILITIES,
    MODEL_OVERRIDES,
    PROVIDER_CAPABILITIES,
    get_capability,
    has_thinking_tags,
    requires_api_version,
    supports_response_format,
    supports_streaming,
    supports_tools,
    supports_vision,
    system_in_messages,
)
from .config import (
    LLMConfig,
    clear_llm_config_cache,
    get_llm_config,
    get_llm_config_async,
    get_token_limit_kwargs,
    reload_config,
    uses_max_completion_tokens,
)
from .exceptions import (
    LLMAPIError,
    LLMAuthenticationError,
    LLMConfigError,
    LLMError,
    LLMModelNotFoundError,
    LLMProviderError,
    LLMProviderTransportError,
    LLMRateLimitError,
    LLMReasoningBudgetExhausted,
    LLMTimeoutError,
)
from .types import TRUNCATED_FINISH_REASONS, StreamOutcome, finish_was_truncated
from .utils import (
    build_auth_headers,
    clean_thinking_tags,
    is_local_llm_server,
    sanitize_url,
)

__all__ = [
    # Capabilities
    "PROVIDER_CAPABILITIES",
    "MODEL_OVERRIDES",
    "DEFAULT_CAPABILITIES",
    "get_capability",
    "supports_response_format",
    "supports_streaming",
    "supports_tools",
    "supports_vision",
    "system_in_messages",
    "has_thinking_tags",
    "requires_api_version",
    # Config
    "LLMConfig",
    "get_llm_config",
    "get_llm_config_async",
    "clear_llm_config_cache",
    "reload_config",
    "uses_max_completion_tokens",
    "get_token_limit_kwargs",
    # Errors
    "LLMError",
    "LLMConfigError",
    "LLMAPIError",
    "LLMAuthenticationError",
    "LLMRateLimitError",
    "LLMTimeoutError",
    "LLMModelNotFoundError",
    "LLMProviderError",
    "LLMProviderTransportError",
    "LLMReasoningBudgetExhausted",
    # Types
    "TRUNCATED_FINISH_REASONS",
    "StreamOutcome",
    "finish_was_truncated",
    # Utils
    "sanitize_url",
    "is_local_llm_server",
    "clean_thinking_tags",
    "build_auth_headers",
]
