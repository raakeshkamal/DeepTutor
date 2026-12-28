"""Embedding endpoint URL helpers.

Embedding adapters post to the configured URL exactly. These helpers keep the
user-visible value aligned with the OpenAI-compatible endpoint paths.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse

SENSITIVE_ENDPOINT_QUERY_KEYS = frozenset({"access_token", "api_key", "key", "token"})

EMBEDDING_PROVIDER_ALIASES = {
    "huggingface": "custom",
    "lm_studio": "vllm",
    "llama_cpp": "vllm",
    "openai_compatible": "custom",
}

EMBEDDING_PROVIDER_LABELS = {
    "openai": "OpenAI",
    "mistral": "Mistral",
    "openrouter": "OpenRouter",
    "opper": "Opper",
    "vllm": "vLLM / LM Studio",
    "lemonade": "Lemonade Server",
    "siliconflow": "SiliconFlow",
    "azure_openai": "Azure OpenAI",
    "custom": "Custom",
}

EMBEDDING_PROVIDER_DEFAULT_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/embeddings",
    "mistral": "https://api.mistral.ai/v1/embeddings",
    "openrouter": "https://openrouter.ai/api/v1/embeddings",
    "opper": "https://api.opper.ai/v3/compat/embeddings",
    "vllm": "http://localhost:8000/v1/embeddings",
    "lemonade": "http://localhost:13305/v1/embeddings",
    "siliconflow": "https://api.siliconflow.cn/v1/embeddings",
}

EMBEDDING_PROVIDERS_REQUIRING_EMBEDDINGS_PATH = {
    "openai",
    "mistral",
    "openrouter",
    "opper",
    "vllm",
    "lemonade",
    "siliconflow",
}


def redact_embedding_endpoint_for_display(endpoint: str | None) -> str:
    """Hide credential-like query values while retaining endpoint diagnostics."""
    url = str(endpoint or "")
    parsed = urlparse(url)
    if not parsed.query:
        return url
    query = urlencode(
        [
            (
                key,
                "[REDACTED]" if key.lower() in SENSITIVE_ENDPOINT_QUERY_KEYS else value,
            )
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        ]
    )
    return parsed._replace(query=query).geturl()


def canonical_embedding_provider_name(name: str | None) -> str:
    value = str(name or "").strip().lower().replace("-", "_")
    return EMBEDDING_PROVIDER_ALIASES.get(value, value)


def _same_origin_url(url: str, path: str) -> str:
    parsed = urlparse(url if "://" in url else f"http://{url}")
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}{path}"
    return url.rstrip("/") + path


def normalize_embedding_endpoint_for_display(
    provider: str | None,
    base_url: str | None,
    model: str | None = None,
) -> str:
    """Return the full endpoint URL that should be shown and saved in Settings."""
    del model
    provider_name = canonical_embedding_provider_name(provider)
    url = str(base_url or "").strip()
    if not url:
        return EMBEDDING_PROVIDER_DEFAULT_ENDPOINTS.get(provider_name, "")

    trimmed = url.rstrip("/")
    if provider_name in EMBEDDING_PROVIDERS_REQUIRING_EMBEDDINGS_PATH:
        if trimmed.endswith("/embeddings"):
            return trimmed
        if trimmed.endswith("/v1"):
            return f"{trimmed}/embeddings"
        if provider_name == "lemonade":
            parsed = urlparse(trimmed if "://" in trimmed else f"http://{trimmed}")
            if parsed.scheme and parsed.netloc and parsed.path.rstrip("/") in {"", "/"}:
                return _same_origin_url(trimmed, "/v1/embeddings")
    return url


def embedding_endpoint_validation_error(provider: str | None, base_url: str | None) -> str | None:
    """Validate that known providers use the exact endpoint path shown to users."""
    provider_name = canonical_embedding_provider_name(provider)
    url = str(base_url or "").strip()
    if not url:
        return "Embedding endpoint URL is empty."

    parsed = urlparse(url if "://" in url else f"http://{url}")
    path = parsed.path.rstrip("/")
    label = EMBEDDING_PROVIDER_LABELS.get(provider_name, provider_name or "Embedding provider")

    if provider_name in EMBEDDING_PROVIDERS_REQUIRING_EMBEDDINGS_PATH:
        if not path.endswith("/embeddings"):
            return f"{label} embedding endpoint must end with /embeddings."

    return None
