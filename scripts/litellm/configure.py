"""Opt in the active catalog after proxy checks; keep embedding identity untouched."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil

try:
    from inference_yaml import catalog_labels, load_inference_yaml
except ImportError:  # imported as scripts.litellm.configure
    from scripts.litellm.inference_yaml import catalog_labels, load_inference_yaml

# Every label, alias, effort and capability comes from inference.yaml.
_CATALOG = catalog_labels()
_CONTRACT = load_inference_yaml()
_GATEWAY = _CONTRACT["gateway"]

CHAT_PROFILE_NAME = _CATALOG["chat_profile_name"]
CHAT_MODEL_NAME = _CATALOG["chat_model_name"]
TASK_PROFILE_NAME = _CATALOG["task_profile_name"]
TASK_MODEL_NAME = _CATALOG["task_model_name"]
TASK_MODEL_ROUTE = _CATALOG["task_model_route"]
CHAT_VISION = _CATALOG["chat_vision"]
CHAT_CONTEXT_WINDOW = _CATALOG["chat_context_window"]
CHAT_REASONING_EFFORT = _CATALOG["chat_reasoning_effort"]
CHAT_ALIAS = _CATALOG["chat_alias"]
OPENROUTER_ALIAS = _CATALOG["openrouter_alias"]
LEGACY_OPENROUTER_MODEL = _CATALOG["legacy_openrouter_model"]
LITELLM_CONNECTION_ID = _CATALOG["litellm_connection_id"]
PLACEHOLDER_SESSION = _CATALOG["placeholder_session"]


def _move_background_jobs_to_go(out: dict) -> None:
    """Background jobs use the free Go route; their selection IDs stay put."""
    task = out["services"].get("task")
    if not task or not task.get("active_profile_id"):
        return
    profile = next((p for p in task.get("profiles", []) if p["id"] == task["active_profile_id"]), None)
    if profile is None or profile.get("connection_id") != "conn-litellm":
        return
    model = next((m for m in profile.get("models", []) if m["id"] == task.get("active_model_id")), None)
    # Rename only a previous chat pin; leave a foreign choice alone.
    if model is None or model.get("model") not in {CHAT_ALIAS, OPENROUTER_ALIAS, TASK_MODEL_ROUTE}:
        return
    profile["name"] = TASK_PROFILE_NAME
    model.update(
        name=TASK_MODEL_NAME, model=TASK_MODEL_ROUTE,
        context_window=CHAT_CONTEXT_WINDOW, reasoning_effort=CHAT_REASONING_EFFORT,
    )
    model.setdefault("capabilities", {})["vision"] = CHAT_VISION


def proxy_catalog(catalog: dict, local_key: str) -> dict:
    """Keep existing chat selection IDs, and preserve the exact embedding profile."""
    out = deepcopy(catalog)
    profiles = out["services"]["llm"]["profiles"]
    service = out["services"]["llm"]
    main = next(p for p in profiles if p["id"] == service["active_profile_id"])
    model = next(m for m in main["models"] if m["id"] == service["active_model_id"])
    if model["model"] == CHAT_ALIAS:
        # Upgrade existing installs to the Ember limits and capabilities.
        model.setdefault("capabilities", {})["vision"] = CHAT_VISION
        # Re-running after a model swap refreshes the visible label and limits.
        main["name"] = CHAT_PROFILE_NAME
        model.update(name=CHAT_MODEL_NAME, context_window=CHAT_CONTEXT_WINDOW)
        _move_background_jobs_to_go(out)
        return out
    if model["model"] != LEGACY_OPENROUTER_MODEL:
        raise ValueError("The active model changed; inspect it before configuring this wrapper.")
    headers = {_GATEWAY["session_header"]: PLACEHOLDER_SESSION}
    connection = {
        "id": LITELLM_CONNECTION_ID, "name": "LiteLLM local", "provider": "custom",
        "api_key": local_key, "base_url": _GATEWAY["base_url"],
        "api_format": "openai_chat", "api_version": "", "extra_headers": headers,
    }
    if any(c["id"] == connection["id"] for c in out.get("connections", [])):
        raise ValueError("A conn-litellm connection already exists; do not overwrite it.")
    out.setdefault("connections", []).append(connection)
    original = deepcopy(main)
    for profile in (main, original):
        profile.update(
            binding="custom", connection_id=connection["id"], api_key=local_key,
            base_url=connection["base_url"], api_format="openai_chat",
            wire_api="chat_completions", extra_headers=deepcopy(headers),
        )
    main["name"] = CHAT_PROFILE_NAME
    model.update(name=CHAT_MODEL_NAME, model=CHAT_ALIAS, context_window=CHAT_CONTEXT_WINDOW, reasoning_effort=CHAT_REASONING_EFFORT)
    # DeepTutor sees the Custom alias, not the upstream model ID.
    model.setdefault("capabilities", {})["vision"] = CHAT_VISION
    original["id"] = "llm-profile-litellm-openrouter"
    original["name"] = CHAT_PROFILE_NAME
    original["models"] = [deepcopy(next(m for m in original["models"] if m["id"] == service["active_model_id"]))]
    original["models"][0].update(id="llm-model-litellm-muse", model=OPENROUTER_ALIAS)
    profiles.append(original)
    # Background jobs share the Go allowance instead of paid OpenRouter.
    task = out["services"].setdefault("task", {})
    if not task.get("active_profile_id") and not task.get("profiles"):
        task_profile = deepcopy(main)
        task_profile["id"] = "task-profile-litellm-go"
        task_model = deepcopy(next(m for m in main["models"] if m["id"] == service["active_model_id"]))
        task_model.update(id="task-model-litellm-go", name=TASK_MODEL_NAME, model=TASK_MODEL_ROUTE)
        task_profile["models"] = [task_model]
        task.update(
            active_profile_id=task_profile["id"],
            active_model_id=task_model["id"], profiles=[task_profile],
        )
    assert out["services"]["embedding"] == catalog["services"]["embedding"]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write only after proxy tests succeed.")
    args = parser.parse_args()
    os.umask(0o077)
    home = Path(os.environ.get("DEEPTUTOR_HOME", str(Path.home() / "deeptutor"))).resolve()
    path = home / "data/user/settings/model_catalog.json"
    catalog = json.loads(path.read_text())
    key = (home / "litellm/proxy.key").read_text().strip()
    out = proxy_catalog(catalog, key)
    if not args.apply:
        print("Dry run: chat uses the paid Ember primary with a free Go fallback; background jobs and embeddings are unchanged.")
        return
    from deeptutor.services.config.model_catalog import ModelCatalogService

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = home / "backups" / f"pre-litellm-go-{stamp}"
    backup.mkdir(mode=0o700, parents=True)
    shutil.copy2(path, backup / path.name)
    start = home / "start.sh"
    if start.exists():
        shutil.copy2(start, backup / "start.sh")
    saved = ModelCatalogService(path).save(out)
    if saved["services"]["embedding"] != catalog["services"]["embedding"]:
        shutil.copy2(backup / path.name, path)
        raise RuntimeError("Embedding config changed during normalization; restored original catalog.")
    print(f"Catalog configured. Private rollback snapshot: {backup}")


if __name__ == "__main__":
    main()
