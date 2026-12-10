"""Run LiteLLM inside this process as a library, driven only by inference.yaml.

There is no proxy process and no listening port. The contract's ``router``
block becomes ``litellm.Router(model_list=..., **settings)`` unchanged, and that
router is exposed to the rest of the application through an OpenAI-compatible
ASGI surface mounted on an in-memory ``httpx`` transport.

That shape is deliberate. Every caller in DeepTutor already speaks the OpenAI
chat-completions protocol, so the in-process surface keeps PydanticAI's
streaming, tool calling, structured output and reasoning-effort handling exactly
as they are. Only the transport changes: instead of a socket to port 4000, the
request is handed straight to the router in the same event loop.

Nothing here names a provider, a model, a fallback target or a credential. All
of those are read from the contract, so changing them is a YAML edit.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
from typing import Any, AsyncIterator, Awaitable, Callable

# PydanticAI asks OpenAI-compatible providers for `httpx2`; the plain `httpx`
# package is the fallback for a deployment that does not ship it. Both expose
# the same `AsyncClient` / `ASGITransport` / `Timeout` surface used below.
try:  # pragma: no cover - which package exists decides the transport
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx  # type: ignore[no-redef]

from deeptutor.inference_contract import (
    InferenceContract,
    expanded_model_list,
    get_inference_port,
)
from deeptutor.services.llm.error_mapping import retry_after_seconds

logger = logging.getLogger(__name__)

# The base URL callers see. It is never resolved: the transport intercepts
# every request before a socket is opened.
ROUTER_BASE_URL = "http://deeptutor.local/v1"
# Callers are not authenticated against the in-process router. A key is still
# required by the OpenAI client, so use a fixed non-secret marker. A real
# credential never reaches this module.
ROUTER_LOCAL_KEY = "deeptutor-in-process"

_RouterFactory = Callable[[InferenceContract], Any]

_router: Any = None
_router_key: tuple[int, int] | None = None
_app: "_AsgiApp | None" = None
_client: Any = None


def build_router(contract: InferenceContract) -> Any:
    """Build the router exactly as the contract declares it.

    Unknown settings keys are rejected rather than ignored, so a typo in the
    YAML stops the process instead of silently changing routing behavior.
    """
    # Startup mutates no process environment and no litellm globals
    # (LEAR-105). The old hardening moved to the client and the calls:
    # response caching off at Router construction, drop_params=False per
    # call. Message logging needs no global switch in library mode (no
    # callbacks are registered), DATABASE_URL only reaches LiteLLM's
    # proxy server paths, and no surface here emits exception text.
    from litellm import Router

    from litellm.router_api import router_init_args

    settings = dict(contract.router.settings)
    accepted = set(router_init_args())
    unknown = sorted(set(settings) - accepted)
    if unknown:
        from deeptutor.inference_contract import ContractError

        raise ContractError(
            f"router.settings names {unknown}, which litellm.Router does not accept. "
            f"Known keys include: {sorted(accepted)[:12]}..."
        )

    model_list = expanded_model_list(contract)
    if not model_list:
        from deeptutor.inference_contract import ContractError

        raise ContractError("router.deployments is empty; declare at least one deployment.")
    settings.setdefault("cache_responses", False)
    return Router(model_list=model_list, **settings)


def get_router() -> Any:
    """The process-wide router, rebuilt when the contract file changes."""
    global _router, _router_key
    port = get_inference_port()
    contract = port.contract
    key = (id(contract), contract.schema_version)
    if _router is None or _router_key != key:
        _router = build_router(contract)
        _router_key = key
    return _router


def reset_router() -> None:
    """Drop the cached router and client. Tests and config reloads use this."""
    global _router, _router_key, _app, _client
    _router = None
    _router_key = None
    _app = None
    client, _client = _client, None
    if client is not None:
        try:
            asyncio.get_running_loop().create_task(client.aclose())
        except RuntimeError:
            # No loop is running, so there is nothing to await the close on.
            # The transport owns no socket, so dropping the reference is enough.
            pass
    from deeptutor.inference_contract import get_inference_port

    get_inference_port.cache_clear()


def _deployment_params(model: str) -> dict[str, Any]:
    """The declared litellm_params for one model group, or an empty mapping."""
    for deployment in get_inference_port().contract.router.deployments:
        if deployment.model_name == model:
            return deployment.litellm_params
    return {}


def _session_headers(model: str, incoming: dict[str, str]) -> dict[str, str]:
    """Replace the declared placeholder headers with this request's identity.

    A deployment opts in by declaring a header whose value is the contract's
    session placeholder. Deployments that do not declare it never see the
    identity header, so no provider receives a header it did not ask for.
    """
    params = _deployment_params(model)
    declared = {
        str(name): str(value) for name, value in (params.get("extra_headers") or {}).items()
    }
    contract = get_inference_port().contract
    placeholder = contract.session.placeholder
    wanted = [name for name, value in declared.items() if value == placeholder]
    if not wanted:
        return {}
    session = incoming.get(contract.session.header.lower(), "").strip()
    if not session or session == placeholder:
        return {}
    return {name: session for name in wanted}


class _AsgiApp:
    """A minimal OpenAI-compatible surface in front of the in-process router."""

    def __init__(self) -> None:
        self.router = get_router()

    # -- ASGI plumbing ---------------------------------------------------
    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            return
        path = scope["path"].rstrip("/")
        method = scope["method"].upper()
        try:
            if method == "POST" and path.endswith("/chat/completions"):
                headers = {
                    key.decode().lower(): value.decode()
                    for key, value in (scope.get("headers") or [])
                }
                await self._chat(receive, send, headers)
            elif method == "POST" and path.endswith("/embeddings"):
                await self._embed(scope, receive, send)
            elif method == "GET" and path.endswith("/models"):
                await self._models(send)
            else:
                await self._json(send, 404, {"error": {"message": "Not found"}})
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - the surface must never traceback out
            await self._fail(send, error)

    @staticmethod
    async def _body(receive: Callable) -> dict[str, Any]:
        message = await receive()
        raw = message.get("body", b"")
        if not raw:
            return {}
        try:
            decoded = json.loads(raw)
        except ValueError:
            return {}
        return decoded if isinstance(decoded, dict) else {}

    @staticmethod
    async def _start(
        send: Callable, status: int, content_type: str, headers: dict[str, str] | None = None
    ) -> None:
        response_headers = [(b"content-type", content_type.encode())]
        for key, value in (headers or {}).items():
            response_headers.append((key.encode(), value.encode()))
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": response_headers,
            }
        )

    async def _json(
        self, send: Callable, status: int, payload: Any, headers: dict[str, str] | None = None
    ) -> None:
        body = json.dumps(payload).encode()
        await self._start(send, status, "application/json", headers=headers)
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    def _error_payload(error: Exception) -> tuple[int, dict[str, Any]]:
        """Status, cause class names, and Retry-After for one router failure.

        Exception text never travels: a provider error can quote a key.
        Class names, the numeric status, and the retry hint do (LEAR-118),
        so timeout, rate-limit, and bad-request failures stay distinct
        downstream. The cause walk follows explicit causes first, then
        context, bounded to three class names.
        """
        status = getattr(error, "status_code", None)
        if not isinstance(status, int):
            status = getattr(getattr(error, "response", None), "status_code", None)
        code = status if isinstance(status, int) and 400 <= status < 600 else 500
        causes: list[str] = []
        cause = error.__cause__ or error.__context__
        while cause is not None and len(causes) < 3:
            causes.append(type(cause).__name__)
            cause = cause.__cause__ or cause.__context__
        payload_error: dict[str, Any] = {
            "message": type(error).__name__,
            "type": "router_error",
            "code": code,
            "cause": causes[0] if causes else None,
            "causes": causes,
        }
        retry_after = retry_after_seconds(error)
        if retry_after is not None:
            payload_error["retry_after"] = int(math.ceil(retry_after))
        return code, payload_error

    async def _fail(self, send: Callable, error: Exception) -> None:
        code, payload_error = self._error_payload(error)
        logger.warning(
            "In-process router call failed (%s, status=%s, cause=%s).",
            payload_error["message"],
            code,
            payload_error["cause"],
        )
        headers = {}
        if "retry_after" in payload_error:
            headers["retry-after"] = str(payload_error["retry_after"])
        await self._json(send, code, {"error": payload_error}, headers=headers or None)

    # -- endpoints -------------------------------------------------------
    async def _chat(
        self, receive: Callable, send: Callable, headers: dict[str, str]
    ) -> None:
        payload = await self._body(receive)
        model = str(payload.get("model") or "")
        stream = bool(payload.get("stream"))
        kwargs = {key: value for key, value in payload.items() if key != "_session"}
        kwargs.setdefault("drop_params", False)
        headers = _session_headers(model, headers)
        if headers:
            merged = dict(kwargs.get("extra_headers") or {})
            merged.update(headers)
            kwargs["extra_headers"] = merged

        if stream:
            await self._stream_chat(kwargs, send)
            return
        response = await self.router.acompletion(**kwargs)
        await self._json(send, 200, self._dump(response))

    async def _stream_chat(self, kwargs: dict[str, Any], send: Callable) -> None:
        # Open the stream before committing the status line, so a failure to
        # start still reaches the caller as a real error status.
        stream = await self.router.acompletion(**kwargs)
        await self._start(send, 200, "text/event-stream")
        try:
            async for chunk in stream:
                body = self._dump(chunk)
                if body:
                    data = f"data: {json.dumps(body)}\n\n".encode()
                    await send({"type": "http.response.body", "body": data, "more_body": True})
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - the stream is already committed
            # The status line is spent, so report the failure in-band with
            # the same preserved fields (LEAR-118). Only class names,
            # status, and the retry hint travel: a provider message can
            # quote a key.
            logger.warning("In-process router stream failed (%s).", type(error).__name__)
            _, payload_error = self._error_payload(error)
            frame = json.dumps({"error": payload_error})
            await send(
                {
                    "type": "http.response.body",
                    "body": f"data: {frame}\n\n".encode(),
                    "more_body": True,
                }
            )
        await send(
            {
                "type": "http.response.body",
                "body": b"data: [DONE]\n\n",
                "more_body": False,
            }
        )

    async def _embed(self, scope: dict, receive: Callable, send: Callable) -> None:
        payload = await self._body(receive)
        payload.setdefault("drop_params", False)
        response = await self.router.aembedding(**payload)
        await self._json(send, 200, self._dump(response))

    async def _models(self, send: Callable) -> None:
        names = [d.model_name for d in get_inference_port().contract.router.deployments]
        await self._json(
            send,
            200,
            {
                "object": "list",
                "data": [{"id": name, "object": "model", "owned_by": "deeptutor"} for name in names],
            },
        )

    @staticmethod
    def _dump(response: Any) -> dict[str, Any]:
        if isinstance(response, dict):
            return response
        if hasattr(response, "model_dump"):
            return response.model_dump(exclude_none=True)
        return {}


class _StreamingBody(httpx.AsyncByteStream):
    """Yield ASGI body chunks to the client as the app sends them."""

    def __init__(self, queue: "asyncio.Queue[dict[str, Any]]", task: "asyncio.Task[Any]") -> None:
        self._queue = queue
        self._task = task

    async def _next_message(self) -> dict[str, Any]:
        getter = asyncio.create_task(self._queue.get())
        done, _ = await asyncio.wait(
            {getter, self._task}, return_when=asyncio.FIRST_COMPLETED
        )
        if getter in done:
            return getter.result()
        getter.cancel()
        await self._task  # raises the app error that ended the stream
        raise httpx.RemoteProtocolError("Server disconnected without sending a response")

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            while True:
                message = await self._next_message()
                if message["type"] != "http.response.body":
                    continue
                body = message.get("body") or b""
                if body:
                    yield body
                if not message.get("more_body", False):
                    break
            await self._task
        finally:
            if not self._task.done():
                self._task.cancel()

    async def aclose(self) -> None:
        if not self._task.done():
            self._task.cancel()


class _StreamingASGITransport(httpx.AsyncBaseTransport):
    """In-process ASGI transport that streams (LEAR-110).

    httpx's ASGITransport collects every body part and returns only after
    the app finishes, so streamed tokens reach callers in one burst at the
    end. This transport runs the app on a task and hands each body chunk
    to the caller as it is sent.
    """

    def __init__(self, app: Callable) -> None:
        self.app = app

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": request.method,
            "headers": [(k.lower(), v) for (k, v) in request.headers.raw],
            "scheme": request.url.scheme,
            "path": request.url.path,
            "raw_path": request.url.raw_path.split(b"?")[0],
            "query_string": request.url.query,
            "server": (request.url.host, request.url.port),
            "client": ("127.0.0.1", 123),
            "root_path": "",
        }
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        complete = asyncio.Event()
        request_complete = False
        request_chunks = request.stream.__aiter__() if request.stream is not None else None

        async def receive() -> dict[str, Any]:
            nonlocal request_complete
            if request_complete:
                await complete.wait()
                return {"type": "http.disconnect"}
            if request_chunks is None:
                request_complete = True
                return {"type": "http.request", "body": b"", "more_body": False}
            try:
                body = await request_chunks.__anext__()
            except StopAsyncIteration:
                request_complete = True
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.request", "body": body, "more_body": True}

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                complete.set()
            await queue.put(message)

        task: asyncio.Task[Any] = asyncio.create_task(self.app(scope, receive, send))
        body_stream = _StreamingBody(queue, task)
        first = await body_stream._next_message()
        if first["type"] != "http.response.start":
            task.cancel()
            raise httpx.RemoteProtocolError(
                "Server disconnected without sending a response", request=request
            )
        return httpx.Response(
            status_code=first["status"],
            headers=httpx.Headers(first.get("headers") or []),
            stream=body_stream,
            request=request,
        )


def router_http_client() -> httpx.AsyncClient:
    """The client every caller uses. Its transport never opens a socket.

    Building the client needs no event loop, because an agent can be assembled
    before the loop that will run it exists. The transport holds no socket, so
    one shared pool is safe across the process.
    """
    global _app, _client
    if _client is not None and not _client.is_closed:
        return _client
    if _app is None:
        _app = _AsgiApp()
    _client = httpx.AsyncClient(
        transport=_StreamingASGITransport(app=_app),
        base_url=ROUTER_BASE_URL,
        # The router owns timeouts through the contract; this is only a guard
        # against a hung event loop.
        timeout=httpx.Timeout(None, connect=10.0),
    )
    return _client


async def call_model(**kwargs: Any) -> Any:
    """Call one model through the router without going through HTTP."""
    return await get_router().acompletion(**kwargs)


async def iter_stream(**kwargs: Any) -> AsyncIterator[Any]:
    """Stream one model response through the router."""
    stream = await get_router().acompletion(**kwargs)
    async for chunk in stream:
        yield chunk


def router_ready() -> bool:
    """True when the router holds at least one deployment."""
    try:
        return bool(get_inference_port().contract.router.deployments)
    except Exception:  # noqa: BLE001 - readiness must never raise
        return False


__all__ = [
    "ROUTER_BASE_URL",
    "ROUTER_LOCAL_KEY",
    "build_router",
    "call_model",
    "get_router",
    "iter_stream",
    "reset_router",
    "router_http_client",
    "router_ready",
]
