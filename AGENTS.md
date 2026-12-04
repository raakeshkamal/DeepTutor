# DeepTutor — mastery-only build

This branch (`cleanup/mastery-only`) is a deliberately reduced DeepTutor. It is
not the upstream product. One capability, thirteen tools, one language, one
knowledge base, no web tools, no settings screen, no desktop app.

## What exists

- **Entry points:** CLI (`deeptutor`), WebSocket `/ws`, Python SDK, plus a
  minimal Next.js frontend. All turns go through `TurnApplicationService` and
  `ChatOrchestrator`, which always selects `mastery_path`.
- **One capability:** `mastery_path`, stages `responding` and `grading`,
  implemented in `deeptutor/capabilities/mastery/`.
- **Thirteen tools:** `mastery_prepare_lesson`, `mastery_status`, `mastery_quiz`,
  `mastery_assess`, `mastery_grade`, `mastery_note_explained`,
  `mastery_skip_question`, `mastery_mode`, `mastery_profile`,
  `mastery_defer_objective`, `rag`, `read_source`,
  `ask_user`. `compose_enabled_tools()` returns exactly this list and ignores
  all composer toggles, context gates and whitelists.
- **Six module manifests:** `core`, `parsing`, `knowledge`, `mastery`, `server`,
  `providers` in `deeptutor/modules/manifests/`. `deeptutor/modules/catalog.py`
  validates them. `module_enabled()` returns `False` for legacy probes of
  deleted modules instead of raising.
- **Knowledge base:** one parser (`text_only`) with PyMuPDF page images; one
  embedding profile (`cohere/embed-5-fast`, 2048 dimensions) through OpenRouter;
  one KB named `rust-month-of-lunches`. Build it with
  `deeptutor kb create <name> --doc <file>`. A stale index stops teaching.
- **Settings:** JSON/YAML files under `data/user/settings/` in `DEEPTUTOR_HOME`.
  Project-root `.env` files are ignored. No settings UI.
- **Routers:** manifest-driven registration via `deeptutor/api/module_routes.py`.
  `deeptutor/api/routers/mastery_compat.py` serves empty read-only payloads for
  shared-shell probes into features that no longer exist.
- **Language:** English only (`web/locales/en/`, `i18n/init.ts`).

## What does not exist

Chat as a selectable capability, `deep_solve`, `deep_research`, `visualize`,
`math_animator`, `video_lesson`, `audio_overview`, `immersive_reading`,
notebooks, co-writer, books, partners/IM channels, subagents, plugins, visualizer
widgets, calendar/task board, MCP/CLI deferred tools, memory, question bank,
web search/fetch, image/video generation, voice, the desktop Electron app and
its release workflows. `USER_TOGGLEABLE_TOOL_NAMES` is empty. `web_search` and
`web_fetch` are neither registered nor mountable.

The upstream desktop release rule (Intel Mac + Apple Silicon DMGs + Windows
installer/portable ZIP for every version) does **not** apply on this branch;
see `docs-for-dev/cleanup-contract.md`.

## Local verification harness

`/srv/deeptutor-mastery/` holds an isolated runtime home and a loopback-only
stack: Next dev on `127.0.0.1:3782`, uvicorn on `127.0.0.1:8001`, fake OpenAI
upstream on `127.0.0.1:4098`. There is no LiteLLM port any more: the router runs
inside the API process, so port 4000 is free. All keys are dummy fixtures; no
live provider is contacted.
`bin/verify_round2.sh full|quick|clean-install` runs the gates; `bin/ws_turn.py`
runs a real WebSocket mastery turn with `rag` retrieval from a fixture KB.
Run pytest with the API stopped and a separate runtime home (the runtime lease
is exclusive, and a fixture KB skews KB-manager docstore-read assertions).
The backend log must stay free of ERROR/CRITICAL lines: dead lifecycle hooks in
a manifest once repeated a ModuleNotFoundError every few seconds while every
other gate passed.

## Repeatable analyses

- `scripts/reachability.py` — reachable vs orphan Python files from the app,
  CLI, facade, manifests and MasteryPathCapability; `--json`, `--bucket`,
  `--check`.
- `scripts/web_reachability.py` — reachable vs orphan TypeScript files from the
  mastery routes, auth, layout and retained web tests.
- `scripts/check_references.py` — resolves every string-declared reference in
  the six manifests (lifecycle hooks, class paths, config models, routes,
  commands, manifest paths, dynamic `__getattr__` siblings, importlib strings).
  Wired into pytest and `verify_round2.sh`; a new cleanup cannot delete a file
  a manifest names.
- `scripts/log_gate.py` — fails on ERROR/CRITICAL lines, tracebacks and import
  exceptions in the backend log. Its allowlist names exactly two WARNING-level
  patterns and is documented in the script. Run it after a mastery turn and for
  the final five-minute window.
- `tests/runtime/test_inference_router.py` — the gateway surface, with no port
  and no proxy process. `deeptutor/inference.yaml` is the single source for
  deployments, fallbacks, credentials and capabilities. The `fallbacks` key
  under `router.settings` is optional: delete it and the router serves only the
  group a role names. Removing that key is the supported way to disable the
  fallback. Credentials are resolved by the `secrets` block into the process
  environment, so no key is written into the repository.

## Contract

`docs-for-dev/cleanup-contract.md` is the test oracle (13 tools, turn contract,
KB build contract, deviations, verification results, remaining work).
`docs-for-dev/CLEANUP_PLAN.md` is the original schedule. Do not restore deleted
features to make a gate pass; report the blocker instead.
