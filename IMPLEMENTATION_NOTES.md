# Rework plan review and my own implementation plan

This is my review of `REWORK_PLAN.md` against the working copy.
It holds no code changes. It records what the plan gets right, what it missed,
and the order I want to build it.

Evidence: file reads, Gortex symbol and text search, current PydanticAI docs,
and the three provenance conversations in section 16 of the plan.

## Execution status on `pydantic-rework`

The uv migration is complete. `pyproject.toml` now declares the full graph,
`uv.lock` is tracked, CI uses `uv sync --frozen`, and `requirements/full.txt`
is a locked export. Module manifests remain readiness checks, with a drift
test keeping them equal to the project dependencies.

The first rework foundation is also present. `pydantic_runtime/factory.py`
builds the three agents with pinned PydanticAI 2.77.0 and Harness 0.77.0.
`streaming.py` maps events without duplicating the orchestrator's `done`.
`delegation.py` has an offline-tested independent assessor delegate.
`MasteryPathCapability` now routes chat turns through `pydantic_runtime/tutor.py`
on this branch. The new tutor uses the existing path lease and tool dispatcher.
The dispatcher still keeps private source text and answer keys out of public
turn events. Posting a quiz still ends the turn without another model request.

Due reviews no longer preempt `next_objective` or enter `mastery_status`.
Dashboard counts and the scheduler remain unchanged. Assessment errors no longer
include raw provider details or encourage a repeat. Study grading passes the
engine's saved answers to the independent assessor when semantic judgment is
needed. Exact answers skip the model. The engine still commits the verdict.

Passing grades enqueue card-writing jobs in the mastery database. The job
uses `deeptutor-worker`, which has no paid fallback. The date scheduler only
moves due cards into the available pile. The mastery API lists that pile.

Review is now a learner choice. Pop refuses a busy lesson, an open study
question, a card being prepared, or an already pinned card. Put back changes no
learning state. Reload and session exit restore a pinned card automatically.
The composer sends a pinned answer to the independent assessor through a
separate card endpoint, so no review question or grade enters `messages`.
Exact cards skip the model. An ungraded result says "Not graded" and keeps
the card open. The engine commits the saved grade and the next due date.

The side drawer shows the count, oldest due date, worker health, a one-hour
notice, check-now, clear, and preparation cancellation. The three chat mode
buttons are now two. Review mode is no longer an endpoint choice. Generated
frontend contracts were refreshed with the new routes. Deletion of old loop
files remains separate deferred cleanup. Verification used offline fixtures
and one exact-answer smoke test, not a live paid model call.

---

## 1. What the plan gets right

The diagnosis is accurate. I verified every load-bearing claim.

- `deeptutor/agents/loop/pipeline.py:107` has `DEFAULT_MAX_ROUNDS = 8`.
  `pipeline.py:410` returns `respond_max_tokens` as `loop_max_tokens`.
- `~/deeptutor/data/user/settings/agents.yaml` sets `chat.responding.max_tokens`
  to 131072. Both settings files are byte-identical to their backups.
- `loop_state.py:15` is `_reasoning_budget_exhausted`. It fires only on
  truncation or a full completion counter. At 131072 it never fires.
- The "still reasoning" notice is real. It moved to `agent_loop.py:841`.
  The emitter `_maybe_emit_reasoning_progress` is at lines 829-855.
- The error string is exact: "Assessment is unavailable; retry. No grade was
  saved." at `deeptutor/learning/semantic_assessment.py:172`.
- The due-review ordering is exact. `policy.py:281` `next_objective` puts
  pending questions first, then due reviews, then new learning.
  `navigation.py:131`, `navigation.py:178`, and `service.py:3023` all put
  `due_reviews` into the snapshot the tutor reads.
- The stuck turn is real. `turn_1796192151690_9e5ded2811` is `cancelled`
  with 28,111 `turn_events` rows. `mastery_path_leases` is empty.
- `pydantic_ai` is absent from `.venv`. Pydantic is 2.14.4. Python is 3.12.13.
- Ports 8001, 3782, and 4000 answer. The gateway key file exists.
- No `review_cards`, `worker_state`, or `popped_card` table exists yet.

The PydanticAI API names are also correct against current docs.
`DetectLoops`, `LoopDetectedError`, `Thinking(effort='max')`, `UsageLimits`,
`timeout=`, `RunTimedOut`, `RunCancelled`, `CancellationToken`,
`first_event_timeout`, `output_type`, `usage=ctx.usage`, and the
`get_model_settings` callable for a forced first tool call all exist.

Two details the plan states are now confirmed, not assumed:

- A delegate agent inherits the parent run deadline. Its own `timeout=` can
  only shorten it. This is documented behaviour.
- A shared `CancellationToken` cancels the whole tree. A delegate cancelling
  itself surfaces as a failed tool result, not a parent cancellation.

The design also matches this checkout's own rule. `mode.py` already says a
due date is a reminder, not a permission. `next_objective` breaks that rule.
The plan removes the contradiction at the source.

---

## 2. What the plan missed on this branch

This is the `cleanup/mastery-only` branch. It has its own contract.
The plan never names that contract. These gaps are real.

### 2.1 The 14-tool contract must be rewritten, not edited around

`deeptutor/agents/_shared/tool_composition.py` returns a hard-coded
`MASTERY_TOOL_NAMES` tuple of 14 tools. `compose_enabled_tools` ignores every
argument. `tests/runtime/test_mastery_tool_surface.py` asserts exactly 14.

The rework changes the tool surface in three places:

- It drops `mastery_mode`. The count becomes 13.
- It drops `mastery_assess` as a model-visible tool. It becomes a hand-written
  delegation tool. The count becomes 12.
- It adds no new model-visible tools for review. Review is not a chat tool.

So the tutor surface is 12 tools, and the contract test must change with it.
The assessor and card writer are separate PydanticAI agents. They get their
own tool sets (`rag`, `read_source`) outside this composition function.

`docs-for-dev/cleanup-contract.md` must be amended in the same change.

### 2.2 Three modes exist, not two

The plan says "the three review mode buttons" are removed. That is wrong.

`web/lib/mastery-mode.ts` defines `MASTERY_MODES = ["outline", "study", "review"]`.
The outline mode designs the path map. It is load-bearing for a new goal.
Removing all three buttons would break goal creation.

The correct cut is to remove only the review mode. Keep `outline` and `study`.
That changes these files, which the plan does not name:

- `deeptutor/capabilities/mastery/mode.py` (`MODES`, admission rules).
- `web/lib/mastery-mode.ts` (three modes, opening lines, review card copy).
- `deeptutor/api/routers/mastery_path.py:976` `set_session_mode`.
- `deeptutor/services/session/turns/request_preparer.py:471-489`.
- `deeptutor/services/session/turns/lifecycle.py:679` mode-change publish.
- `web/features/chat/ChatStateAdapter.tsx:2350-2927`.
- `web/contracts/generated/turn-protocol.ts:307` and the schema files.

### 2.3 The new endpoint paths do not exist and need a prefix decision

The plan names `/api/learning/mastery/review-cards` and friends.
No such prefix exists anywhere in the code.

The mastery router is mounted at `/api/mastery-paths` by
`deeptutor/modules/manifests/mastery.json`. Routes are manifest-driven through
`deeptutor/api/module_routes.py`. The auth policy there is `learning`.

So I must either put the card routes on the existing mastery router under
`/api/mastery-paths/...`, or add a new manifest entry with the new prefix.
The first option is less machinery. I will use it.

### 2.4 Contract generation is already broken on this checkout

`web/contracts/README.md` and `docs-for-dev/TESTING.md` tell me to run
`npm run contracts:generate` and `npm run contracts:check`.
Those scripts are absent from `web/package.json`. Only `typecheck`, `build`,
`dev`, `test:unit`, and `test:node` exist. `web/scripts/generate-contracts.mjs`
is present but is not wired to an npm script.

The plan adds six endpoints and a new answer route. That changes the OpenAPI
schema and `web/contracts/generated/api.ts` (18,048 lines).
This is a required step in my order, not an afterthought.

### 2.5 The verification harness is not on this machine

The branch contract describes `/srv/deeptutor-mastery/` with
`bin/verify_round2.sh` and `bin/ws_turn.py`. Neither exists here.
This Mac has the live runtime at `~/deeptutor/` and `~/deeptutor/start.sh`.
Past sessions confirm the harness lives on the VPS.

So my verification must run against the live stack, on a copied workspace,
not against the fixture harness the contract describes. I will state this
plainly rather than claim fixture gates passed.

### 2.6 The card table foreign key needs care

`review_cards` declares `FOREIGN KEY (path_id) REFERENCES mastery_paths(path_id)`.
The live `mastery_paths` table has `path_id TEXT PRIMARY KEY`, so that works.
But the storage layer creates all tables in one script and SQLite does not
enforce foreign keys unless `PRAGMA foreign_keys=ON` is set per connection.
The plan mentions this pragma only for manual deletion. I will set it in the
migration itself and keep transactions short.

### 2.7 The gateway session header has a hidden constraint

`proxy_hooks.py:66` rejects an empty `x-opencode-session` and the placeholder
`__deeptutor_conversation__`. The model catalog stores that placeholder in
four places. `deeptutor/services/llm/openai_http_client.py:137` rewrites it to
`dt_<session>` per request.

The PydanticAI factory must do the same rewrite. A worker agent has no chat
session, so it needs a stable id such as `dt_worker_review`. The plan says
this. It does not say that the rewrite currently lives inside the existing
OpenAI client, so the new factory must reproduce it exactly.

### 2.8 Four files are already modified and the plan touches one of them

`jj status` shows `REWORK_PLAN.md` added and four modified files under
`scripts/litellm/`. Those changes switch the primary model from
`hungerg-free` to `hy4`. The plan adds a `deeptutor-worker` alias to
`scripts/litellm/config.yaml`, which is one of those modified files.
I must not revert the model switch while adding the alias.

---

## 3. My own implementation order

The plan's twelve steps are sound in shape. I am reordering the early steps
so the slow turn stops before any new surface is built. Each step is one
reversible change with its own test.

### Step 0. Prove the failure and freeze a baseline

Copy the live workspace. Reproduce the two-job turn on the copy.
Record wall clock, tool calls, and event counts.
Back up the five files the plan lists, plus the two databases.
This gives me a before number for every later claim.

### Step 1. Install and probe, with a fake upstream first

`uv add "pydantic-ai-slim[openai]"` and `uv add "pydantic-ai-harness"`.
Pin both versions in `pyproject.toml` and `requirements/full.txt`.
The manifests carry `"requirements": []`, so the flat file must be updated
by hand and the change noted in the cleanup contract.

Then one probe: a single streamed call through the local gateway.
Confirm `Thinking(effort='max')` is accepted by the installed version.
Confirm `first_event_timeout=20` raises `ModelRequestTimeout` on a stalled
upstream. Do this against a stub, not the live Go endpoint.

### Step 2. The shared agent factory

One module builds the tutor, assessor, and card writer.
It owns the model, the gateway key, the session header rewrite,
`Thinking`, `DetectLoops`, `UsageLimits`, and the cancel token.
Nothing else in the codebase may construct an agent directly.

### Step 3. The streaming adapter, tested before cutover

Map PydanticAI events onto the existing `turn_events` types.
Keep `protocol_version: "2.0"`, `command_ack`, `fencing_token`,
`state_version`, and the twelve event types the contract names.
Test with `FunctionModel` and `TestModel`. Set `ALLOW_MODEL_REQUESTS=False`
for the whole test suite.

This is the risky piece. It must pass before any old file is deleted.

### Step 4. Stop the two-job turn

Remove due reviews from `next_objective` and from the three snapshot sites.
Delete the review block from `mastery_loop.yaml`. Keep `outline` and `study`.
Drop `mastery_mode` from the tool surface and update the contract test.
Replace the "retry" error text at `semantic_assessment.py:172` with a message
that names the real failure and never invites a retry.

This step alone kills the reported failure. It needs no new agent.

### Step 5. Cut the tutor over to PydanticAI

Route the mastery capability through the new adapter.
Keep `TurnApplicationService`, `ChatOrchestrator`, the lease, and the
websocket contract unchanged. Only the producer changes.

### Step 6. The assessor as a hand-written delegate

The delegate tool takes no model-controlled text. It loads the saved answer,
the objective, and the equivalent terms from the store.
Force it on the first step with a `get_model_settings` callable.
One call per turn. On failure it returns "Not graded".
Both callers (study answer and popped card) share one commit function.

### Step 7. The card tables and the scheduler

Add `review_cards`, `worker_state`, and `popped_card` through
`mastery_schema_migrations`. Set the foreign key pragma.
Reuse `BackgroundLeaderSupervisor` for the single leader tick.
Keep `scheduler.py` and `review_strategy.py` untouched. Their tests stay.

### Step 8. The card writer on a worker alias

Add `deeptutor-worker` to `config.yaml` with no fallback entry and
`max_retries: 0`. Give it a stable worker session id.
Trigger it after the engine commits a passing grade.

### Step 9. The side window and the card endpoints

Add the card routes to the existing mastery router.
Regenerate the OpenAPI schema and `api.ts`. Repair the missing npm scripts.
Build the side window, the count button, and the health indicator from
`worker_state.last_run_at`.

### Step 10. Pop, put back, and the pinned card

One idle-gate function. It refuses while a turn runs, a lease is held,
an assessor or writer is in flight, or a study question waits.
Pop writes no chat message. The pinned card is an overlay, not a row.
Auto put-back on reload and session end.

### Step 11. Route the card answer and delete the old loop

The engine reads `popped_card` first and routes to the assessor.
Exact-match cards skip the assessor.
Then delete `deeptutor/agents/loop/`, the review-mode read path,
and the dead prompt blocks. Keep the old loop in `jj` history.

---

## 4. Checks I will run

- The replay in section 13.1 of the plan, on a copied workspace.
- `deeptutor/learning/tests/test_scheduler.py` and `test_review_strategy.py`.
- `test_mastery_assess_partial.py`, `test_mastery_state_integrity.py`.
- `tests/runtime/test_mastery_tool_surface.py`, rewritten for the new surface.
- `test_mastery_mode.py`, retired or rewritten for two modes.
- The nine gateway tests in `scripts/litellm/tests/`.
- `scripts/check_references.py` after every manifest change.
- `scripts/log_gate.py` after a real turn. No ERROR or CRITICAL lines.
- `npm run typecheck`, `test:unit`, `test:node` in `web/`.
- `~/deeptutor/start.sh status` and `deeptutor doctor --online`.

## 5. Open decisions I own

These are mine to set, per section 15 of the plan. My current values:

- Tutor run `timeout=`: 600 seconds. Assessor delegate: 300 seconds, which
  can only shorten the inherited deadline.
- `UsageLimits(request_limit=4, tool_calls_limit=6)` for the tutor.
- `first_event_timeout=20` seconds on every agent.
- Worker tick: 60 seconds. Health dot turns stale after two missed ticks.
- Card pile cap: 50 visible rows. Overdue threshold: 7 days.
- New endpoints live under `/api/mastery-paths/review-cards/...`.

## 6. What I will not do

- I will not run two loops side by side.
- I will not lower `max_tokens` to fix the loop. The fix is one job per turn
  plus a wall-clock limit.
- I will not migrate the stuck session or the saved review mode values.
- I will not add a feature flag that keeps the old path alive.
- I will not claim fixture-harness gates passed. That harness is not here.
