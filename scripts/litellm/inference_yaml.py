"""Standalone reader for the shared inference contract.

The LiteLLM proxy runs from ``scripts/litellm`` with its own interpreter, so
it cannot import the ``deeptutor`` package. It reads the same root-level
``inference.yaml`` directly with PyYAML instead. No model decision lives here.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml

CONTRACT_PATH_ENV = "DEEPTUTOR_INFERENCE_CONFIG"
ROOT_CONTRACT = Path(__file__).resolve().parents[2] / "deeptutor" / "inference.yaml"


def load_inference_yaml() -> dict:
    """Return the raw contract mapping, or raise a clear error."""
    explicit = os.environ.get(CONTRACT_PATH_ENV, "").strip()
    path = Path(explicit).expanduser() if explicit else ROOT_CONTRACT
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RuntimeError(f"Cannot read inference contract {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise RuntimeError(f"inference.yaml at {path} must be a mapping.")
    if raw.get("schema_version") != 1:
        raise RuntimeError(f"Unsupported inference.yaml schema_version at {path}.")
    return raw


def proxy_policy() -> dict:
    return load_inference_yaml()["proxy"]


def catalog_labels() -> dict:
    return load_inference_yaml()["catalog"]
