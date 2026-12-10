"""``deeptutor doctor`` reports exactly what is missing (LEAR-89)."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from deeptutor_cli.main import app


@pytest.fixture()
def doctor_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path / "home"))
    return tmp_path


def test_doctor_reports_missing_key_and_knowledge_base(doctor_env, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_ROUTER_PRIMARY_KEY", raising=False)

    result = CliRunner().invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "YAML" in result.output
    assert "Key" in result.output and "missing" in result.output
    assert "DEEPTUTOR_ROUTER_PRIMARY_KEY" in result.output
    assert "Knowledge base missing" in result.output
    assert "Ports" in result.output


def test_doctor_ready_with_key_and_knowledge_base(doctor_env, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_ROUTER_PRIMARY_KEY", "dummy-fixture-key")
    from deeptutor.knowledge.manager import KnowledgeBaseManager

    monkeypatch.setattr(
        KnowledgeBaseManager, "list_knowledge_bases", lambda _self: ["example-kb"]
    )

    result = CliRunner().invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "Key" in result.output and "present" in result.output
    assert "example-kb" in result.output
    assert "Doctor: ready" in result.output
