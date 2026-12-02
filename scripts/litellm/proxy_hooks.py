"""Local policy for the pinned LiteLLM proxy; never record message bodies or keys."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import litellm
from litellm.integrations.custom_logger import CustomLogger

try:
    from inference_yaml import proxy_policy
except ImportError:  # imported as scripts.litellm.proxy_hooks
    from scripts.litellm.inference_yaml import proxy_policy

logger = logging.getLogger(__name__)

# Provider decisions are declared in inference.yaml, not in this hook.
_POLICY = proxy_policy()
GO_MODEL_NAMES = frozenset(_POLICY["go_model_names"])
_GO_API_BASE_PREFIX = _POLICY["go_api_base_prefix"]

# A request the paid primary rejected on its own terms fails the same way on
# the free route, so these statuses never start a second attempt.
_REQUEST_SIDE_STATUS = frozenset(_POLICY["request_side_status"])


def is_provider_failure(error: Exception) -> bool:
    """Any failure on the paid primary's own side authorizes the free fallback.

    A missing status code means a transport-level failure, which is exactly
    the case the fallback exists for. Rate limits, timeouts, server errors and
    dropped connections all carry a status the free route can serve.
    """
    status = getattr(error, "status_code", None)
    return status is None or status not in _REQUEST_SIDE_STATUS


class GoFallbackRouter(litellm.Router):
    """Keep LiteLLM's own routing, but spend nothing on the one fallback.

    The paid model is primary, so the only fallback is the free Go route.
    Nothing is billed when it runs, so any provider-side failure may use it.
    A malformed or unauthenticated request would fail again, so it does not.

    This overrides a version-sensitive router seam. serve.py pins the version;
    tests exercise it with actual proxy requests, including streamed failures.
    """

    async def async_function_with_fallbacks_common_utils(
        self, e, disable_fallbacks, fallbacks, context_window_fallbacks,
        content_policy_fallbacks, model_group, args, kwargs,
        include_fallback_errors=False,
    ):
        if model_group != _POLICY["primary_model_group"]:
            raise e
        if not is_provider_failure(e):
            raise e
        logger.warning("Paid primary failed; using the free Go route for this request.")
        return await super().async_function_with_fallbacks_common_utils(
            e, disable_fallbacks, fallbacks, context_window_fallbacks,
            content_policy_fallbacks, model_group, args, kwargs,
            include_fallback_errors=include_fallback_errors,
        )


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    return value.model_dump() if hasattr(value, "model_dump") else {}


class ProxyObserver(CustomLogger):
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        # Forward only the session identifier, never a client's authentication.
        if data.get("model") in set(_POLICY["session_aliases"]):
            incoming = (data.get("proxy_server_request") or {}).get("headers") or {}
            incoming = {k.lower(): v for k, v in incoming.items()}
            header = _POLICY["session_header"]
            session = incoming.get(header, "")
            if not session or session == _POLICY["session_placeholder"]:
                from fastapi import HTTPException
                raise HTTPException(400, f"A resolved {header} is required.")
            headers = dict(data.get("extra_headers") or {})
            headers[header] = session
            data["extra_headers"] = headers
        return data

    async def async_pre_call_deployment_hook(self, kwargs, call_type):
        headers = dict(kwargs.get("extra_headers") or {})
        if str(kwargs.get("api_base", "")).startswith(_GO_API_BASE_PREFIX) or kwargs.get("model") in GO_MODEL_NAMES:
            headers["User-Agent"] = _POLICY["user_agent"]
        else:
            session_header = _POLICY["session_header"]
            headers = {k: v for k, v in headers.items() if k.lower() != session_header}
        kwargs["extra_headers"] = headers
        return kwargs

    async def async_post_call_response_headers_hook(
        self, data, user_api_key_dict, response, request_headers=None, litellm_call_info=None,
    ):
        info = litellm_call_info or {}
        base = str(info.get("api_base") or "")
        model_id = str((info.get("model_info") or {}).get("id") or "")
        if _POLICY["go_route_host"] in base or model_id.startswith(tuple(_POLICY["go_model_id_prefixes"])):
            route = "go"
        elif (
            _POLICY["openrouter_route_host"] in base
            or model_id.startswith(tuple(_POLICY["openrouter_model_id_prefixes"]))
            or info.get("custom_llm_provider") == _POLICY["openrouter_provider_name"]
        ):
            route = "openrouter"
        else:
            return None
        return {"x-deeptutor-route": route}

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        # Stream assembly in this LiteLLM version drops Go-specific usage.
        # Keep those fields null when unavailable; do not fabricate allowance.
        usage = _as_dict(getattr(response_obj, "usage", None))
        self._record_usage(getattr(response_obj, "model", ""), usage, kwargs.get("response_cost"))

    def _record_usage(self, model, usage, response_cost=None):
        opencode = usage.get("opencode") or {}
        record = {
            "model": model,
            "billing_source": opencode.get("billing_source"),
            "go_allowance": opencode.get("allowance"),
            "cost": usage.get("cost", response_cost),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
        }
        # The directory and file are created with owner-only permissions.
        home = Path(os.environ.get("DEEPTUTOR_HOME", str(Path.home() / "deeptutor")))
        path = home / "litellm" / "usage.jsonl"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a") as output:
            output.write(json.dumps(record) + "\n")


observer = ProxyObserver()
