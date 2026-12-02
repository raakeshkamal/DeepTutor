"""Offline integration tests; both upstreams are local stubs, never real accounts.

Run with the pinned LiteLLM interpreter and Python's standard unittest runner.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import unittest

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import litellm
from proxy_hooks import (
    GoFallbackRouter,
    is_provider_failure,
)
import yaml

litellm.suppress_debug_info = True
litellm.turn_off_message_logging = True
litellm.redact_messages_in_exceptions = True


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.calls.append(body)
        if hasattr(self.server, "headers"):
            self.server.headers.append(dict(self.headers))
        status, message = self.server.status, self.server.message
        if status != 200:
            payload = json.dumps({"error": {"message": message, "type": "error", "code": "test_error"}}).encode()
            kind = "application/json"
        elif body.get("stream"):
            chunk = {"id": "test", "object": "chat.completion.chunk", "created": 0, "model": "test", "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": None}]}
            payload = ("data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n").encode()
            kind = "text/event-stream"
        else:
            payload = json.dumps({"id": "test", "object": "chat.completion", "created": 0, "model": "test", "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}}).encode()
            kind = "application/json"
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_):
        pass


class _UpstreamError(Exception):
    def __init__(self, message: str, status_code: int | None) -> None:
        super().__init__(message)
        self.status_code = status_code


class PredicateTests(unittest.TestCase):
    def test_transport_failure_without_a_status_authorizes_fallback(self):
        error = _UpstreamError("OpenAIException - Connection error.", None)
        self.assertTrue(is_provider_failure(error))

    def test_provider_side_statuses_authorize_fallback(self):
        for status in (408, 429, 500, 502, 503, 504):
            with self.subTest(status=status):
                self.assertTrue(is_provider_failure(_UpstreamError("upstream failure", status)))

    def test_request_side_statuses_never_authorize_fallback(self):
        for status in (400, 401, 403, 404, 405, 409, 413, 422):
            with self.subTest(status=status):
                self.assertFalse(is_provider_failure(_UpstreamError("rejected", status)))


class PolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.servers = []
        for _ in range(2):
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            server.status, server.message, server.calls = 200, "", []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.servers.append(server)
        self.primary, self.fallback = self.servers
        config = yaml.safe_load(Path(__file__).resolve().parents[1].joinpath("config.yaml").read_text())
        # Select by name: deeptutor-worker sits between chat and the free
        # fallback, so a positional slice wires the stub to the wrong model.
        models = [
            deepcopy(m) for m in config["model_list"]
            if m["model_name"] in {"deeptutor-chat", "deeptutor-go"}
        ]
        server_for = {"deeptutor-chat": self.primary, "deeptutor-go": self.fallback}
        for model in models:
            server = server_for[model["model_name"]]
            model["litellm_params"].update(
                api_base=f"http://127.0.0.1:{server.server_port}/v1",
                api_key="test-placeholder",
                timeout=5,
            )
        self.router = GoFallbackRouter(model_list=models, **{**config["router_settings"], "timeout": 5, "stream_timeout": 5})

    async def asyncTearDown(self):
        self.router.reset()
        for server in self.servers:
            server.shutdown()
            server.server_close()

    async def call(self, stream=False):
        response = await self.router.acompletion(model="deeptutor-chat", messages=[{"role": "user", "content": "test"}], stream=stream, reasoning_effort="max")
        if stream:
            return "".join([c.choices[0].delta.content or "" async for c in response if c.choices])
        return response.choices[0].message.content

    async def test_healthy_primary_never_calls_the_free_route(self):
        self.assertEqual(await self.call(), "ok")
        self.assertEqual(len(self.primary.calls), 1)
        self.assertEqual(len(self.fallback.calls), 0)
        self.assertEqual(self.primary.calls[0]["model"], "meta/muse-ember")
        self.assertEqual(self.primary.calls[0]["reasoning_effort"], "max")

    async def test_rate_limit_uses_the_free_route_once(self):
        self.primary.status, self.primary.message = 429, "temporarily rate limited"
        self.assertEqual(await self.call(), "ok")
        self.assertEqual(len(self.primary.calls), 1)
        self.assertEqual(len(self.fallback.calls), 1)
        self.assertEqual(self.fallback.calls[0]["model"], "hy4")

    async def test_streaming_provider_failure_uses_the_free_route(self):
        self.primary.status, self.primary.message = 429, "temporarily rate limited"
        self.assertEqual(await self.call(stream=True), "ok")
        self.assertEqual(len(self.fallback.calls), 1)

    async def test_connection_drop_uses_the_free_route_once(self):
        self.primary.status = 500
        self.primary.message = "OpenAIException - Connection error."
        self.assertEqual(await self.call(), "ok")
        self.assertEqual(len(self.primary.calls), 1)
        self.assertEqual(len(self.fallback.calls), 1)
        self.assertEqual(self.fallback.calls[0]["model"], "hy4")

    async def test_streaming_connection_drop_falls_back(self):
        self.primary.status = 500
        self.primary.message = "OpenAIException - Connection error."
        self.assertEqual(await self.call(stream=True), "ok")
        self.assertEqual(len(self.primary.calls), 1)

    async def test_free_route_failure_ends_the_chain(self):
        self.primary.status, self.primary.message = 500, "upstream failure"
        self.fallback.status, self.fallback.message = 500, "test upstream failure"
        with self.assertRaises(Exception):
            await self.call()
        self.assertEqual(len(self.primary.calls), 1)
        self.assertEqual(len(self.fallback.calls), 1)

    async def test_request_side_errors_never_leave_the_primary(self):
        for status, message in [(400, "malformed request"), (401, "invalid credentials"), (403, "privacy restriction"), (404, "unknown model"), (422, "unprocessable entity")]:
            with self.subTest(status=status):
                self.primary.status, self.primary.message = status, message
                with self.assertRaises(Exception):
                    await self.call()
                self.assertEqual(len(self.fallback.calls), 0)


if __name__ == "__main__":
    unittest.main()
