"""Secrets resolve without priming os.environ or mutating litellm (LEAR-105)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from deeptutor.inference_contract import (
    expanded_model_list,
    load_contract,
    resolve_secrets,
    secret_value,
)
from deeptutor.services.llm import inference_router

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ROOT / "deeptutor" / "inference.yaml"


def _minimal_contract(tmp_path: Path) -> Path:
    document = {
        "schema_version": 2,
        "session": {"header": "x-test-session", "placeholder": "__placeholder__"},
        "secrets": [
            {
                "env": "DT_FILE_KEY",
                "sources": [{"file": "secret.json", "path": "k"}],
            }
        ],
        "router": {
            "deployments": [
                {
                    "model_name": "m",
                    "litellm_params": {
                        "model": "openai/x",
                        "api_key": "${DT_FILE_KEY}",
                        "timeout": 5,
                        "max_retries": 0,
                    },
                    "model_info": {"id": "m-1", "mode": "chat"},
                }
            ],
            "settings": {"num_retries": 0, "timeout": 5},
        },
        "aliases": {"m": {"capabilities": ["tools"], "reasoning_effort_levels": []}},
        "roles": {"tutor": {"alias": "m", "thinking": False, "timeout_seconds": 30}},
    }
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    return path


def test_resolve_secrets_returns_values_without_priming_environ(monkeypatch):
    monkeypatch.setenv("DT_SRC", "from-env")
    monkeypatch.delenv("DT_X", raising=False)
    raw = {"secrets": [{"env": "DT_X", "sources": [{"env": "DT_SRC"}]}]}

    resolved = resolve_secrets(raw)

    assert resolved == {"DT_X": "from-env"}
    assert "DT_X" not in os.environ


def test_file_sourced_secret_expands_without_entering_environ(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    monkeypatch.delenv("DT_FILE_KEY", raising=False)
    (tmp_path / "secret.json").write_text(json.dumps({"k": "file-value"}), encoding="utf-8")

    contract = load_contract(_minimal_contract(tmp_path))

    # Credentials stay literal until first model use (LEAR-84).
    deployment = contract.router.deployments[0]
    assert deployment.litellm_params["api_key"] == "${DT_FILE_KEY}"
    assert "DT_FILE_KEY" not in os.environ

    expanded = expanded_model_list(contract)
    assert expanded[0]["litellm_params"]["api_key"] == "file-value"
    assert "DT_FILE_KEY" not in os.environ


def test_secret_value_reads_environ_first(monkeypatch):
    monkeypatch.setenv("DT_DIRECT", "direct-value")
    assert secret_value("DT_DIRECT") == "direct-value"
    assert secret_value("DT_DEFINITELY_MISSING_XYZ") == ""


def test_build_router_mutates_no_globals_or_environ(monkeypatch):
    import litellm

    monkeypatch.setenv("DEEPTUTOR_ROUTER_PRIMARY_KEY", "dummy")
    monkeypatch.setenv("DATABASE_URL", "postgres://sentinel/db")
    # suppress_debug_info is excluded: litellm.Router flips it internally
    # during construction. The globals our old startup hardening assigned
    # (drop_params, cache, message logging, redaction) must not move.
    before = (
        litellm.drop_params,
        litellm.cache,
        litellm.turn_off_message_logging,
        litellm.redact_messages_in_exceptions,
    )

    inference_router.build_router(load_contract(SHIPPED))

    after = (
        litellm.drop_params,
        litellm.cache,
        litellm.turn_off_message_logging,
        litellm.redact_messages_in_exceptions,
    )
    assert after == before
    assert os.environ["DATABASE_URL"] == "postgres://sentinel/db"
