"""
System Status API Router
Manages system status checks and model connection tests
"""

import asyncio
from datetime import datetime
import json
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from deeptutor.api.contracts.turn_protocol import (
    MINIMUM_WEB_PROTOCOL_VERSION,
    PROTOCOL_VERSION,
    RuntimeStatus,
)
from deeptutor.api.routers.auth import require_admin
from deeptutor.multi_user.context import get_current_user
from deeptutor.runtime import memory_probe
from deeptutor.services.config import (
    get_runtime_settings_service,
    resolve_search_runtime_config,
    supported_search_providers_hint,
)


def get_embedding_config(*args, **kwargs):
    from deeptutor.services.embedding.config import get_embedding_config as resolve

    return resolve(*args, **kwargs)


def get_llm_config(*args, **kwargs):
    from deeptutor.services.llm.config import get_llm_config as resolve

    return resolve(*args, **kwargs)


router = APIRouter()


@router.get(
    "/runtime",
    dependencies=[Depends(require_admin)],
    response_model=RuntimeStatus,
)
async def get_runtime_status(request: Request) -> RuntimeStatus:
    """Return credential-free coordination and worker diagnostics."""

    from deeptutor.app.container import get_application_container

    container = getattr(request.app.state, "application_container", None)
    if container is None:
        container = get_application_container()
        await container.start()
    report = await container.runtime_report()
    return RuntimeStatus.model_validate(
        {
            **report,
            "leader_healthy": bool(report.get("leader_id")),
            "protocol_version": PROTOCOL_VERSION,
            "minimum_web_protocol_version": MINIMUM_WEB_PROTOCOL_VERSION,
        }
    )


@router.get("/status")
async def get_system_status():
    """
    Get overall system status including backend and model configurations

    Returns:
        Dictionary containing status of backend, LLM, embeddings, and search
    """
    result = {
        "backend": {"status": "online", "timestamp": datetime.now().isoformat()},
        "llm": {"status": "unknown", "model": None, "testable": True},
        "embeddings": {"status": "unknown", "model": None, "testable": True},
        "search": {"status": "optional", "provider": None, "testable": True},
    }

    # Check backend status (this endpoint itself proves backend is online)
    result["backend"]["status"] = "online"

    # Check LLM configuration
    try:
        llm_config = get_llm_config()
        result["llm"]["model"] = llm_config.model
        result["llm"]["status"] = "configured"
    except ValueError as e:
        result["llm"]["status"] = "not_configured"
        result["llm"]["error"] = str(e)
    except Exception as e:
        result["llm"]["status"] = "error"
        result["llm"]["error"] = str(e)

    # Check Embeddings configuration
    try:
        embedding_config = get_embedding_config()
        result["embeddings"]["model"] = embedding_config.model
        result["embeddings"]["status"] = "configured"
    except ValueError as e:
        result["embeddings"]["status"] = "not_configured"
        result["embeddings"]["error"] = str(e)
    except Exception as e:
        result["embeddings"]["status"] = "error"
        result["embeddings"]["error"] = str(e)

    try:
        search_config = resolve_search_runtime_config()
        if search_config.requested_provider:
            result["search"]["provider"] = search_config.provider
            if search_config.unsupported_provider:
                result["search"]["status"] = "unsupported"
                result["search"]["error"] = (
                    f"{search_config.requested_provider} is deprecated/unsupported. "
                    f"Switch to {supported_search_providers_hint()}."
                )
            elif search_config.deprecated_provider:
                result["search"]["status"] = "deprecated"
                result["search"]["error"] = (
                    f"{search_config.requested_provider} is deprecated. "
                    f"Switch to {supported_search_providers_hint()}."
                )
            elif search_config.missing_credentials:
                result["search"]["status"] = "not_configured"
                result["search"]["error"] = (
                    f"{search_config.requested_provider} requires api_key. "
                    "Set profile.api_key in Settings > Search."
                )
            elif search_config.provider == "none":
                result["search"]["status"] = "disabled"
                result["search"]["testable"] = False
            else:
                result["search"]["status"] = "configured"
                if search_config.fallback_reason:
                    result["search"]["status"] = "fallback"
                    result["search"]["error"] = search_config.fallback_reason
    except Exception as e:
        result["search"]["status"] = "error"
        result["search"]["error"] = str(e)

    # Non-admin users have no need to know which model the admin configured;
    # exposing the name leaks operational detail and would let curious users
    # fingerprint the deployment. Strip the identifying fields.
    if not get_current_user().is_admin:
        for section in ("llm", "embeddings"):
            result[section].pop("model", None)
        result["search"].pop("provider", None)

    return result


@router.get("/memory")
async def get_memory_usage():
    """Resident memory of the running DeepTutor process tree.

    Deliberately separate from ``/status``: that snapshot resolves the LLM,
    embedding and search configs and is fetched once per settings mount, while
    this one is cheap enough for the status strip to poll.

    Admin-only, for the same reason ``/status`` strips model names from
    non-admins — process composition and host memory are operational detail a
    tenant has no need for.
    """
    if not get_current_user().is_admin:
        return {"available": False}

    snapshot = await asyncio.to_thread(memory_probe.capture)
    if not snapshot.processes:
        return {"available": False}

    # Fold the tree into one row per role, largest first, so the tooltip stays
    # readable when capabilities have spawned a dozen short-lived sandboxes.
    grouped: dict[str, dict[str, int]] = {}
    for proc in snapshot.processes:
        row = grouped.setdefault(proc.label, {"count": 0, "rss_bytes": 0})
        row["count"] += 1
        row["rss_bytes"] += proc.rss_bytes
    ranked = sorted(grouped.items(), key=lambda item: item[1]["rss_bytes"], reverse=True)

    processes = [
        {"label": label, "count": row["count"], "rss_bytes": row["rss_bytes"]}
        for label, row in ranked[: memory_probe.MAX_REPORTED_PROCESSES]
    ]
    overflow = ranked[memory_probe.MAX_REPORTED_PROCESSES :]
    if overflow:
        processes.append(
            {
                "label": "other",
                "count": sum(row["count"] for _label, row in overflow),
                "rss_bytes": sum(row["rss_bytes"] for _label, row in overflow),
            }
        )

    return {
        "available": True,
        "total_rss_bytes": snapshot.total_rss_bytes,
        "limit_bytes": snapshot.limit_bytes,
        "available_bytes": snapshot.available_bytes,
        "limit_source": snapshot.limit_source,
        "usage_ratio": snapshot.usage_ratio,
        "partial": snapshot.partial,
        "processes": processes,
    }


