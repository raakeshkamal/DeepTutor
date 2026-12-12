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
    if service not in {"search", "imagegen", "videogen"}:
        raise ValueError("Unsupported preview service.")
    if not text.strip() or len(text) > 2000:
        raise ValueError("Enter between 1 and 2000 characters.")


def media_result(raw: bytes, content_type: str, kind: str) -> dict:
    allowed = {
        "image": {"image/png", "image/jpeg", "image/webp", "image/gif"},
        "video": {"video/mp4", "video/webm", "video/quicktime"},
    }
    mime = content_type.split(";", 1)[0].strip().lower()
    if not raw or len(raw) > MAX_RESULT_BYTES or mime not in allowed[kind]:
        raise ValueError("Unsupported or oversized media result.")
    return {
        "type": "result",
        "kind": kind,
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
    queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=16)

    async def progress(_message: str):
        # Upstream progress can contain signed URLs; expose only our own status.
        if queue.empty():
            queue.put_nowait({"type": "progress", "phase": "rendering"})

    async def execute() -> dict:
        if service == "search":
            return {"status": "unavailable", "detail": "Search is not part of this build."}
        if service == "imagegen":
            from deeptutor.services.imagegen import generate_image

            images = await generate_image(text, catalog=catalog, n=1)
            if not images:
                raise ValueError("No image returned.")
            return media_result(*images[0], "image")
        from deeptutor.services.videogen import generate_video

        video = await generate_video(text, catalog=catalog, progress=progress)
        return media_result(*video, "video")

    task = asyncio.create_task(execute())
    pending = None
    try:
        yield {"type": "progress", "phase": "requesting"}
        async with asyncio.timeout(600 if service == "videogen" else 120):
            while not task.done():
                pending = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait(
                    {task, pending}, timeout=10, return_when=asyncio.FIRST_COMPLETED
                )
                if pending in done:
                    yield pending.result()
                else:
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
                    if not task.done():
                        yield {"type": "heartbeat"}
                pending = None
            yield await task
    except TimeoutError:
        yield {"type": "error", "code": "timeout"}
    except Exception:
        # Provider errors may include credentials, request bodies and signed URLs.
        yield {"type": "error", "code": "failed"}
    finally:
        task.cancel()
        if pending:
            pending.cancel()
        await asyncio.gather(task, *([pending] if pending else []), return_exceptions=True)
