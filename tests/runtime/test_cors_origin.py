"""Exact CORS allowlist and WebSocket Origin gate (LEAR-83)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from deeptutor.api.security_guard import build_cors_allowlist, origin_allowed
from deeptutor.services.config import load_system_settings


def test_allowlist_is_exact_loopback_plus_configured():
    allowlist = build_cors_allowlist()
    port = str(load_system_settings()["frontend_port"])
    assert f"http://localhost:{port}" in allowlist
    assert f"http://127.0.0.1:{port}" in allowlist
    assert "http://localhost:3000" in allowlist
    assert "*" not in allowlist
    assert all(".*" not in origin for origin in allowlist)


def test_origin_allowed_exact_match_only():
    allowlist = ["http://localhost:3782"]
    assert origin_allowed(None, allowlist) is True
    assert origin_allowed("", allowlist) is True
    assert origin_allowed("http://localhost:3782", allowlist) is True
    assert origin_allowed("http://localhost:3782/", allowlist) is True
    assert origin_allowed("https://evil.example", allowlist) is False
    assert origin_allowed("http://localhost:3782.evil.example", allowlist) is False
    assert origin_allowed("http://localhost:9999", allowlist) is False


def test_cors_settings_never_use_a_wildcard_regex():
    from deeptutor.api.main import _build_cors_settings

    settings = _build_cors_settings()
    assert settings["allow_origin_regex"] is None
    assert settings["mode"] == "explicit"
    assert settings["allow_origins"] == build_cors_allowlist()


def test_websocket_handshake_from_foreign_origin_is_rejected():
    from deeptutor.api.routers.unified_ws import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app, raise_server_exceptions=False)

    with pytest.raises(WebSocketDisconnect) as excinfo:
        with client.websocket_connect(
            "/ws", headers={"origin": "https://evil.example"}
        ):
            pass

    assert excinfo.value.code == 4403
