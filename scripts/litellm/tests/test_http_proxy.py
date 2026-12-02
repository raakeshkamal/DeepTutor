"""Exercise the real proxy process with fake upstreams and fake credentials."""
from copy import deepcopy
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from test_policy import Handler
import yaml

# Cold start of LiteLLM 1.101.0 on loopback was measured at ~11.1s. The old
# 100 x 0.1s polling budget (10s) expired before /v1/models answered. Use a
# real monotonic deadline with generous headroom; it stays bounded.
READY_DEADLINE_SECONDS = 45.0
POLL_INTERVAL_SECONDS = 0.1

# Credentials must never reach a failure message. The tests only use dummy
# keys, but a proxy log can echo configured upstream keys or Authorization
# headers, so every line is redacted before it is attached to an error.
_REDACTORS = (
    re.compile(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?)(bearer\s+)?[^\s,\"'}]+"),
    re.compile(r"(?i)(api[_-]?key[\"']?\s*[:=]\s*[\"']?)[^\s,\"'}]+"),
    re.compile(r"(?i)(token[\"']?\s*[:=]\s*[\"']?)[^\s,\"'}]+"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{6,}"),
    re.compile(r"\bsk-(?:or-)?[A-Za-z0-9._\-]{8,}\b"),
)


def redact_proxy_log(text: str) -> str:
    """Remove credential-shaped values without changing log structure."""
    for pattern in _REDACTORS:
        if pattern.groups >= 2:
            text = pattern.sub(
                lambda m: (m.group(1) or "") + (m.group(2) or "") + "<redacted>", text
            )
        else:
            text = pattern.sub("<redacted>", text)
    return text


class RedactionTests(unittest.TestCase):
    def test_credentials_are_removed_from_failure_logs(self) -> None:
        sample = (
            'Authorization: Bearer upstream-test-only\n'
            'api_key: "sk-or-abcdef123456"\n'
            'OPENROUTER_API_KEY=upstream-test-only\n'
            'INFO: ready on 127.0.0.1:4000\n'
        )
        redacted = redact_proxy_log(sample)
        for secret in ("upstream-test-only", "sk-or-abcdef123456"):
            self.assertNotIn(secret, redacted)
        self.assertIn("ready on 127.0.0.1:4000", redacted)


class HttpProxyTests(unittest.TestCase):
    _torn_down = False

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="dt-proxy-test-")
        cls.home = Path(cls.temp.name)
        (cls.home / "data/user/settings").mkdir(parents=True)
        (cls.home / "litellm").mkdir()
        (cls.home / "data/user/settings/model_catalog.json").write_text('{"connections": []}')
        cls.key = "local-test-only"
        (cls.home / "litellm/proxy.key").write_text(cls.key)
        cls.servers = []
        for _ in range(2):
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            server.status, server.message, server.calls, server.headers = 200, "", [], []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cls.servers.append(server)
        directory = Path(__file__).resolve().parents[1]
        config = deepcopy(yaml.safe_load((directory / "config.yaml").read_text()))
        # Only the primary and its free fallback are exercised here. Select by
        # name so deeptutor-worker cannot take the fallback stub's slot.
        primary, fallback = cls.servers
        config["model_list"] = [
            model for model in config["model_list"]
            if model["model_name"] in {"deeptutor-chat", "deeptutor-go"}
        ]
        server_for = {"deeptutor-chat": primary, "deeptutor-go": fallback}
        for model in config["model_list"]:
            server = server_for[model["model_name"]]
            model["litellm_params"].update(
                api_base=f"http://127.0.0.1:{server.server_port}/v1",
                api_key="upstream-test-only",
                timeout=5,
            )
        cls.config = cls.home / "proxy.yaml"
        cls.config.write_text(yaml.safe_dump(config))
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            cls.port = port.getsockname()[1]
        cls.log = (cls.home / "proxy.log").open("w")
        cls.process = subprocess.Popen(
            [sys.executable, str(directory / "serve.py")], stdout=cls.log, stderr=cls.log,
            env={**os.environ, "DEEPTUTOR_HOME": str(cls.home), "DEEPTUTOR_LITELLM_CONFIG": str(cls.config), "DEEPTUTOR_LITELLM_PORT": str(cls.port), "OPENROUTER_API_KEY": "upstream-test-only", "OPENCODE_GO_API_KEY": "upstream-test-only"},
        )

        started = time.monotonic()
        deadline = started + READY_DEADLINE_SECONDS
        while time.monotonic() < deadline:
            if cls.process.poll() is not None:
                cls._fail_with_proxy_log(
                    f"The offline proxy exited during startup (code {cls.process.returncode})."
                )
            try:
                r = urllib.request.Request(
                    f"http://127.0.0.1:{cls.port}/v1/models",
                    headers={"Authorization": "Bearer " + cls.key},
                )
                with urllib.request.urlopen(r, timeout=1):
                    cls.ready_seconds = round(time.monotonic() - started, 1)
                    print(f"offline proxy ready after {cls.ready_seconds}s", flush=True)
                    return
            except (OSError, urllib.error.URLError):
                time.sleep(POLL_INTERVAL_SECONDS)
        cls._fail_with_proxy_log(
            f"The offline proxy never became ready within "
            f"{READY_DEADLINE_SECONDS:.0f}s."
        )

    @classmethod
    def _fail_with_proxy_log(cls, message: str) -> None:
        """Attach a bounded, redacted proxy-log tail to a startup failure."""
        try:
            cls.log.flush()
            raw = (cls.home / "proxy.log").read_text(errors="replace")
        except OSError:
            raw = "(proxy log unavailable)"
        tail = "\n".join(redact_proxy_log(raw).splitlines()[-40:]) or "(empty log)"
        cls.tearDownClass()
        raise RuntimeError(
            f"{message}\n--- proxy log (redacted, last 40 lines) ---\n{tail}"
        )

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "_torn_down", False):
            return
        cls._torn_down = True
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
            cls.process.wait()
        cls.log.close()
        for server in cls.servers:
            server.shutdown()
            server.server_close()
        cls.temp.cleanup()

    def setUp(self):
        for server in self.servers:
            server.status, server.message = 200, ""
            server.calls.clear()
            server.headers.clear()
        self.primary, self.fallback = self.servers

    def request(self, stream=False):
        data = {"model": "deeptutor-chat", "messages": [{"role": "user", "content": "test"}], "reasoning_effort": "max", "stream": stream}
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", data=json.dumps(data).encode(), headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.key, "x-opencode-session": "dt_offline_test"})
        return urllib.request.urlopen(r, timeout=15)

    def test_session_identity_stays_off_the_paid_primary(self):
        with self.request() as r:
            self.assertEqual(r.status, 200)
        headers = {k.lower(): v for k, v in self.primary.headers[0].items()}
        self.assertNotIn("x-opencode-session", headers)
        self.assertEqual(headers["authorization"], "Bearer upstream-test-only")
        self.assertNotIn(self.key, str(headers))
        self.assertEqual(len(self.fallback.calls), 0)

    def test_session_identity_and_agent_reach_the_free_route(self):
        self.primary.status, self.primary.message = 500, "upstream failure"
        with self.request() as r:
            self.assertEqual(r.status, 200)
        headers = {k.lower(): v for k, v in self.fallback.headers[0].items()}
        self.assertEqual(headers["x-opencode-session"], "dt_offline_test")
        self.assertIn("DeepTutor/", headers["user-agent"])
        self.assertNotIn(self.key, str(headers))

    def test_streaming_provider_error_uses_exactly_one_fallback(self):
        self.primary.status, self.primary.message = 429, "temporarily rate limited"
        with self.request(stream=True) as r:
            self.assertIn(b"ok", r.read())
        self.assertEqual(len(self.primary.calls), 1)
        self.assertEqual(len(self.fallback.calls), 1)
        self.assertEqual(self.fallback.calls[0]["model"], "hy4")

    def test_streaming_connection_drop_uses_exactly_one_fallback(self):
        self.primary.status = 500
        self.primary.message = "OpenAIException - Connection error."
        with self.request(stream=True) as r:
            self.assertIn(b"ok", r.read())
        self.assertEqual(len(self.primary.calls), 1)
        self.assertEqual(len(self.fallback.calls), 1)
        self.assertEqual(self.fallback.calls[0]["model"], "hy4")

    def test_authentication_failure_is_not_a_fallback(self):
        self.primary.status, self.primary.message = 401, "invalid credential"
        with self.assertRaises(urllib.error.HTTPError):
            self.request()
        self.assertEqual(len(self.primary.calls), 1)
        self.assertEqual(len(self.fallback.calls), 0)


if __name__ == "__main__":
    unittest.main()
