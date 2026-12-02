# LLM interface contract

One rule: the application never decides what a model does. It names a role and
asks one port. Everything about inference lives in
`deeptutor/inference.yaml`. That path is inside the package, so a built wheel
ships the default.

## The file

`deeptutor/inference.yaml` is a versioned document. `schema_version` lets it
change shape without a code change. The Python definition is
`deeptutor/inference_contract.py`. It uses Pydantic with `extra="forbid"`, so a
typo or an unknown key fails at load time. Export the schema for offline checks
with:

```bash
python -m deeptutor.inference_contract --check
python -m deeptutor.inference_contract --schema > inference.schema.json
```

Resolution order for the file:

1. `${DEEPTUTOR_INFERENCE_CONFIG}` — an explicit path.
2. `${DEEPTUTOR_HOME}/data/user/settings/inference.yaml` — a runtime override.
3. `deeptutor/inference.yaml` beside the contract module — the shipped default.

A `${NAME}` value reads an environment variable. A missing variable raises
`ContractError`. Secrets are never written into the file. Only a variable name
is ever stored there.

## The port

`InferencePort` in `deeptutor/inference_contract.py` is a `typing.Protocol`.
Application code depends on that interface, not on a provider SDK. The only
implementation is `ContractInferencePort`, which resolves a role into a
`ResolvedRole`: alias, thinking level, timeouts, capabilities and profile.

The resolver checks capabilities before any request. If a role asks for an
effort the alias does not declare, `request.effort_fallback` decides. The
default `reject` fails loudly. `down` rounds to the nearest declared level.

`GatewaySettings.base_url` and every master endpoint come from the gateway
section. Ports are declared under `ports`. The application sees one
OpenAI-compatible address: `http://127.0.0.1:4000/v1/chat/completions` by
default.

## What moved out of Python

| Old home | Now declared in |
| --- | --- |
| `pydantic_runtime/factory.py`: `_GATEWAY_URL`, `_BUDGETS`, `Thinking(effort=...)`, `OpenAIModelProfile(...)`, timeouts | `gateway`, `roles`, `aliases`, `request` |
| `services/llm/reasoning_params.py`: provider style and pattern tables | `provider_thinking` |
| `learning/source_support.py`: `DEFAULT_SETTINGS`, threshold, page cap | `decision` |
| `scripts/litellm/configure.py`: chat and task labels, aliases, effort | `catalog` |
| `scripts/litellm/proxy_hooks.py`: Go model names, status set, headers | `proxy` |

`scripts/litellm/` runs with the pinned LiteLLM interpreter, which cannot
import the `deeptutor` package. It reads the same YAML through
`scripts/litellm/inference_yaml.py`, a standalone PyYAML reader. It still has
no model decisions of its own.

## What stays as code

Teaching and grading logic, the 14-tool contract, request and response
translation, retry loops, the port interface, the config loader, and the
validator. These own behaviour, not model facts.

## Verification

`tests/runtime/test_inference_contract.py` checks strictness, reference
integrity, environment expansion, capability rejection, effort fallback, and
the budget values the mastery runtime reads. Any change to the YAML must also
pass `scripts/check_references.py`, `scripts/reachability.py --check`, the
pytest suite, and the offline proxy tests.
