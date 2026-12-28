"""Draft-only functional checks, with real results and bounded lifetimes.

The HTTP stream owns the operation: disconnecting cancels local polling and
releases results. Remote generation may continue if a vendor has accepted it.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator
from copy import deepcopy

MAX_RESULT_BYTES = 40 * 1024 * 1024


def selected_catalog(catalog: dict, service: str, profile_id: str, model_id: str | None) -> dict:
    """A copy of *catalog* with *profile_id* and *model_id* active for *service*."""
    snapshot = deepcopy(catalog)
    bucket = snapshot.get("services", {}).get(service, {})
    profile = next((p for p in bucket.get("profiles", []) if p.get("id") == profile_id), None)
    if profile is None or (
        service != "search" and not any(m.get("id") == model_id for m in profile.get("models", []))
    ):
        raise ValueError("The selected service configuration no longer exists.")
    bucket["active_profile_id"], bucket["active_model_id"] = profile_id, model_id
    return snapshot


def validate_input(service: str, text: str) -> None:
    if service not in {"search", "imagegen"}:
        raise ValueError("Unsupported preview service.")
    if not text.strip() or len(text) > 2000:
        raise ValueError("Enter between 1 and 2000 characters.")


def media_result(raw: bytes, content_type: str) -> dict:
    allowed = {"image/png", "image/jpeg", "image/webp", "image/gif"}
    mime = content_type.split(";", 1)[0].strip().lower()
    if not raw or len(raw) > MAX_RESULT_BYTES or mime not in allowed:
        raise ValueError("Unsupported or oversized media result.")
    return {
        "type": "result",
        "kind": "image",
        "content_type": mime,
        "data": base64.b64encode(raw).decode("ascii"),
    }


async def preview_events(
    catalog: dict,
    service: str,
    profile_id: str,
    model_id: str | None,
    text: str,
) -> AsyncIterator[dict]:
    catalog = selected_catalog(catalog, service, profile_id, model_id)

    async def execute() -> dict:
        if service == "search":
            return {"status": "unavailable", "detail": "Search is not part of this build."}
        from deeptutor.services.imagegen import generate_image

        images = await generate_image(text, catalog=catalog, n=1)
        if not images:
            raise ValueError("No image returned.")
        return media_result(*images[0])

    task = asyncio.create_task(execute())
    try:
        yield {"type": "progress", "phase": "requesting"}
        async with asyncio.timeout(120):
            yield await task
    except TimeoutError:
        yield {"type": "error", "code": "timeout"}
    except Exception:
        # Provider errors may include credentials, request bodies and signed URLs.
        yield {"type": "error", "code": "failed"}
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
