# DeepTutor — mastery-only build

This branch is a deliberately reduced DeepTutor. It is not the upstream
product. One capability, thirteen tools, one language, one knowledge base,
no web tools, no settings screen, no desktop app.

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
  one operator-configured knowledge base. Build it with
  `deeptutor kb create <name> --doc <file>`. A stale index stops teaching.
- **Settings:** JSON/YAML files under `data/user/settings/` in `DEEPTUTOR_HOME`.
  Project-root `.env` files are ignored. No settings UI.
- **Frontend shell:** the `(workspace)` route group no longer mounts `AppShell`.
  Every route in it is a mastery page, so each page carries its own header and
  runs the full window. `components/space/learning/mastery-ui.css` is generated
  from the mockup by `scripts/build_mastery_ui_css.py` and every rule in it is
  scoped under `.mastery-ui`; `mastery-ui-app.css` holds the few rules the
  mockup cannot express and says why for each. A mastery session has three
  views in its header tabs — Study (the conversation, with the current
  objective's gate card and the session-stats column), Review (the path's
  spaced-repetition pile, answering in place) and Outline (the whole map) —
  switched by the URL hash (`#study` / `#review` / `#outline`). That tab bar
  is the only Study/Review/Outline control on the screen: there is no tutor
  mode switch in the UI (the tutor changes its own mode with `mastery_mode`),
  and the rail does not repeat the word Outline in its heading.
  The study composer is the mockup's simplified one-row box (reply input,
  context chip, send), applied under a `.mastery-composer` scope in
  `mastery-ui-app.css` over the shared `StandaloneComposer` machinery.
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

## Local run and verification

- Run the stack with `deeptutor start` (loopback binds by default) or the
  backend alone with `deeptutor serve`. Ports come from settings.
- Run pytest with the API stopped and a separate `DEEPTUTOR_HOME` runtime
  home: the runtime lease is exclusive, and a fixture knowledge base skews
  KB-manager docstore-read assertions.
- The backend log must stay free of ERROR/CRITICAL lines: dead lifecycle hooks in
  a manifest once repeated an import error every few seconds while every
  other gate passed. Check logs with `scripts/log_gate.py`.

## Repeatable analyses

- `scripts/reachability.py` — reachable vs orphan Python files from the app,
  CLI, facade, manifests and MasteryPathCapability; `--json`, `--bucket`,
  `--check`.
- `scripts/build_mastery_ui_css.py` — regenerates
  `web/components/space/learning/mastery-ui.css` from
  `mockups/frontend-redesign/render/`, scoping `:root`, `body` and
  `body[data-theme="dark"]` onto `.mastery-ui`. Never edit the output by hand.
- `scripts/web_reachability.py` — reachable vs orphan TypeScript files from the
  mastery routes, auth, layout and retained web tests.
- `scripts/check_references.py` — resolves every string-declared reference in
  the six manifests (lifecycle hooks, class paths, config models, routes,
  commands, manifest paths, dynamic `__getattr__` siblings, importlib strings).
  Wired into pytest; a new cleanup cannot delete a file a manifest names.
- `scripts/log_gate.py` — fails on ERROR/CRITICAL lines, tracebacks and import
  exceptions in the backend log. Its allowlist names exactly two WARNING-level
  patterns and is documented in the script. Run it after a mastery turn and for
  the final five-minute window.
- `tests/runtime/test_inference_router.py` — the gateway surface, with no port
  and no proxy process. `deeptutor/inference.yaml` is the single source for
  deployments, fallbacks, credentials and capabilities. The `fallbacks` key
  under `router.settings` is optional: delete it and the router serves only the
  group a role names. Removing that key is the supported way to disable the
  fallback. Credentials are resolved by the `secrets` block into deployment
  parameters during expansion, never into the process environment, so no key
  is written into the repository.

## Contract

`docs-for-dev/cleanup-contract.md` is the test oracle (13 tools, turn contract,
KB build contract, deviations, verification results, remaining work).
Do not restore deleted features to make a gate pass; report the blocker instead.
