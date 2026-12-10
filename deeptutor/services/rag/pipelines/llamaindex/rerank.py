"""Reranking for the LlamaIndex pipeline.

Two backends share one entry point:

* A hosted reranker, chosen by a model name that carries a vendor slash, for
  example ``cohere/rerank-5-fast``. The endpoint, credential and timeout come
  from the ``rerank`` block of ``deeptutor/inference.yaml``.
* A local SentenceTransformers cross-encoder, chosen by a bare model name. It
  needs the optional ``sentence-transformers`` package.

Every failure returns the first-stage order unchanged. A reranker is an
improvement to ranking, never a prerequisite for search.
"""

from __future__ import annotations

from collections import OrderedDict
import logging
import math
import os
from threading import Lock
from typing import Any, Callable

from llama_index.core.schema import MetadataMode, NodeWithScore

logger = logging.getLogger(__name__)

_RERANKER_CACHE: "OrderedDict[str, Any]" = OrderedDict()
_RERANKER_CACHE_LOCK = Lock()
_RERANKER_CACHE_MAXSIZE = 2


def clear_reranker_cache() -> None:
    """Drop cached reranker models (used by tests and settings changes)."""
    with _RERANKER_CACHE_LOCK:
        _RERANKER_CACHE.clear()


def is_hosted_model(model_name: str) -> bool:
    """A vendor slash means a hosted endpoint; a bare name means a local model.

    Local SentenceTransformers names look like ``BAAI/bge-reranker-v2-m3`` and
    contain a slash too, so a hosted name is recognised by the rerank contract
    declaring the same model. Everything else stays a local load.
    """
    name = (model_name or "").strip()
    if not name:
        return False
    try:
        from deeptutor.inference_contract import get_inference_port

        declared = get_inference_port().contract.rerank
    except Exception:
        return False
    return declared is not None and declared.model.strip() == name


def _rerank_spec() -> Any | None:
    try:
        from deeptutor.inference_contract import get_inference_port

        return get_inference_port().contract.rerank
    except Exception as exc:
        logger.warning("Rerank contract unavailable; ranking unchanged: %s", exc)
        return None


def _load_cross_encoder(model_name: str) -> Any:
    """Load a SentenceTransformers cross-encoder lazily."""
    from sentence_transformers import CrossEncoder

    return CrossEncoder(model_name)


def _cross_encoder(
    model_name: str,
    loader: Callable[[str], Any] | None = None,
) -> Any | None:
    with _RERANKER_CACHE_LOCK:
        cached = _RERANKER_CACHE.get(model_name)
        if cached is not None:
            _RERANKER_CACHE.move_to_end(model_name)
            return cached

    try:
        model = (loader or _load_cross_encoder)(model_name)
    except ImportError:
        logger.warning(
            "Reranker model %r is configured, but sentence-transformers is not installed; "
            "using embedding retrieval unchanged.",
            model_name,
        )
        return None
    except Exception as exc:
        logger.warning(
            "Failed to load reranker model %r; using embedding retrieval unchanged: %s",
            model_name,
            exc,
        )
        return None

    with _RERANKER_CACHE_LOCK:
        _RERANKER_CACHE[model_name] = model
        _RERANKER_CACHE.move_to_end(model_name)
        while len(_RERANKER_CACHE) > _RERANKER_CACHE_MAXSIZE:
            _RERANKER_CACHE.popitem(last=False)
    return model


def _sigmoid(value: float) -> float:
    """Convert cross-encoder logits to a stable 0..1 source score."""
    try:
        if value >= 0:
            return 1.0 / (1.0 + math.exp(-value))
        exp_value = math.exp(value)
        return exp_value / (1.0 + exp_value)
    except (OverflowError, ValueError):
        return 1.0 if value > 0 else 0.0


def _identity_logits(scores: Any) -> Any:
    """Request raw cross-encoder logits from SentenceTransformers."""
    return scores


def _attribution_headers() -> dict[str, str]:
    """OpenRouter attribution from the one contract block (LEAR-85).

    Falls back to the fork defaults when the contract cannot load, so a
    ranking call never fails over attribution alone.
    """
    try:
        from deeptutor.inference_contract import get_inference_port

        attribution = get_inference_port().contract.attribution
        return {
            "HTTP-Referer": attribution.referer,
            "X-Title": attribution.title,
        }
    except Exception:
        return {
            "HTTP-Referer": "https://github.com/raakeshkamal/DeepTutor",
            "X-Title": "DeepTutor",
        }


def _hosted_scores(
    query: str,
    passages: list[str],
    model_name: str,
    transport: Callable[[dict[str, Any]], Any] | None = None,
) -> list[tuple[int, float]] | None:
    """Ask the hosted endpoint for one relevance score per passage.

    The wire shape is the Cohere rerank body that OpenRouter serves:

        {"model": ..., "query": ..., "documents": [...], "top_n": N}
        -> {"results": [{"index": 0, "relevance_score": 0.93}, ...]}

    ``top_n`` is the full candidate count, so the response scores every passage
    and the caller keeps its own cut. A partial response is not trusted for
    ordering, because an omitted passage would silently vanish.
    """
    spec = _rerank_spec()
    if spec is None:
        return None
    # Resolved through the contract, never a primed process environment
    # (LEAR-105): file-sourced credentials stay file-sourced.
    from deeptutor.inference_contract import secret_value

    api_key = secret_value(spec.api_key_env)
    if not api_key:
        logger.warning(
            "Reranker %r is configured, but %s is empty; ranking unchanged.",
            model_name,
            spec.api_key_env,
        )
        return None

    body = {
        "model": model_name,
        "query": query,
        "documents": passages,
        "top_n": len(passages),
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        **_attribution_headers(),
    }

    def _post(payload: dict[str, Any]) -> Any:
        import httpx

        response = httpx.post(
            spec.base_url, json=payload, headers=headers, timeout=spec.timeout_seconds
        )
        response.raise_for_status()
        return response.json()

    try:
        payload = (transport or _post)(body)
    except Exception as exc:
        logger.warning(
            "Reranker %r failed while scoring %d candidates; ranking unchanged: %s",
            model_name,
            len(passages),
            exc,
        )
        return None

    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list) or not results:
        logger.warning("Reranker %r returned no results; ranking unchanged.", model_name)
        return None
    scored: dict[int, float] = {}
    for row in results:
        if not isinstance(row, dict):
            continue
        index = row.get("index")
        # Providers differ on the field name for the one relevance number.
        raw = row.get("relevance_score")
        if raw is None:
            raw = row.get("score")
        try:
            position = int(index)
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if 0 <= position < len(passages) and math.isfinite(value):
            scored[position] = value
    if len(scored) != len(passages):
        logger.warning(
            "Reranker %r scored %d of %d candidates; ranking unchanged.",
            model_name,
            len(scored),
            len(passages),
        )
        return None
    return sorted(scored.items(), key=lambda item: item[1], reverse=True)


def rerank_nodes(
    query: str,
    nodes: list[Any],
    *,
    top_k: int,
    model_name: str,
    loader: Callable[[str], Any] | None = None,
    transport: Callable[[dict[str, Any]], Any] | None = None,
) -> list[Any]:
    """Rerank LlamaIndex results and return at most ``top_k`` nodes.

    Missing optional dependencies, a missing credential and a failed request are
    all non-fatal: the first-stage ordering is returned so saved knowledge stays
    searchable.
    """
    requested = max(1, int(top_k))
    if not query or not nodes or not model_name:
        return nodes[:requested]

    if is_hosted_model(model_name):
        passages = [
            result.node.get_content(metadata_mode=MetadataMode.LLM) for result in nodes
        ]
        ranked = _hosted_scores(query, passages, model_name, transport)
        if ranked is None:
            return nodes[:requested]
        return [
            NodeWithScore(node=nodes[index].node, score=min(1.0, max(0.0, score)))
            for index, score in ranked[:requested]
        ]

    model = _cross_encoder(model_name, loader)
    if model is None:
        return nodes[:requested]

    pairs = [(query, result.node.get_content(metadata_mode=MetadataMode.LLM)) for result in nodes]
    try:
        raw_scores = model.predict(pairs, activation_fct=_identity_logits)
        ranked = sorted(
            (
                (index, float(score))
                for index, score in enumerate(raw_scores)
                if math.isfinite(float(score))
            ),
            key=lambda item: item[1],
            reverse=True,
        )[:requested]
    except Exception as exc:
        logger.warning(
            "Reranker model %r failed while scoring %d candidates; "
            "using embedding retrieval unchanged: %s",
            model_name,
            len(nodes),
            exc,
        )
        return nodes[:requested]

    return [NodeWithScore(node=nodes[index].node, score=_sigmoid(score)) for index, score in ranked]


__all__ = ["clear_reranker_cache", "is_hosted_model", "rerank_nodes"]
