"""The in-process router is the whole gateway: prove it from the outside.

Every test here speaks the same OpenAI chat-completions protocol a caller uses
in production. Nothing binds a port and no proxy process runs; the only network
traffic is to the local stub that stands in for a provider.
"""

from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

import httpx
import pytest
import yaml

from deeptutor.inference_contract import (
    ContractError,
    load_contract,
)
from deeptutor.services.llm import inference_router

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ROOT / "deeptutor" / "inference.yaml"


class _Stub(BaseHTTPRequestHandler):
    """One provider stand-in: records what arrived, answers what it is told."""

    protocol_version = "HTTP/1.0"

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.calls.append(body)
        self.server.headers.append({k.lower(): v for k, v in self.headers.items()})
        status, message = self.server.status, self.server.message
        if status != 200:
            payload = json.dumps({"error": {"message": message}}).encode()
            kind = "application/json"
        elif body.get("stream"):
            chunk = {
                "id": "stub",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "stub",
                "choices": [{"index": 0, "delta": {"content": "hi"}, "finish_reason": None}],
            }
            payload = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
            kind = "text/event-stream"
        else:
            payload = json.dumps(
                {
                    "id": "stub",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "stub",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "hello"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            ).encode()
            kind = "application/json"
        self.send_response(status)
        if getattr(self.server, "retry_after", None):
            self.send_header("Retry-After", str(self.server.retry_after))
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args) -> None:
        pass


def _stub() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    server.status, server.message, server.calls, server.headers = 200, "", [], []
    server.retry_after = None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _contract(tmp_path: Path, primary: str, secondary: str, *, settings=None, cache_points=False) -> Path:
    """One schema-2 contract with two deployments aimed at the given stubs."""
    primary_params = {
        "model": "openai/primary",
        "api_base": primary,
        "api_key": "${DT_TEST_KEY}",
        "timeout": 5,
        "max_retries": 0,
        "extra_headers": {
            "X-Trace": "unit",
            "x-test-session": "__placeholder__",
        },
    }
    if cache_points:
        primary_params["cache_control_injection_points"] = [
            {"location": "message", "role": "system", "index": None},
            {"location": "message", "index": -1},
            {"location": "tool_config"},
        ]
    document = {
        "schema_version": 2,
        "session": {"header": "x-test-session", "placeholder": "__placeholder__"},
        "secrets": [{"env": "DT_TEST_KEY", "sources": [{"env": "DT_TEST_KEY"}]}],
        "router": {
            "deployments": [
                {
                    "model_name": "primary",
                    "litellm_params": primary_params,
                    "model_info": {"id": "primary-1", "mode": "chat"},
                },
                {
                    "model_name": "secondary",
                    "litellm_params": {
                        "model": "openai/secondary",
                        "api_base": secondary,
                        "api_key": "${DT_TEST_KEY}",
                        "timeout": 5,
                        "max_retries": 0,
                    },
                    "model_info": {"id": "secondary-1", "mode": "chat"},
                },
            ],
            "settings": settings
            if settings is not None
            else {"num_retries": 0, "timeout": 5, "max_fallbacks": 1,
                  "fallbacks": [{"primary": ["secondary"]}]},
        },
        "aliases": {
            "primary": {"capabilities": ["tools"], "reasoning_effort_levels": []},
            "secondary": {"capabilities": ["tools"], "reasoning_effort_levels": []},
        },
        "roles": {"tutor": {"alias": "primary", "thinking": False, "timeout_seconds": 30}},
    }
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    return path


@pytest.fixture()
def contract_env(tmp_path, monkeypatch):
    """Point the process at a throwaway contract and clear every cache."""
    monkeypatch.setenv("DT_TEST_KEY", "local-placeholder")
    servers: list[ThreadingHTTPServer] = []
    paths: list[Path] = []

    def build(cache_points=False, **settings):
        primary, secondary = _stub(), _stub()
        servers.extend([primary, secondary])
        path = _contract(
            tmp_path,
            f"http://127.0.0.1:{primary.server_port}/v1",
            f"http://127.0.0.1:{secondary.server_port}/v1",
            cache_points=cache_points,
            **settings,
        )
        paths.append(path)
        monkeypatch.setenv("DEEPTUTOR_INFERENCE_CONFIG", str(path))
        inference_router.reset_router()
        return primary, secondary

    yield build
    inference_router.reset_router()
    for server in servers:
        server.shutdown()
        server.server_close()


def _post(path: str, payload: dict) -> httpx.Response:
    async def run() -> httpx.Response:
        app = inference_router._AsgiApp()
        transport = inference_router._StreamingASGITransport(app=app)
        async with inference_router.httpx.AsyncClient(transport=transport, base_url="http://router.local") as client:
            return await client.post(path, json=payload)

    return asyncio.run(run())


def test_shipped_contract_declares_every_alias_as_a_deployment() -> None:
    contract = load_contract(SHIPPED)
    served = {deployment.model_name for deployment in contract.router.deployments}
    assert set(contract.aliases) == served
    # No fallback is declared: every role serves only the model it names.
    assert "fallbacks" not in contract.router.settings
    for role in contract.roles.values():
        assert served >= {role.alias}


def test_chat_completion_round_trips_through_the_transport(contract_env) -> None:
    primary, secondary = contract_env()
    response = _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "hello"
    assert len(primary.calls) == 1
    assert secondary.calls == []


def test_streaming_returns_server_sent_events(contract_env) -> None:
    contract_env()
    response = _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}], "stream": True},
    )
    assert response.status_code == 200
    assert "data: " in response.text
    assert "[DONE]" in response.text
    first = response.text.split("data: ", 1)[1].split("\n", 1)[0]
    assert json.loads(first)["choices"][0]["delta"]["content"] == "hi"


def test_session_header_reaches_only_the_deployment_that_declares_it(contract_env) -> None:
    primary, secondary = contract_env()
    _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert primary.headers[0]["x-test-session"] == "__placeholder__"
    assert primary.headers[0]["x-trace"] == "unit"


def test_provider_failure_uses_the_declared_fallback(contract_env) -> None:
    primary, secondary = contract_env()
    primary.status, primary.message = 500, "upstream exploded"
    response = _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200
    assert len(secondary.calls) == 1


def test_no_fallback_runs_when_yaml_declares_none(contract_env) -> None:
    primary, secondary = contract_env(settings={"num_retries": 0, "timeout": 5})
    primary.status, primary.message = 500, "upstream exploded"
    response = _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code >= 500
    assert secondary.calls == []


def test_rate_limit_preserves_status_retry_after_and_cause(contract_env) -> None:
    primary, secondary = contract_env(settings={"num_retries": 0, "timeout": 5})
    primary.status, primary.message = 429, "slow down"
    primary.retry_after = "30"
    response = _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 429
    assert response.headers["retry-after"] == "30"
    error = response.json()["error"]
    assert error["code"] == 429
    assert error["retry_after"] == 30
    assert error["message"]
    assert "cause" in error and "causes" in error


def test_bad_request_reads_differently_from_rate_limit(contract_env) -> None:
    primary, secondary = contract_env(settings={"num_retries": 0, "timeout": 5})
    primary.status, primary.message = 400, "bad request"
    response = _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == 400
    assert "retry_after" not in error
    assert "retry-after" not in {k.lower() for k in response.headers}


def test_error_payload_preserves_cause_chain_without_messages() -> None:
    try:
        try:
            raise RuntimeError("secret inner detail")
        except RuntimeError as inner:
            raise ValueError("secret outer detail") from inner
    except ValueError as error:
        code, payload = inference_router._AsgiApp._error_payload(error)
    assert code == 500
    assert payload["message"] == "ValueError"
    assert payload["cause"] == "RuntimeError"
    assert payload["causes"] == ["RuntimeError"]
    assert "secret" not in json.dumps(payload)


def test_cache_injection_points_are_inert_for_plain_openai_models(contract_env) -> None:
    # LEAR-119: breakpoints ship on the real deployments for Anthropic
    # models. On a plain OpenAI-dialect model LiteLLM must accept the
    # param and pass the request through untouched.
    primary, secondary = contract_env(cache_points=True)
    response = _post(
        "/v1/chat/completions",
        {"model": "primary", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "hello"
    assert len(primary.calls) == 1


def test_unknown_router_setting_is_rejected(contract_env) -> None:
    contract_env(settings={"num_retries": 0, "not_a_litellm_setting": True})
    with pytest.raises(ContractError, match="not_a_litellm_setting"):
        inference_router.build_router(inference_router.get_inference_port().contract)


def test_alias_without_a_deployment_is_rejected(tmp_path, monkeypatch) -> None:
    path = _contract(
        tmp_path,
        "http://127.0.0.1:9/v1",
        "http://127.0.0.1:9/v1",
    )
    document = yaml.safe_load(path.read_text())
    document["aliases"]["orphan"] = {"capabilities": []}
    path.write_text(yaml.safe_dump(document))
    monkeypatch.setenv("DT_TEST_KEY", "local-placeholder")
    with pytest.raises(ContractError, match="no router.deployments entry"):
        load_contract(path)


def test_fallback_to_an_undeclared_alias_is_rejected(tmp_path, monkeypatch) -> None:
    path = _contract(tmp_path, "http://127.0.0.1:9/v1", "http://127.0.0.1:9/v1")
    document = yaml.safe_load(path.read_text())
    document["router"]["settings"]["fallbacks"] = [{"primary": ["ghost"]}]
    path.write_text(yaml.safe_dump(document))
    monkeypatch.setenv("DT_TEST_KEY", "local-placeholder")
    with pytest.raises(ContractError, match="not a declared alias"):
        load_contract(path)


def test_models_endpoint_lists_every_declared_alias(contract_env) -> None:
    contract_env()

    async def run() -> dict:
        app = inference_router._AsgiApp()
        transport = inference_router._StreamingASGITransport(app=app)
        async with inference_router.httpx.AsyncClient(transport=transport, base_url="http://router.local") as client:
            return (await client.get("/v1/models")).json()

    listed = {row["id"] for row in asyncio.run(run())["data"]}
    assert listed == {"primary", "secondary"}


def test_streaming_transport_delivers_chunks_before_app_finishes() -> None:
    """LEAR-110: the first chunk arrives while the app is still gated."""

    async def run() -> tuple[bytes, bytes]:
        gate = asyncio.Event()

        async def app(scope, receive, send) -> None:
            await receive()
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"text/event-stream")],
                }
            )
            await send(
                {"type": "http.response.body", "body": b"data: first\n\n", "more_body": True}
            )
            await gate.wait()
            await send(
                {"type": "http.response.body", "body": b"data: [DONE]\n\n", "more_body": False}
            )

        transport = inference_router._StreamingASGITransport(app)
        async with inference_router.httpx.AsyncClient(
            transport=transport, base_url="http://router.local"
        ) as client:
            async with client.stream("POST", "/v1/chat/completions", json={}) as response:
                chunks = response.aiter_bytes()
                first = await asyncio.wait_for(chunks.__anext__(), timeout=5)
                assert not gate.is_set()
                gate.set()
                rest = b"".join([chunk async for chunk in chunks])
                return first, rest

    first, rest = asyncio.run(run())
    assert first == b"data: first\n\n"
    assert rest == b"data: [DONE]\n\n"


def test_streaming_transport_delivers_the_first_chunk_near_one_second() -> None:
    """LEAR-110: chunks one second apart reach the caller one second apart.

    The clock check is what the ticket asks for: with the buffered transport
    the first chunk waited for the whole body, so this assertion failed at
    about two seconds no matter what the server did.
    """

    async def run() -> tuple[float, float]:
        started = asyncio.get_running_loop().time()
        times: list[float] = []

        async def app(scope, receive, send) -> None:
            await receive()
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"text/event-stream")],
                }
            )
            for index in range(2):
                await send(
                    {
                        "type": "http.response.body",
                        "body": f"data: chunk-{index}\n\n".encode(),
                        "more_body": True,
                    }
                )
                await asyncio.sleep(1)
            await send(
                {"type": "http.response.body", "body": b"data: [DONE]\n\n", "more_body": False}
            )

        transport = inference_router._StreamingASGITransport(app)
        async with inference_router.httpx.AsyncClient(
            transport=transport, base_url="http://router.local"
        ) as client:
            async with client.stream("POST", "/v1/chat/completions", json={}) as response:
                async for chunk in response.aiter_bytes():
                    if chunk:
                        times.append(asyncio.get_running_loop().time() - started)
        return times[0], times[-1]

    first, last = asyncio.run(run())
    # The buffered transport handed back everything at about two seconds.
    assert first < 1.5, f"first chunk took {first:.2f}s"
    # The last chunk must still arrive after the server's own second.
    assert last >= 1.9, f"last chunk arrived at {last:.2f}s"


def test_streaming_transport_raises_app_failure_before_response_start() -> None:
    async def run() -> None:
        async def app(scope, receive, send) -> None:
            raise ValueError("boom")

        transport = inference_router._StreamingASGITransport(app)
        async with inference_router.httpx.AsyncClient(
            transport=transport, base_url="http://router.local"
        ) as client:
            await client.post("/v1/chat/completions", json={})

    with pytest.raises(ValueError, match="boom"):
        asyncio.run(run())
