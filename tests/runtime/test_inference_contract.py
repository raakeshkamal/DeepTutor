"""The inference contract is data, so it must be validated as data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from deeptutor.inference_contract import (
    ContractError,
    ContractInferencePort,
    InferencePort,
    contract_json_schema,
    get_inference_port,
    load_contract,
)


ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "deeptutor" / "inference.yaml"

# The shipped contract names these variables; a test supplies stand-in values
# so the document can be validated without a real credential anywhere.
SECRET_ENVS = ("DEEPTUTOR_ROUTER_PRIMARY_KEY", "DEEPTUTOR_ROUTER_SECONDARY_KEY")


@pytest.fixture(autouse=True)
def _stand_in_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SECRET_ENVS:
        monkeypatch.setenv(name, f"fixture-{name.lower()}")


def test_shipped_contract_loads_and_resolves_every_role() -> None:
    contract = load_contract(CONTRACT)
    assert contract.schema_version == 2
    port: InferencePort = ContractInferencePort(contract)
    for role in contract.roles:
        resolved = port.resolve(role)
        assert resolved.alias in contract.aliases
        assert resolved.timeout_seconds > 0


def test_every_alias_is_a_declared_deployment() -> None:
    contract = load_contract(CONTRACT)
    served = {deployment.model_name for deployment in contract.router.deployments}
    assert set(contract.aliases) == served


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
    raw["session"]["header"] = "${DEEPTUTOR_TEST_MISSING_URL}"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    monkeypatch.delenv("DEEPTUTOR_TEST_MISSING_URL", raising=False)
    with pytest.raises(ContractError, match="DEEPTUTOR_TEST_MISSING_URL"):
        load_contract(path)


def test_environment_reference_expands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = yaml.safe_load((CONTRACT).read_text())
    raw["session"]["header"] = "${DEEPTUTOR_TEST_URL}"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    monkeypatch.setenv("DEEPTUTOR_TEST_URL", "x-expanded-session")
    assert load_contract(path).session.header == "x-expanded-session"


def test_unsupported_effort_is_rejected(tmp_path: Path) -> None:
    from deeptutor.inference_contract import ContractInferencePort

    raw = yaml.safe_load((CONTRACT).read_text())
    # "minimal" is in the canonical order but is not declared for dt-main.
    raw["roles"]["tutor"]["thinking"] = "minimal"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    port = ContractInferencePort(load_contract(path))
    with pytest.raises(ContractError, match="asks for 'minimal'"):
        port.resolve("tutor")


def test_effort_fallback_rounds_down(tmp_path: Path) -> None:
    from deeptutor.inference_contract import ContractInferencePort

    raw = yaml.safe_load((CONTRACT).read_text())
    # Drop "medium" from the declared set, then ask for it. Rounding down lands
    # on "low", the highest declared level below it in the canonical order.
    raw["aliases"]["dt-main"]["reasoning_effort_levels"] = ["low", "high", "max"]
    raw["roles"]["tutor"]["thinking"] = "medium"
    raw["request"]["effort_fallback"] = "down"
    path = tmp_path / "inference.yaml"
    path.write_text(yaml.safe_dump(raw))
    port = ContractInferencePort(load_contract(path))
    assert port.resolve("tutor").thinking == "low"


def test_unknown_role_and_unknown_alias_are_explicit() -> None:
    port = get_inference_port()
    with pytest.raises(ContractError, match="Unknown role"):
        port.resolve("not-a-role")
    with pytest.raises(ContractError, match="Unknown alias"):
        port.supports("not-an-alias", "tools")


def test_an_explicit_contract_path_is_never_silently_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = tmp_path / "inference.yaml"
    broken.write_text("schema_version: 2\nroles: {}\n")
    monkeypatch.setenv("DEEPTUTOR_INFERENCE_CONFIG", str(broken))
    with pytest.raises(ContractError):
        load_contract()


def test_schema_is_exportable_for_ci() -> None:
    schema = contract_json_schema()
    assert schema["properties"]["schema_version"]
    assert "roles" in schema["properties"]
    json.dumps(schema)
