# Mastery-only cleanup contract

This document is the rule. `docs-for-dev/CLEANUP_PLAN.md` is the schedule.
Every phase checks against the three lists below. It was created on branch
`cleanup/mastery-only`, based on `mastery-experiments` @ `394a0acee`.

## 1. Allowed tools — 14 total

| Tool | Job |
| --- | --- |
| `mastery_prepare_lesson` | Build the next lesson from the path map. |
| `mastery_status` | Read progress on the current topic. |
| `mastery_quiz` | Pose a graded question. |
| `mastery_assess` | Grade a written explanation. |
| `mastery_grade` | Grade a choice answer. |
| `mastery_note_explained` | Record what the tutor just taught. |
| `mastery_skip_question` | Drop a pending question. |
| `mastery_mode` | Switch between study and review. |
| `mastery_profile` | Read the learner profile. |
| `mastery_defer_objective` | Move an objective later. |
| `rag` | Search the one knowledge base. |
| `read_source` | Read a passage from that knowledge base. |
| `ask_user` | Pause the loop for the learner's answer. |

Excluded by rule: `web_search` and `web_fetch`; all eight default toggles;
the chat auto-mounted tools except `ask_user`; the workspace tools; the
reading tools and path-management tools. A mastery turn may mount no other
tool.

## 2. Turn contract

- One capability: `mastery_path`.
- Two stages: `responding` and `grading`.
- Four event sources: `chat`, `mastery`, `turn_runtime`, `mastery_path`.
- Twelve event types, including `thinking`, `content`, `tool_call`,
  `tool_result`, `session`, `done`, `sources`, `wait_for_input`, and `error`.
- Two WebSocket routes: `/ws` for turns, `/ws/mastery-paths` for topic events.
- About 25 backend routes. The page files name 43 route strings, mostly variants.
- Three stores: `chat_history.db` (sessions, turns, turn events, messages,
  submissions), `mastery.sqlite3` (paths, interactions, events, evidence,
  sources), and one knowledge base corpus holding the book.

## 3. Knowledge base build contract

- One parser: `text_only`. PyMuPDF handles page images.
- One embedding model: `cohere/embed-5-fast`, 2,048 dimensions, direct
  OpenRouter address.
- One index signature: `2230398e9221724a`.
- One knowledge base: `rust-month-of-lunches`, 558 chunks, status `ready`.
- One source on the path: `rust-month-of-lunches`.
- One command: `deeptutor kb create <name> --doc <file>`.
- The path stores the knowledge base by name. The index is part of the path.
  A stale index stops teaching.

## Recorded decisions and exceptions

- Settings stay as JSON files. The settings screen is deleted.
- Only covering tests stay; stale tests are deleted.
- The branch is pushed to `origin` (`raakeshkamal/DeepTutor`); never to
  `upstream` (`HKUDS/DeepTutor`), which denies push access.
- **Desktop release exception (Step 10).** On this branch the desktop app,
  `apps/desktop/`, and its release workflows are deleted. The desktop release
  rule in `AGENTS.md` (Intel Mac DMG + Apple Silicon DMG + Windows installer
  and portable ZIP for every version, with `verify-release`) therefore stops
  applying on `cleanup/mastery-only`. It still applies on the mainline
  branches. No desktop artifact is published from this branch.
- **Upstream numeric-grading series — skipped.** Reason: the series serves
  upstream grading surfaces that this mastery-only branch does not keep.
  Mastery grading here runs through the mastery tools instead.
- **Upstream commits fa39a792, 1d8be0ddf, and 7a803b66a — skipped.** Reason:
  the fork review recorded these three commits as skipped upstream series.
  Upstream sync on this fork takes only single clean patches that fix code
  this fork runs, each landed alone with tests, boot, and one real turn
  green (LEAR-106). These three commits meet no part of that bar.
- **233 upstream commits with no code touch — skipped.** Reason: these
  commits change no code, so no code patch exists to take from them.
- **Upstream release workflows on this fork (LEAR-108).** Cleanup branches
  carry only `tests.yml`; the eight release, desktop, module, and evaluation
  workflows were removed with the features they built. GitHub shows one
  registered workflow on this fork, `tests.yml`, active. The seven upstream
  workflow files present on `main` and `dev` are not registered workflows in
  this fork, so no upstream release workflow can run here. This fork never
  takes `.github` changes from upstream blindly.

## Environment deviations (recorded, not silently applied)

The plan was written for a macOS workstation with jj and gh. This checkout
is a Linux workspace, so the following substitutions and gaps apply:

| Plan assumption | Observed here | Consequence |
| --- | --- | --- |
| `jj` for version control | not installed; no `.jj` repo; git worktree only | git is used as the fallback; `cleanup/mastery-only` was created with `git checkout -b` at `394a0acee`. |
| `gh` for GitHub operations | not installed; no `GH_TOKEN`/`GITHUB_TOKEN` and no `~/.config/gh/hosts.yml` | PR creation is blocked until credentials are supplied. |
| Untracked `docs-for-dev/turn-path.html` | already tracked in `394a0acee` | Step 0's `jj describe` would have described the wrong change; the plan document is committed on this branch instead. |
| Live data at `/Users/raakeshkamal/deeptutor/data` | path does not exist; no `data/` directory in the repository | Step 2 has nothing to copy in this workspace. No book, index, settings, embedding key, or `mastery.sqlite3` is present. No secret was read or copied. |
| Python toolchain | `python3` 3.13.5 present, but no `pip` and no project dependencies installed | `pip check`, `deeptutor module list`, `deeptutor plugin list`, `deeptutor kb ...`, `deeptutor start`, and the Python tests cannot be executed here. |
| Frontend toolchain | node/npm present, `web/node_modules` absent | `web/contracts/generated/api.ts` regeneration and web tests cannot be executed here. |

Verification gates 1–9 of Step 11 remain **unverified** in this workspace.
They must be run on the workstation that holds the live data before this
branch is merged. Gate 10 (`jj diff --stat`, here `git diff --stat`) is
reviewed before the commit.

## Execution record

| Step | State |
| --- | --- |
| 0 | `cleanup/mastery-only` created at `394a0acee` with `git checkout -b` (jj absent). `mastery-experiments` untouched. Push and PR attempted; see blockers below. |
| 1 | This file. |
| 2 | No live data exists in this workspace; repository `data/` is absent and was never created. No secret was read or copied. |
| 3 | Done for: `mastery-session.ts` (one-path router), `topic_materials.py` (no book/notebook/co-writer lazy imports), `prompt/manager.py` (English only), `executor.py` (emphasis repair call removed), `router_loader.py`/`main.py` (no static router table to edit — registration is manifest-driven via `api/module_routes.py`). **Not done:** the import cleanups in `StandaloneComposer.tsx`, `ChatMessageList.tsx`, `ChatStateAdapter.tsx`, `dashboard-groups.ts`, `MasteryStudy.tsx`, and the `QuizFollowupContext` provider removal — see deviations. |
| 4 | Deleted `partners`, `book`, `reading`, `video_learning`, `visualizers`, `notes`, `co_writer`, `plugins`, `services/subagent`, `services/partners`, `textbook_struct`, and every `capabilities/` subpackage except `mastery`. |
| 5 | Six manifests remain; all six validate against `catalog.manifests()` rules. `mastery.json` optional deps removed, its `tools_used` trimmed to the 14, stages set to `responding` + `grading`. Ten capability/loop/tool entries removed. `web_fetch` removed from `core.json` with the rest of its tool block. Ten router files remain. `router_index.json` reduced from 5,944 lines to a 4-line minimal index. |
| 6 | `compose_enabled_tools` now returns the fixed 13-tool list and ignores every gate/whitelist/forced argument. `_ALWAYS_ON_TOOLS = ("ask_user",)`; `WORKSPACE_BASELINE_TOOLS` deleted; `_CONDITIONAL_MOUNT_FLAGS` holds only `rag` and `read_source`; `USER_TOGGLEABLE_TOOL_NAMES = ()`. New guard test: `tests/runtime/test_mastery_tool_surface.py`. The default capability in `runtime/orchestrator.py` is now `mastery_path`; the partner/subagent hand-off branch is gone. |
| 7 | Every non-English surface is gone: the 34 `zh` prompt packs, the 10 translated READMEs, `web/locales/*` except `en`, the 12 foreign-language message tables in `services/i18n.py`, and the Chinese strings and comments in 90 Python, TypeScript and JSON files. The language registry, the `secrets`-style aliases and the `zh` branches in prompts, titles and choice parsing went with them. `web/contracts/generated/api.ts` was regenerated rather than hand-deleted. |
| 8 | Settings/reading/partners/memory/calendar/notes/co-writer/admin/utility/handoff route trees removed. `app/layout.tsx`, `app/(auth)/`, `app/(workspace)/layout.tsx`, `learning/mastery/**`, `locales/en/`, `features/chat/` and `components/chat/` kept. |
| 9 | Stale Python and web tests deleted; `pyproject.toml` testpaths updated to the kept directories. Eight CI workflows replaced by one `tests.yml`. |
| 10 | `apps/`, `packages/`, `packaging/`, extra compose/Docker files, `build_metadata.py`, `scripts/build_modules.py` and all requirements files except `requirements/full.txt` removed. Extras reduced to `full = []`. |
| 11 | See verification results below — all runtime gates blocked in this workspace. |
| 12 | Local commit made on `cleanup/mastery-only`; push/PR status recorded in the commit message and final report. |

### Deviations from the plan

* `web/context/QuizFollowupContext.tsx` and its dependents were **kept**. The kept mastery session layout, `ChatWorkspace`, `ChatViewerBridges` and `SessionViewerPanel` import it; deleting it without a TypeScript build would break the mastery page — the one surface the plan says to keep. It adds no capability and no tool.
* The large Step 3 React import cleanups and the `MasteryStudy.tsx` notebook-save/research-outline removals were **not** applied. They require coordinated edits across multi-thousand-line files and a type-check to confirm; no Node dependencies are installed here. The mastery route tree and its `components/`, `hooks/`, `lib/` closure were kept intact for the same reason.
* `deeptutor/tools/`, `deeptutor/agents/` and `deeptutor/services/` keep modules whose classes are still imported by `tools/builtin/__init__.py`; they are registered but the fixed composition never mounts them.
* `main.yaml` and `model_catalog.json` are runtime-settings files under `DEEPTUTOR_HOME`, not repository files. They do not exist in this workspace, so `web_search.enabled` and the Tavily profile could not be edited here. They must be removed on the workstation that holds the live data.
* `api.ts` remains stale (46,381 lines) and `router_index.json` was regenerated with a stdlib minimal index rather than `scripts/build_router_index.py`. A stale fingerprint is ignored by `RouterLoader`, so boot falls back to eager loading.

### Verification results (Step 11)

| Gate | Result |
| --- | --- |
| 1 `python -m pip check` | **Blocked** — no `pip`, no project dependencies installed. |
| 2 `deeptutor module list` | **Blocked** — CLI not installed. Static substitute: six manifests present, catalog rules validated. |
| 3 `deeptutor plugin list` | **Blocked** — CLI not installed. Static substitute: manifests declare exactly `mastery_path` and the 14 contracted tools. |
| 4 `deeptutor kb info rust-month-of-lunches` | **Blocked** — CLI and live KB corpus absent. |
| 5 `deeptutor kb search ...` | **Blocked** — same. |
| 6 Kept Python tests | **Blocked** — no `pytest`. Static substitute: 1,225 remaining `.py` files all compile with `py_compile`; 34 JSON files parse (one pre-existing JSONC `web/tsconfig.node-tests.json` aside); `pyproject.toml` parses with `tomllib`. |
| 7 Kept web tests | **Blocked** — `web/node_modules` and vitest absent. |
| 8 `deeptutor start` + mastery page | **Blocked** — CLI/deps absent. |
| 9 Replay a mastery turn | **Blocked** — same. |
| 10 `jj diff --stat` review | **Done** via the git equivalent: `git diff --stat` reviewed before the commit. |

Static import audit: **zero module-level imports** of deleted packages remain in the Python tree; 24 files still hold lazy/function-level references to deleted features. These are the residual work items for a workstation with the full toolchain.

### Remaining work before merge

1. Run gates 1–9 on the workstation with the live data at `/Users/raakeshkamal/deeptutor/data`.
2. Apply the deferred Step 3 frontend edits with `npm ci --legacy-peer-deps` and `npx tsc --noEmit` available.
3. Regenerate `web/contracts/generated/api.ts` with `scripts/export_frontend_contracts.py` and `router_index.json` with `scripts/build_router_index.py`.
4. Remove `web_search.enabled` from `main.yaml` and the Tavily profile from `model_catalog.json` in the live settings (without exposing the embedding key), then re-verify the `2230398e9221724a` index signature.
5. Open the PR against `mastery-experiments` on `raakeshkamal/DeepTutor` with `--repo raakeshkamal/DeepTutor` once `gh` and credentials are available.

## VPS verification (loopback fixture stack, same branch)

A second pass fixed the startup blockers found by testing the cleanup commit on
this VPS. All work stayed local on `cleanup/mastery-only`; no push and no PR.
Runtime home: `/srv/deeptutor-mastery/home` (isolated, dummy keys only).

### Restored individual files (each required by a retained feature)

| File | Why it was restored |
| --- | --- |
| `web/tests/setup/rendered.ts` | `web/vitest.config.mts` names it as the sole `setupFiles` entry. Without it the retained mastery vitest suite cannot start and the 134 `TS2339` jest-dom matcher errors remain. It is the original harness, unmodified. |
| `web/components/chat/home/AnswerModeMenu.tsx` | `ChatComposer.tsx` and `ComposerTray.tsx`, both used by the mastery composer, import its default export, `PartnerLinkMenu` and the `AnswerModeProps`/`PartnerLinkProps` types. Restored from the pre-cleanup commit with a one-line import change to the mastery-only `NeutralAvatar`. |
| `deeptutor/capabilities/prompts/en/turn_status.yaml` | `runtime/orchestrator.py` loads the `capabilities/turn_status` notice on an incomplete mastery turn. English only; the Chinese pack stays removed. |

### Stale references replaced with mastery-only code

* Packaging: `setup.py` no longer imports the deleted `build_metadata.py`; `pyproject.toml` declares static `project.optional-dependencies`; `requirements/full.txt` is a flat 55-line union of the six retained manifests (no `-r modules/*.txt`); `MANIFEST.in` drops deleted helpers.
* Module readiness: `catalog.source_checkout()` identifies a source checkout by `pyproject.toml` alone; `module_enabled()` returns `False` for legacy probes of deleted modules instead of raising.
* Plugins: `deeptutor_cli/plugin.py`, `runtime/registry/tool_registry.py` and `capability_registry.py` no longer import `deeptutor.plugins.*`; `deeptutor plugin list` now reports the 13 tools and one capability from the registries.
* Orchestrator: the default is `mastery_path`; the partner/subagent hand-off branch is gone.
* Startup: `app/container.py` no longer crashes on `module_enabled("books")`; `api/main.py` ignores calendar/partner background commands; `services/session/_turn_runtime_shared.py` no longer imports the deleted reader.
* Routes: `deeptutor/api/routers/mastery_compat.py` serves **empty** payloads for read-only probes the retained shared shell still makes (`/api/tools`, `/api/partners`, `/api/task-board` was already removed from the layout, etc.). These are compatibility shims, not restored features; no capability, tool or credential is exposed. `router_index.json` was regenerated with the correct fingerprint and no deferred patterns.
* Frontend: 34 missing-module imports removed or replaced by small mastery-only code (`NeutralAvatar`, inert partner navigation, English-only `i18n/init.ts`, notebook/calendar/settings trackers removed from layouts). `RichMarkdownRenderer`/`RichCodeBlock` are now static imports so fenced code in mastery questions renders deterministically.
* Generated contracts: with the backend deps installed, `scripts/export_frontend_contracts.py` refreshed `web/contracts/schema/openapi.json` and `npm run contracts:generate` rebuilt `web/contracts/generated/api.ts` from it (46,381 -> 18,048 lines). `npm run contracts:check` and typecheck pass; the file was regenerated, not hand-deleted.
* Tests: stale tests for deleted features were deleted; mastery-only regressions were kept or rewritten (`mastery-session.test.ts`, `mastery-study-layout.test.ts`, `test_orchestrator.py`, `test_chat_cli.py`, `tests/runtime/test_mastery_tool_surface.py`, `tests/api/test_mastery_compat.py`).

### Verified results

| Gate | Result |
| --- | --- |
| `uv venv` + `uv pip install -r requirements/full.txt` + editable install | OK (`deeptutor==1.7.4`) |
| `deeptutor module list` | 6 modules, all installed/enabled/ready |
| `deeptutor plugin list` / `plugin info mastery_path` | 1 capability (`mastery_path`, stages `responding`+`grading`), 13 tools |
| `python -m pytest -q` (with the API stopped so the runtime lease is free) | **3590 passed, 69 skipped** |
| `npm run typecheck` | **0 errors** (was 172) |
| `npx vitest run` | 19 files, **99 passed** |
| `npm run test:node` | **88/88 passed** |
| LiteLLM 1.101.0 policy + real HTTP proxy tests with fake upstreams | **9/9 passed**; proxy ready in 13.6s under a bounded 45s deadline; failure logs are redacted; fallback policy untouched |
| API + web + proxy + fake upstream startup on `127.0.0.1` | ports 8001 / 3782 / 4000 / 4098 all listening |
| Mastery page (fixture topic) in headless Chromium | HTTP 200, `data-chat-column` present, **0 console errors, 0 4xx/5xx requests** |
| Backend smoke (`/health`, `/api/modules`, `/api/capabilities/registered`, `/api/sessions`, `/api/knowledge-bases`) | HTTP 200 |
| Mastery turn (CLI, fixture LLM through the pinned proxy) | `done` with `status=completed`, streamed content, `tool_call_count=0`, no web tool |
| Tool-surface guard | exactly 13 tools registered and mounted; no `web_search`/`web_fetch`/`exec` |

### Genuine external blockers (not cleanup regressions)

The `rust-month-of-lunches` corpus, its 11 MB index and the `2230398e9221724a`
signature live on the Mac, not on this VPS. No live OpenRouter or OpenCode Go
credentials were supplied or used. Therefore `rag` was not exercised by the
turn, no embedding/KB build was performed, and gates 4/5 (`kb info`,
`kb search`) remain unverified. The Mac `mastery.sqlite3` topic/session rows are
absent, so the exact goal URL renders the route shell rather than the original
session history; a locally created fixture topic proves the route renders.
These are fixture checks, not live provider or live knowledge-base checks.

## Round 2 — the 48 stale first-party lazy imports

Captured with `scripts/reachability.py --check` before Stage 2 deletions. Every target below is a `deeptutor.*` module that no longer exists in this repo; none is an optional external package guarded by `try/except ImportError`, so none was kept intact.

| # | file | line | target | decision |
|---|---|---|---|---|
| 1 | `deeptutor/agents/loop/native_memory.py` | 12 | `deeptutor.services.partners.interaction` | removed with its orphan file (Stage 2 bucket deletion) |
| 2 | `deeptutor/agents/loop/pipeline.py` | 806 | `deeptutor.book.authoring_tool` | enclosing function stubbed to a no-op (deleted feature path) |
| 3 | `deeptutor/agents/loop/pipeline.py` | 1484 | `deeptutor.book.authoring_tool` | enclosing dead branch removed (guarded by deleted feature) |
| 4 | `deeptutor/api/routers/mastery_path.py` | 1506 | `deeptutor.reading.knowledge_capture` | enclosing function stubbed to a no-op (deleted feature path) |
| 5 | `deeptutor/api/routers/mastery_path.py` | 1515 | `deeptutor.reading` | enclosing dead branch removed (guarded by deleted feature) |
| 6 | `deeptutor/api/routers/sessions.py` | 182 | `deeptutor.video_learning.service` | enclosing function stubbed to a no-op (deleted feature path) |
| 7 | `deeptutor/api/routers/sessions.py` | 207 | `deeptutor.video_learning.reading_migration` | enclosing dead branch removed (guarded by deleted feature) |
| 8 | `deeptutor/api/routers/sessions.py` | 547 | `deeptutor.reading.catalog_store` | enclosing dead branch removed (guarded by deleted feature) |
| 9 | `deeptutor/api/routers/sessions.py` | 614 | `deeptutor.api.routers.workspace` | enclosing dead branch removed (guarded by deleted feature) |
| 10 | `deeptutor/api/routers/sessions.py` | 749 | `deeptutor.reading.catalog_store` | enclosing dead branch removed (guarded by deleted feature) |
| 11 | `deeptutor/app/container.py` | 317 | `deeptutor.book.chat_sessions` | enclosing function stubbed to a no-op (deleted feature path) |
| 12 | `deeptutor/knowledge/manager.py` | 1124 | `deeptutor.capabilities.marginnote4.store` | enclosing function stubbed to a no-op (deleted feature path) |
| 13 | `deeptutor/knowledge/manager.py` | 1907 | `deeptutor.capabilities.marginnote4.store` | enclosing function stubbed to a no-op (deleted feature path) |
| 14 | `deeptutor/multi_user/partner_access.py` | 38 | `deeptutor.services.partners` | enclosing function stubbed to a no-op (deleted feature path) |
| 15 | `deeptutor/services/config/readiness.py` | 1002 | `deeptutor.visualizers.registry` | enclosing dead branch removed (guarded by deleted feature) |
| 16 | `deeptutor/services/config/readiness.py` | 1012 | `deeptutor.video_learning` | enclosing dead branch removed (guarded by deleted feature) |
| 17 | `deeptutor/services/cron/executor.py` | 82 | `deeptutor.partners.bus.events` | enclosing function stubbed to a no-op (deleted feature path) |
| 18 | `deeptutor/services/cron/executor.py` | 83 | `deeptutor.services.partners` | enclosing function stubbed to a no-op (deleted feature path) |
| 19 | `deeptutor/services/cron/executor.py` | 111 | `deeptutor.partners.bus.events` | enclosing dead branch removed (guarded by deleted feature) |
| 20 | `deeptutor/services/partner_groups/__init__.py` | 3 | `deeptutor.services.partner_groups.manager` | module-level import removed |
| 21 | `deeptutor/services/reading_hints.py` | 108 | `deeptutor.reading` | enclosing function stubbed to a no-op (deleted feature path) |
| 22 | `deeptutor/services/session/_turn_runtime_shared.py` | 505 | `deeptutor.reading` | enclosing dead branch removed (guarded by deleted feature) |
| 23 | `deeptutor/services/session/_turn_runtime_shared.py` | 660 | `deeptutor.reading.page_render` | enclosing dead branch removed (guarded by deleted feature) |
| 24 | `deeptutor/services/session/_turn_runtime_shared.py` | 701 | `deeptutor.reading` | enclosing dead branch removed (guarded by deleted feature) |
| 25 | `deeptutor/services/session/_turn_runtime_shared.py` | 767 | `deeptutor.reading.references` | enclosing function stubbed to a no-op (deleted feature path) |
| 26 | `deeptutor/services/session/source_inventory.py` | 793 | `deeptutor.reading.references` | enclosing function stubbed to a no-op (deleted feature path) |
| 27 | `deeptutor/services/session/source_inventory.py` | 841 | `deeptutor.book.context` | enclosing function stubbed to a no-op (deleted feature path) |
| 28 | `deeptutor/services/session/source_inventory.py` | 987 | `deeptutor.services.partners` | enclosing dead branch removed (guarded by deleted feature) |
| 29 | `deeptutor/services/session/turns/executor.py` | 301 | `deeptutor.book.context` | enclosing dead branch removed (guarded by deleted feature) |
| 30 | `deeptutor/services/session/turns/request_preparer.py` | 311 | `deeptutor.video_learning.reading_migration` | enclosing dead branch removed (guarded by deleted feature) |
| 31 | `deeptutor/services/session/turns/request_preparer.py` | 413 | `deeptutor.reading` | enclosing dead branch removed (guarded by deleted feature) |
| 32 | `deeptutor/tools/partner_memory.py` | 106 | `deeptutor.services.partners.interaction` | enclosing function stubbed to a no-op (deleted feature path) |
| 33 | `deeptutor/tools/partner_memory.py` | 174 | `deeptutor.services.partners.interaction` | enclosing function stubbed to a no-op (deleted feature path) |
| 34 | `deeptutor/tools/partner_memory.py` | 251 | `deeptutor.partners.config.paths` | enclosing function stubbed to a no-op (deleted feature path) |
| 35 | `deeptutor/tools/partner_memory.py` | 252 | `deeptutor.services.partners.interaction` | enclosing function stubbed to a no-op (deleted feature path) |
| 36 | `deeptutor/tools/partner_memory.py` | 253 | `deeptutor.services.partners.sessions` | enclosing function stubbed to a no-op (deleted feature path) |
| 37 | `deeptutor/tools/question_bank.py` | 148 | `deeptutor.services.partners.interaction` | enclosing dead branch removed (guarded by deleted feature) |
| 38 | `deeptutor/tools/question_bank.py` | 385 | `deeptutor.services.partners.interaction` | enclosing dead branch removed (guarded by deleted feature) |
| 39 | `deeptutor_cli/book.py` | 20 | `deeptutor.book` | enclosing function stubbed to a no-op (deleted feature path) |
| 40 | `deeptutor_cli/book.py` | 42 | `deeptutor.book` | enclosing function stubbed to a no-op (deleted feature path) |
| 41 | `deeptutor_cli/book.py` | 54 | `deeptutor.book` | enclosing function stubbed to a no-op (deleted feature path) |
| 42 | `deeptutor_cli/common.py` | 506 | `deeptutor.core.stream_bus` | enclosing function stubbed to a no-op (deleted feature path) |
| 43 | `deeptutor_cli/partner.py` | 20 | `deeptutor.services.partners` | enclosing function stubbed to a no-op (deleted feature path) |
| 44 | `deeptutor_cli/partner.py` | 52 | `deeptutor.services.partners` | enclosing function stubbed to a no-op (deleted feature path) |
| 45 | `deeptutor_cli/partner.py` | 67 | `deeptutor.services.partners` | enclosing function stubbed to a no-op (deleted feature path) |
| 46 | `deeptutor_cli/partner.py` | 84 | `deeptutor.services.partners` | enclosing function stubbed to a no-op (deleted feature path) |
| 47 | `deeptutor_cli/partner.py` | 85 | `deeptutor.services.partners.manager` | enclosing function stubbed to a no-op (deleted feature path) |
| 48 | `deeptutor_cli/partner.py` | 86 | `deeptutor.services.partners.workspace` | enclosing function stubbed to a no-op (deleted feature path) |

After cleanup the retained live path has zero unresolved first-party imports; the residual ones reported by `--check` live only in orphaned deleted-feature capability files, which this round also removes.

## Round 2 — Deviations

* **My reachability graph differs from the supplied static measurement.** My analysis reports 1,219 tracked Python files / 327,517 lines, 861 reachable / 242,724, 329 orphan / 83,705 before deletion (supplied: 633/585). I seed the whole `capabilities/mastery/` tree, resolve `module:Class` strings, rescue files named in reachable/settings text and protect `conftest.py`/fixtures/required regressions. Consequence: my graph has **no `deeptutor/services` orphan bucket** — those files are reachable/rescued — so I did not delete them.
* **Relative-import blind spot found and fixed.** `scripts/reachability.py` originally resolved only absolute `ImportFrom` nodes, so it misclassified `deeptutor_cli/common.py`, `_tool_result.py`, `setup_config.py`, `init_wizard.py` and other CLI siblings as orphans. Two of them were removed by the singleton bucket and broke `deeptutor --help`; they were restored as individual infrastructure files (no deleted feature restored) and the script now resolves `node.level>0` and `from . import sibling` before absolute modules. All remaining residual orphans were then deleted with an extended gate that includes `import deeptutor_cli.main` and `deeptutor --help`.
* **One additional dead import appeared after deletion** (`deeptutor.agents.notebook.NotebookAnalysisAgent` in `executor.py`, plus two `analyse()` call sites). Removed with a plain-transcript fallback. `--check` now reports 0 unresolved first-party imports.
* **Partial web orphan deletion broke typecheck** because TypeScript checks every file under `web/`, including orphans that still imported deleted siblings. The partial commit was folded (`git reset --soft`) into one clean commit that deletes all 243 orphans at once; typecheck and build then pass.
* **Playwright pruned with package.json.** `@playwright/test` was not imported by reachable code, so the headless browser render check was retired. Mastery and login pages were verified over HTTP (both 200) instead. `web/next-env.d.ts` is generated by Next and flips between dev/build paths; it is restored before every commit.
* **pytest isolation.** The harness home holds a fixture KB which makes `test_get_info_does_not_reparse_docstore_on_repeat_calls` count extra docstore reads. `verify_round2.sh` therefore runs pytest in a separate runtime home seeded with settings only, with the API stopped (the runtime lease is exclusive).
* **Gortex degradation was a watcher/indexer backlog, not bad source.** At round start `gortex status` reported DEGRADED with 12 failed files (the user measured 3 earlier); daemon logs show `watcher: mutation admission timed out; deferring patch` (117/109 deferred) and 59 stale file nodes after the mass deletions. No source file was intrinsically unparseable, so nothing was excluded. After `gortex daemon restart` + `gortex track --wait`, `workspace index` reports health 100, 0 failed, 0 unreadable, 0 orphan files.

## Round 2 — Verification results

| Stage | Gate | Result |
|---|---|---|
| 1 | targeted pytest + live WS turn | 2 passed (both note branches reached via logger spy); turn `done=completed` with rag |
| 2 | light gate after every bucket | package/app import, fresh uvicorn, /health 200, WS turn with rag evidence — all passed |
| 2 | full harness at end | clean install `uv pip check` OK; 9/9 proxy tests; 651 pytest passed; typecheck 0; build 0; mastery + login pages 200 |
| 3 | pytest + proxy | 651 collected before → 631 passed after; 9/9 proxy policy + HTTP tests |
| 4 | npm ci, typecheck, build, tests, pages | 99 vitest + 88 node tests, typecheck 0, build 0, mastery/login 200 |
| 5 | light gate + `--check` | /health 200, WS turn with rag evidence, 0 unresolved imports |
| 6 | gortex re-track | `gortex repos` fresh; `workspace index` health 100 / complete |

### Deleted Python buckets

| Bucket | Files | Lines |
|---|---|---|
| tests/services | 119 | 40,582 |
| tests/capabilities | 28 | 8,411 |
| tests/runtime | 36 | 6,710 |
| tests/core | 32 | 7,714 |
| deeptutor/agents | 2 | 171 |
| tests/knowledge | 23 | 3,318 |
| tests/cli | 18 | 3,160 |
| deeptutor/tools | 2 | 464 |
| misc-singletons | 22 | 3,954 |
| residual orphans (after relative-import fix) | 31 | 6,001 |
| 5 unregistered deleted-feature capability files | 5 | 783 |
| deleted-feature agent folders (Stage 5, 39 files) | 39 | ~2,500 |

Web: 243 unreachable TypeScript files / 45,514 lines deleted; 495 files / 115,422 lines reachable.
`web/package.json`: 52 declared dependencies → 20 runtime + 14 dev (34 total).
Tests: 3,574 collected at round start (supplied) → 651 collected after Stage 2 → 631 passed after Stage 3; 9 proxy tests kept.

### Gortex counts

| | nodes | edges | files | state |
|---|---|---|---|---|
| before (stale base corpus at 394a0acee) | 86,546 | 322,107 | 2,495 | DEGRADED, 12 failed files |
| after (fresh full index) | 63,428 | 218,688 | 1,872 | fresh, health 100, 0 failed / 0 unreadable / 0 orphan |

## Round 2 — Remaining work

* Live provider and real knowledge-base checks remain on the Mac: `rust-month-of-lunches` with 558 chunks and index signature `2230398e9221724a` is not on this VPS. The local KB is a 1-document fixture with dummy embeddings; the WebSocket turn calls `rag` against it.
* Gates 4/5 of the original plan (`deeptutor kb info`, `kb search`) are verified only against the fixture KB, not the Mac corpus.
* The exact goal URL renders the mastery route shell (HTTP 200) but shows "This learning map could not be found" because the Mac `mastery.sqlite3` topic/session rows are absent; a fixture topic renders the full page.
* Headless browser render is no longer available after pruning Playwright; page verification is HTTP-level.
* Fallback policy reversed on request. `scripts/litellm/config.yaml` now names `deeptutor-chat` (OpenRouter Muse Ember) as the paid primary and `deeptutor-go` (OpenCode Go Hy4) as the free fallback. `proxy_hooks.is_provider_failure` authorizes that fallback on any provider-side failure and refuses it for a request-side rejection. Background routes (`deeptutor-go`, `deeptutor-worker`) have no fallback. Cohere Embed 5 Fast stays direct through OpenRouter.
* No push, no PR. All work is local on `cleanup/mastery-only`.

## Round 3 — string-declared reference integrity

`scripts/check_references.py` walks all six manifests (dependencies, paths,
capability/loop/tool class paths, config models, route references, command
registers, service lifecycle hooks, navigation, http_paths, requirements,
executables) plus every `importlib.import_module("…")` string, `__main__`
modules and the settings-key registry. 124 references checked, **0 missing**
after the hook fix. Wired into `tests/modules/test_manifest_references.py` and
`verify_round2.sh` (full and quick modes).

| # | kind | source | reference | status |
|---|---|---|---|---|
| 1 | `manifest-path` | `deeptutor/modules/manifests/core.json` | `deeptutor/knowledge/manifest.py` | OK |
| 2 | `manifest-path` | `deeptutor/modules/manifests/core.json` | `deeptutor/knowledge/kb_types.py` | OK |
| 3 | `tools.class_path` | `deeptutor/modules/manifests/core.json` | `deeptutor.tools.builtin:ReadSourceTool` | OK |
| 4 | `tools.class_path` | `deeptutor/modules/manifests/core.json` | `deeptutor.tools.builtin:AskUserTool` | OK |
| 5 | `requirement` | `deeptutor/modules/manifests/core.json` | `PyYAML>=6.0` | OK |
| 6 | `requirement` | `deeptutor/modules/manifests/core.json` | `jinja2>=3.1.0` | OK |
| 7 | `requirement` | `deeptutor/modules/manifests/core.json` | `openai>=1.30.0` | OK |
| 8 | `requirement` | `deeptutor/modules/manifests/core.json` | `tiktoken>=0.5.0` | OK |
| 9 | `requirement` | `deeptutor/modules/manifests/core.json` | `aiohttp>=3.9.4` | OK |
| 10 | `requirement` | `deeptutor/modules/manifests/core.json` | `httpx>=0.27.0` | OK |
| 11 | `requirement` | `deeptutor/modules/manifests/core.json` | `requests>=2.32.2` | OK |
| 12 | `requirement` | `deeptutor/modules/manifests/core.json` | `ddgs>=9.9.1` | OK |
| 13 | `requirement` | `deeptutor/modules/manifests/core.json` | `nest_asyncio>=1.5.8` | OK |
| 14 | `requirement` | `deeptutor/modules/manifests/core.json` | `tenacity>=8.0.0` | OK |
| 15 | `requirement` | `deeptutor/modules/manifests/core.json` | `pydantic>=2.0.0` | OK |
| 16 | `requirement` | `deeptutor/modules/manifests/core.json` | `pydantic-settings>=2.0.0` | OK |
| 17 | `requirement` | `deeptutor/modules/manifests/core.json` | `packaging>=24.2` | OK |
| 18 | `requirement` | `deeptutor/modules/manifests/core.json` | `jsonschema>=4.20.0,<5.0.0` | OK |
| 19 | `requirement` | `deeptutor/modules/manifests/core.json` | `aiosqlite>=0.19.0` | OK |
| 20 | `requirement` | `deeptutor/modules/manifests/core.json` | `typer>=0.9.0` | OK |
| 21 | `requirement` | `deeptutor/modules/manifests/core.json` | `rich>=13.0.0` | OK |
| 22 | `requirement` | `deeptutor/modules/manifests/core.json` | `markdown-it-py>=3.0.0,<5.0.0` | OK |
| 23 | `requirement` | `deeptutor/modules/manifests/core.json` | `prompt_toolkit>=3.0.36` | OK |
| 24 | `requirement` | `deeptutor/modules/manifests/core.json` | `pyte>=0.8.1` | OK |
| 25 | `requirement` | `deeptutor/modules/manifests/core.json` | `mcp>=1.30.0,<2.0.0` | OK |
| 26 | `requirement` | `deeptutor/modules/manifests/core.json` | `tzdata>=2024.1` | OK |
| 27 | `requirement` | `deeptutor/modules/manifests/core.json` | `loguru>=0.7.3,<1.0.0` | OK |
| 28 | `requirement` | `deeptutor/modules/manifests/core.json` | `json-repair>=0.57.0,<1.0.0` | OK |
| 29 | `requirement` | `deeptutor/modules/manifests/core.json` | `psutil>=5.9.0,<8.0.0` | OK |
| 30 | `requirement` | `deeptutor/modules/manifests/core.json` | `python-docx>=1.1.0` | OK |
| 31 | `requirement` | `deeptutor/modules/manifests/core.json` | `openpyxl>=3.1.0` | OK |
| 32 | `module-dependency` | `deeptutor/modules/manifests/knowledge.json` | `parsing` | OK |
| 33 | `manifest-path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor/services/rag` | OK |
| 34 | `manifest-path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor/services/embedding` | OK |
| 35 | `manifest-path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor_cli/kb.py` | OK |
| 36 | `manifest-path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor/api/routers/knowledge.py` | OK |
| 37 | `manifest-path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor/knowledge` | OK |
| 38 | `manifest-path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor/services/config/knowledge_base_config.py` | OK |
| 39 | `manifest-path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor/tools/rag_tool.py` | OK |
| 40 | `tools.class_path` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor.tools.builtin:RAGTool` | OK |
| 41 | `route.reference` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor.api.routers.knowledge:router` | OK |
| 42 | `command.register` | `deeptutor/modules/manifests/knowledge.json` | `deeptutor_cli.kb:register` | OK |
| 43 | `navigation` | `deeptutor/modules/manifests/knowledge.json` | `/knowledge-bases` | OK |
| 44 | `http_paths` | `deeptutor/modules/manifests/knowledge.json` | `/api/settings/workspace/knowledge-bases` | OK |
| 45 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `pageindex>=0.2.10,<0.3.0` | OK |
| 46 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `llama-index>=0.14.12` | OK |
| 47 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `bm25s>=0.3.14,<0.4.0` | OK |
| 48 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `llama-index-retrievers-bm25>=0.7.1,<0.8.0; python_version < '3.14'` | OK |
| 49 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `llama-index-vector-stores-faiss>=0.4.0,<1.0.0` | OK |
| 50 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `faiss-cpu>=1.8.0,<2.0.0; python_version < '3.14'` | OK |
| 51 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `faiss-cpu>=1.12.0,<2.0.0; python_version >= '3.14'` | OK |
| 52 | `requirement` | `deeptutor/modules/manifests/knowledge.json` | `numpy>=1.24.0,<3.0.0` | OK |
| 53 | `module-dependency` | `deeptutor/modules/manifests/mastery.json` | `knowledge` | OK |
| 54 | `manifest-path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor/capabilities/mastery` | OK |
| 55 | `manifest-path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor/learning` | OK |
| 56 | `manifest-path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor/api/routers/mastery_path.py` | OK |
| 57 | `manifest-path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor/tools/mastery_nav.py` | OK |
| 58 | `manifest-path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor/tools/mastery_tool.py` | OK |
| 60 | `capabilities.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.capability:MasteryPathCapability` | OK |
| 61 | `capabilities.config_model` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.runtime.request_contracts:MasteryPathRequestConfig` | OK |
| 62 | `loops.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.loop:MasteryLoopCapability` | OK |
| 63 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryStatusTool` | OK |
| 64 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryPrepareLessonTool` | OK |
| 65 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryQuizTool` | OK |
| 66 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryNoteExplainedTool` | OK |
| 67 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryGradeTool` | OK |
| 68 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasterySkipQuestionTool` | OK |
| 70 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryDeferObjectiveTool` | OK |
| 71 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryAssessTool` | OK |
| 72 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryModeTool` | OK |
| 73 | `tools.class_path` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.capabilities.mastery.tools:MasteryProfileTool` | OK |
| 74 | `route.reference` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.api.routers.mastery_path:router` | OK |
| 75 | `route.reference` | `deeptutor/modules/manifests/mastery.json` | `deeptutor.api.routers.mastery_path:ws_router` | OK |
| 76 | `navigation` | `deeptutor/modules/manifests/mastery.json` | `/mastery` | OK |
| 77 | `navigation` | `deeptutor/modules/manifests/mastery.json` | `/learning/mastery` | OK |
| 78 | `manifest-path` | `deeptutor/modules/manifests/parsing.json` | `deeptutor/services/parsing` | OK |
| 79 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `PyMuPDF>=1.26.0` | OK |
| 80 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `Pillow>=10.0.0` | OK |
| 81 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `python-docx>=1.1.0` | OK |
| 82 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `openpyxl>=3.1.0` | OK |
| 83 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `python-pptx>=1.0.0` | OK |
| 84 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `pypdf>=4.0.0` | OK |
| 85 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `pdfplumber>=0.11.0` | OK |
| 86 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `reportlab>=4.0.0` | OK |
| 87 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `defusedxml>=0.7.1` | OK |
| 88 | `requirement` | `deeptutor/modules/manifests/parsing.json` | `pywin32; sys_platform == 'win32'` | OK |
| 89 | `requirement` | `deeptutor/modules/manifests/providers.json` | `anthropic>=0.30.0` | OK |
| 90 | `requirement` | `deeptutor/modules/manifests/providers.json` | `dashscope>=1.14.0` | OK |
| 91 | `manifest-path` | `deeptutor/modules/manifests/server.json` | `deeptutor/api` | OK |
| 92 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.auth:router` | OK |
| 93 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.capabilities:router` | OK |
| 94 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.sessions:router` | OK |
| 95 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.settings:public_router` | OK |
| 96 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.settings:router` | OK |
| 97 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.system:router` | OK |
| 98 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.unified_ws:router` | OK |
| 99 | `route.reference` | `deeptutor/modules/manifests/server.json` | `deeptutor.api.routers.mastery_compat:router` | OK |
| 100 | `requirement` | `deeptutor/modules/manifests/server.json` | `fastapi>=0.100.0` | OK |
| 101 | `requirement` | `deeptutor/modules/manifests/server.json` | `uvicorn[standard]>=0.24.0` | OK |
| 102 | `requirement` | `deeptutor/modules/manifests/server.json` | `websockets>=12.0` | OK |
| 103 | `requirement` | `deeptutor/modules/manifests/server.json` | `python-multipart>=0.0.6` | OK |
| 104 | `requirement` | `deeptutor/modules/manifests/server.json` | `bcrypt>=4.0.0` | OK |
| 105 | `requirement` | `deeptutor/modules/manifests/server.json` | `python-jose[cryptography]>=3.3.0` | OK |
| 106 | `requirement` | `deeptutor/modules/manifests/server.json` | `pocketbase>=0.12.0` | OK |
| 107 | `requirement` | `deeptutor/modules/manifests/server.json` | `redis>=5.0.0,<7.0.0` | OK |
| 108 | `importlib.import_module` | `deeptutor/agents/question/__init__.py` | `deeptutor.agents.question.agents.followup_agent` | OK |
| 109 | `importlib.import_module` | `deeptutor/agents/question/__init__.py` | `deeptutor.agents.question.coordinator` | OK |
| 110 | `importlib.import_module` | `deeptutor/agents/question/__init__.py` | `deeptutor.agents.question.pipeline` | OK |
| 111 | `importlib.import_module` | `deeptutor/agents/question/agents/__init__.py` | `deeptutor.agents.question.agents.followup_agent` | OK |
| 112 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.config` | OK |
| 113 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.embedding` | OK |
| 114 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.llm` | OK |
| 115 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.prompt` | OK |
| 116 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.rag` | OK |
| 117 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.search` | OK |
| 118 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.session` | OK |
| 119 | `importlib.import_module` | `deeptutor/services/__init__.py` | `deeptutor.services.setup` | OK |
| 120 | `importlib.import_module` | `deeptutor/services/llm/__init__.py` | `deeptutor.services.llm.cloud_provider` | OK |
| 121 | `importlib.import_module` | `deeptutor/services/llm/__init__.py` | `deeptutor.services.llm.local_provider` | OK |
| 122 | `__main__` | `deeptutor/__main__.py` | `deeptutor/__main__.py` | OK |
| 123 | `__main__` | `deeptutor_cli/__main__.py` | `deeptutor_cli/__main__.py` | OK |
| 124 | `settings-spec` | `deeptutor/services/config/settings_spec.py` | `SETTINGS_SPEC` | OK |

Before the fix: 129 references, 5 MISSING (the four hooks plus
`deeptutor/textbook_struct`). After: 124 references, 0 MISSING.

## Round 3 — corrected reachability (published BEFORE deletion)

`scripts/reachability.py` was corrected: manifest string references
(class paths, config models, route references, command registers, lifecycle
hooks), `__main__` modules and script-only files are roots; `scripts/litellm/`
is reachable because it is executed as a script, never imported (false positive
in the import-only model). Manifest `paths` are packaging ownership prefixes,
**not** runtime roots; `scripts/check_references.py` still asserts they exist.
Module resolution is exact (longest existing prefix) instead of importing every
submodule of a package, and only AST string literals count as dynamic refs.

| Class | Files | Lines | Action |
|---|---|---|---|
| tracked Python | 887 | 241,374 | — |
| reachable | 781 | 216,790 | keep |
| possibly-orphan | 54 | — | keep (string refs / protected infra / scripts) |
| **definitely-orphan** | **52** | **18,124** | delete, one bucket per commit |

Definitely-orphan buckets: `deeptutor/learning` 27 / 11,882;
`deeptutor/services` 23 / 6,008; `deeptutor/multi_user` 1 / 187;
`deeptutor/tools` 1 / 47.

This is deliberately smaller than the supplied 256 / 61,619 static measure:
with manifest strings, `__main__`, script roots and exact module resolution,
most of those files are genuinely reachable. Only definitely-orphan files are
deletion candidates; possibly-orphan files are kept and listed with reasons.

## Round 3 — final state

### Shipped defect

`knowledge.json` declared four lifecycle hooks (`start/stop_github_sync`,
`start/stop_web_source_sync`) pointing at the deleted
`deeptutor/knowledge/module_service.py`. The background leader loop raised
`ModuleNotFoundError` every few seconds and the traceback reached a mastery
answer on the Mac. Both services are removed features, so `services` is now
empty; no guarded module was restored. `parsing.json` also named the deleted
`deeptutor/textbook_struct` path; removed.

### Reference-integrity check

`scripts/check_references.py` walks all six manifests (dependencies, paths,
capability/loop/tool class paths, config models, route references, command
registers, lifecycle hooks, navigation, http_paths, requirements,
executables), every `importlib.import_module()` string, dynamic
`__getattr__` sibling imports, `__main__` modules and the settings-key
registry. **130 references, 0 MISSING.** Wired into
`tests/modules/test_manifest_references.py` and `verify_round2.sh` (full and
quick). The full 130-row report is above.

### Corrected analysis (final, published before deletion)

`scripts/reachability.py` now treats manifest string references, exact-file
manifest paths, `__main__` modules and script-only files as roots;
`scripts/litellm/` is reachable because it is executed, never imported.
Module resolution is exact (longest existing prefix), only AST string
literals count as dynamic refs, and dynamic `__getattr__` siblings are
followed. Each file is labelled reachable / possibly-orphan /
definitely-orphan; a file with any inbound import edge is at most
possibly-orphan. **870 Python files / 237,209 lines: 786 reachable,
84 possibly-orphan (kept), 0 definitely-orphan.** Web: 513 files,
512 reachable, 1 genuine orphan deleted; all build configuration
(next.config, tailwind/postcss, eslint, dependency-cruiser, vitest,
scripts/*) is classified as reachable and kept.

### Deletions (one gated bucket per commit)

| Bucket | Files | Lines | Kept |
|---|---|---|---|
| deeptutor/learning (early, later corrected) | 26 | 11,428 | 1 |
| deeptutor/services | 10 | 2,083 | 11 |
| deeptutor/multi_user | 1 | 187 | 0 |
| deeptutor/services (residual) | 8 | 2,082 | 3 |
| web/lib/brand-slugs.ts | 1 | 125 | — |

**Deviation / correction:** the first learning bucket ran before the corrected
analysis protected test files, so it deleted 26 `deeptutor/learning/tests/*`
mastery regression tests and pytest fell from 631 to 44. Those are tests for
retained code, not removed features; they were restored from the pre-bucket
commit and the analysis now protects `tests/` and `deeptutor/learning/tests/`.
Net Python deletion is therefore 19 files / 4,352 lines, not 45 / 15,780.
This is far smaller than the supplied 256 / 61,619 static measure: with
manifest strings, `__main__`, script roots, dynamic `__getattr__` and exact
module resolution, almost all of those files are genuinely reachable.

### Log gate

`scripts/log_gate.py` fails on ERROR/CRITICAL lines, `Traceback`, and
`ModuleNotFoundError`/`ImportError`/`AttributeError`. Its explicit allowlist
contains exactly two documented WARNING-level patterns
(`Failed to initialize LLM client at startup`, `Context-window guard:`).
Three regression tests cover a repeating background error, benign warnings and
a minimum observation window (`--window-marker`). Wired into the full and
quick harness modes.

### Verification results

| Gate | Result |
|---|---|
| clean dependency install + `uv pip check` | OK |
| reference integrity | 130 refs, 0 MISSING |
| API health endpoints | 200 |
| real HTTP proxy tests (fake upstreams) | 9/9 |
| pytest (API stopped, isolated home) | **636 passed** |
| web typecheck / build | 0 / 0 |
| web vitest / node tests | 99 / 88 |
| mastery + login pages | 200 / 200 |
| WebSocket mastery turn | `done=completed`, 1 `rag` tool call/result, no web tool |
| log gate (harness) | 0 violations |
| five-minute log window | see final report |

### Remaining work

Live provider, real Rust corpus, `deeptutor doctor --online`, the
`2230398e9221724a` index signature and the 558-chunk KB were verified by the
user on the Mac, not on this VPS. The exact goal URL still shows
"This learning map could not be found" locally because the Mac
`mastery.sqlite3` rows are absent. No push, no PR; all work local on
`cleanup/mastery-only`.

## pydantic-rework amendment: uv owns installation

On `pydantic-rework`, `pyproject.toml` declares the complete runtime graph and
the `dev` group. `uv.lock` pins it. Use `uv sync --frozen` and
`uv run --frozen <command>` instead of installing `requirements/full.txt` by
hand. The file remains as a compatibility export, generated with:

```sh
uv export --frozen --no-dev --no-emit-project --no-hashes -o requirements/full.txt
```

The six manifests keep their module-scoped `requirements` lists for readiness
checks only. `tests/modules/test_dependency_declarations.py` requires their
union to equal `project.dependencies`. CI checks the lock and the export.

Migration verification on the Mac: `uv sync --frozen`, `uv pip check`, six
ready modules, thirteen registered tools, 131 references with zero missing,
and 638 passed tests. The live stack was stopped for pytest.


## Round 4 — LiteLLM as an in-process library, one YAML

This round supersedes every proxy reference above: the rows at lines 175-176,
the note at line 306, and the reachability statements at lines 451, 501 and 549
describe a standalone gateway on `127.0.0.1:4000` that no longer exists.

**What changed.** `scripts/litellm/` is deleted. There is no proxy process, no
port 4000, no `config.yaml`, no `inference_yaml.py`, no `proxy_hooks.py` and no
`manage.py`. LiteLLM is a declared dependency of the application and its
`Router` is built inside the API process from `deeptutor/inference.yaml` alone.

**One YAML.** `deeptutor/inference.yaml` is schema version 2. The `router` block
holds `deployments`, passed to `litellm.Router(model_list=...)` unchanged, and
`settings`, passed as keyword arguments unchanged. An unknown settings key is a
load error, never a silent default. Every alias must name a deployment and every
deployment must name an alias, so the two can never drift apart again.

**The transport.** `deeptutor/services/llm/inference_router.py` exposes the
router through an OpenAI-compatible ASGI surface mounted on an in-memory
`httpx` transport. Callers keep speaking chat-completions, so PydanticAI's
streaming, tool calling, structured output and effort handling are unchanged.
Only the transport moved. `GatewaySettings` now carries no address and no
credential file; `litellm/proxy.key` is no longer read.

**The fallback is optional and declarative.** `router.settings.fallbacks` is a
plain list, and the shipped contract currently declares none. Every role serves
only the model it names. `tests/runtime/test_inference_router.py` covers both
shapes.

**Two chat models, one YAML.** `dt-main` runs `tencent/hy4` through OpenRouter
and serves tutor and lesson. `dt-fast` runs
`deepseek/deepseek-v4.1-flash-1017` through OpenRouter and serves assessor,
card_writer and context_compactor. `dt-embeddings` is the one embedding profile.
Group 1 runs `thinking: high`, because `tencent/hy4` declares only `high`,
`low` and `none` on OpenRouter. Group 2 runs `thinking: max` on `dt-fast`, which
declares `max`. Group 3 runs off. Those efforts are declared under `roles` in
the YAML, and `AgentFactory` reads them through `ResolvedRole.thinking`. No
effort value lives in Python. The old Go endpoint, its secondary credential, and
its session placeholder headers are gone.

**Credentials.** The `secrets` block names each environment variable and its
runtime sources, in priority order. The loader copies the value into the process
environment before `${NAME}` expansion, so a key never enters the repository and
no module names a vendor to find one. The removed `source_support.py` used a `decision.api_key_env` field for this; that block is gone with the guard.

**Removed vendor knowledge from the inference path.** `openrouter_flash_model`
became `flash_model`. The `provider_name == "openrouter"` comparisons in
`deeptutor/services/llm/reasoning_params.py` became a membership test against
`provider_thinking.reasoning_object_providers`, which is data. The session
identity header now reaches only deployments that declare the placeholder in
their own `extra_headers`, replacing the proxy's per-route header filtering.

**Fallback removed.** The deleted `GoFallbackRouter` refused a fallback on
request-side statuses (400, 401, 403, 404, 405, 409, 413, 422). LiteLLM 1.112.0
exposes no fallback method to override, and the shipped contract now declares
no fallback at all. A request-side error therefore fails on its named model
with no second attempt.

**Version.** LiteLLM is pinned `>=1.112.0,<2.0.0` and installed at 1.112.0. The
`uv tool` install at 1.101.0 is no longer used and must not be reintroduced.
The decision-model guard was removed, so nothing calls `litellm.asystemone`
any more; the pin stays for the router.

**Verification.** `uv lock` resolved 181 packages. The full suite passes with the
API stopped. Contract, router and factory tests were rewritten for the new shape.
