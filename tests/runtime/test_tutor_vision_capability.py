"""The tutor reads vision support from the contract, never assumes it (LEAR-90).

A hardcoded ``_vision_supported = True`` on the ``rag`` tool sent page images to
whatever model happened to be configured, including text-only ones. The flag now
follows the ``vision`` capability the role's alias declares in inference.yaml.
"""

from __future__ import annotations

from types import SimpleNamespace

import yaml

from deeptutor.capabilities.mastery.pydantic_runtime import tutor as tutor_module
from deeptutor.capabilities.mastery.pydantic_runtime.tutor_tools import MasteryTools
from deeptutor.inference_contract import ResolvedRole


def _tools() -> MasteryTools:
    executor = MasteryTools.__new__(MasteryTools)
    executor.mastery = SimpleNamespace(augment_kwargs=lambda _n, a, _c: dict(a))
    executor.context = SimpleNamespace(metadata={}, knowledge_bases=["kb"])
    executor.vision_supported = False
    return executor


def _role(*capabilities: str) -> ResolvedRole:
    return ResolvedRole(
        name="tutor",
        alias="primary",
        thinking=False,
        timeout_seconds=30,
        first_event_timeout_seconds=20,
        capabilities=capabilities,
        profile={},
        custom_parameters={},
    )


def test_rag_binding_follows_a_text_only_role():
    bound = _tools()._bind("rag", {"query": "photosynthesis"}, SimpleNamespace())
    assert bound["_vision_supported"] is False


def test_rag_binding_follows_a_vision_role():
    executor = _tools()
    executor.vision_supported = True
    bound = executor._bind("rag", {"query": "photosynthesis"}, SimpleNamespace())
    assert bound["_vision_supported"] is True


def test_other_tools_do_not_carry_the_vision_flag():
    bound = _tools()._bind("read_source", {"path": "a.md"}, SimpleNamespace())
    assert "_vision_supported" not in bound


def test_tutor_role_reads_vision_from_the_declared_capabilities(monkeypatch):
    monkeypatch.setattr(
        tutor_module,
        "get_inference_port",
        lambda: SimpleNamespace(resolve=lambda _r: _role("tools", "vision")),
    )
    assert tutor_module.tutor_role_supports_vision() is True

    monkeypatch.setattr(
        tutor_module,
        "get_inference_port",
        lambda: SimpleNamespace(resolve=lambda _r: _role("tools")),
    )
    assert tutor_module.tutor_role_supports_vision() is False


def test_an_unresolvable_contract_reads_as_text_only(monkeypatch):
    def explode(_role):
        raise RuntimeError("no contract")

    monkeypatch.setattr(
        tutor_module, "get_inference_port", lambda: SimpleNamespace(resolve=explode)
    )
    assert tutor_module.tutor_role_supports_vision() is False


def test_shipped_contract_declares_vision_for_the_chat_aliases():
    """The default deployment keeps images; the change must not silently drop them."""
    from pathlib import Path

    shipped = Path(__file__).resolve().parents[2] / "deeptutor" / "inference.yaml"
    document = yaml.safe_load(shipped.read_text(encoding="utf-8"))
    tutor_alias = document["roles"]["tutor"]["alias"]
    assert "vision" in document["aliases"][tutor_alias]["capabilities"]
