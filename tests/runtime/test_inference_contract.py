"""The inference contract is data, so it must be validated as data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from deeptutor.inference_contract import (
    ContractError,
    InferencePort,
    contract_json_schema,
    get_inference_port,
    load_contract,
)


ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "deeptutor" / "inference.yaml"


def test_shipped_contract_loads_and_resolves_every_role() -> None:
    contract = load_contract(CONTRACT)
    assert contract.schema_version == 1
    port: InferencePort = get_inference_port()
    assert isinstance(port.base_url, str)
    for role in contract.roles:
        resolved = port.resolve(role)
        assert resolved.alias in contract.aliases
        assert resolved.timeout_seconds > 0


def test_factory_budgets_come_from_the_contract() -> None:
    from deeptutor.capabilities.mastery.pydantic_runtime.factory import AgentFactory

    roles = load_contract(CONTRACT).roles
    for role, spec in roles.items():
        budget = AgentFactory.budget(role)
        assert budget.timeout == spec.timeout_seconds
        assert budget.usage_limits is None


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    raw = yaml.safe_load((CONTRACT).read_text())
    raw["tutor_teperature"] = 0.4  # a typo must not silently become a default
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ContractError, match="extra_forbidden|Extra inputs"):
        load_contract(path)


def test_unknown_alias_reference_is_rejected(tmp_path: Path) -> None:
    raw = yaml.safe_load((CONTRACT).read_text())
    raw["roles"]["tutor"]["alias"] = "no-such-alias"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ContractError, match="not declared in aliases"):
        load_contract(path)


def test_environment_reference_fails_loudly_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = yaml.safe_load((CONTRACT).read_text())
    raw["gateway"]["base_url"] = "${DEEPTUTOR_TEST_MISSING_URL}"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    monkeypatch.delenv("DEEPTUTOR_TEST_MISSING_URL", raising=False)
    with pytest.raises(ContractError, match="DEEPTUTOR_TEST_MISSING_URL"):
        load_contract(path)


def test_environment_reference_expands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = yaml.safe_load((CONTRACT).read_text())
    raw["gateway"]["base_url"] = "${DEEPTUTOR_TEST_URL}"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    monkeypatch.setenv("DEEPTUTOR_TEST_URL", "http://127.0.0.1:4999/v1")
    assert load_contract(path).gateway.base_url == "http://127.0.0.1:4999/v1"


def test_unsupported_effort_is_rejected(tmp_path: Path) -> None:
    from deeptutor.inference_contract import ContractInferencePort

    raw = yaml.safe_load((CONTRACT).read_text())
    raw["roles"]["tutor"]["thinking"] = "xhigh"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    port = ContractInferencePort(load_contract(path))
    with pytest.raises(ContractError, match="asks for 'xhigh'"):
        port.resolve("tutor")


def test_effort_fallback_rounds_down(tmp_path: Path) -> None:
    from deeptutor.inference_contract import ContractInferencePort

    raw = yaml.safe_load((CONTRACT).read_text())
    # "max" is above "xhigh" in the canonical order, so rounding down from
    # xhigh lands on "high", the highest declared level it may use.
    raw["roles"]["tutor"]["thinking"] = "xhigh"
    raw["request"]["effort_fallback"] = "down"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    port = ContractInferencePort(load_contract(path))
    assert port.resolve("tutor").thinking == "high"


def test_ports_and_unknown_role_are_explicit() -> None:
    port = get_inference_port()
    assert port.endpoint("chat").endswith("/chat/completions")
    with pytest.raises(ContractError, match="Unknown port"):
        port.endpoint("not-a-port")
    with pytest.raises(ContractError, match="Unknown role"):
        port.resolve("not-a-role")


def test_schema_is_exportable_for_ci() -> None:
    schema = contract_json_schema()
    assert schema["properties"]["schema_version"]
    assert "roles" in schema["properties"]
    json.dumps(schema)
