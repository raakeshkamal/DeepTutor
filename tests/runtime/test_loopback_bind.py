"""Loopback by default; non-loopback without auth fails fast (LEAR-87)."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from deeptutor.runtime.launcher import (
    is_loopback_host,
    require_loopback_or_auth,
    start,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "localhost", "::1", "[::1]", " LOCALHOST "],
)
def test_loopback_hosts(host):
    assert is_loopback_host(host) is True


@pytest.mark.parametrize(
    "host",
    ["0.0.0.0", "192.168.1.5", "10.0.0.2", "example.com", ""],
)
def test_non_loopback_hosts(host):
    assert is_loopback_host(host) is False


def test_non_loopback_without_auth_fails_fast_with_one_message():
    with pytest.raises(SystemExit, match="Refusing to bind 0.0.0.0 without auth"):
        require_loopback_or_auth("0.0.0.0", auth_enabled=False)


def test_loopback_without_auth_passes():
    require_loopback_or_auth("127.0.0.1", auth_enabled=False)


def test_non_loopback_with_auth_passes():
    require_loopback_or_auth("0.0.0.0", auth_enabled=True)


def test_launcher_start_defaults_to_loopback():
    assert inspect.signature(start).parameters["host"].default == "127.0.0.1"


def test_dev_script_defaults_to_loopback_hostname():
    source = (ROOT / "web" / "scripts" / "dev.mjs").read_text(encoding="utf-8")
    assert '"--hostname", "127.0.0.1"' in source
