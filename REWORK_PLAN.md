# DeepTutor mastery tutor rework plan

**Status:** design only. No code, settings, or database changes are part of this document.
**Owner decision:** replace the existing agent loop. Do not run a second loop beside it.
**Language runtime:** Python 3.12 in `/Users/raakeshkamal/Documents/DeepTutor/.venv`.
**Version control:** use `jj`. Use `uv` for all Python work.

---

## 0. How to read this plan

This plan rewrites the mastery tutor. It replaces the old loop with PydanticAI agents.
It also turns review into a learner choice. Review stops being a mode of the chat.

Each section states one part of the design. Section 12 lists the ordered work steps.
Section 13 lists the checks that prove the rework is done. Section 14 lists the risks.

The design came from five conversations. Their conclusion files are listed in section 15.
All decisions in this document are settled. No decision waits for the user.

---

## 1. Current state, verified on 2026-12-02

| Item | Value |
| --- | --- |
| Backend | `http://127.0.0.1:8001`, running |
| Frontend | `http://localhost:3782`, running |
| LiteLLM gateway | `http://127.0.0.1:4000`, running |
| Active model alias | `deeptutor-chat` to `openai/hy4` at `https://opencode.ai/inference/go/openai/v1` |
| `agents.yaml` → `capabilities.chat` | `temperature: 0.2`, `responding.max_tokens: 131072` |
| `model_catalog.json` → `llm` | `deeptutor-chat`, `reasoning_effort: max`, `context_window: 1048576` |
| `model_catalog.json` → `task` | `deeptutor-chat`, `reasoning_effort: max` |
| Stuck turn | `turn_1796192151690_9e5ded2811`, status `cancelled` |
| `mastery_path_leases` | empty |
| `pydantic_ai` in the virtual environment | absent |
| `pydantic` in the virtual environment | 2.14.4 |

All experimental edits made earlier in the day were reverted. The config files are
byte-identical to their backups. The current config is the original config.

The working copy has four pre-existing modified files under `scripts/litellm/`.
Those files are unrelated to this plan. This plan does not touch them.

---

## 2. The failure that started the rework

Session: `Intuition for RTOS Managed Concurrency`.
Path: `topic_1631e1c738ae4b23a8a5ec398ab1137a`.
Session id: `unified_1795866302588_4690620f`.
Turn: `turn_1796192151690_9e5ded2811`, started 06:15:51 on 2026-12-02.

The turn ran more than 18 minutes. It produced 28,111 turn events. It produced
18,769 thinking chunks and 40 "still reasoning" progress notices. It produced 23
visible content chunks. Those 23 chunks formed one short paragraph. No quiz card
ever appeared.

Saved tool calls from the turn:

| Time | Tool | Result |
| --- | --- | --- |
| 06:19:49 | `mastery_mode` | switched `study` to `review` |
| 06:23:09 | `mastery_quiz` | at 06:25:54 returned "Assessment is unavailable; retry. No grade was saved." |
| 06:28:41 | `mastery_status` | returned the full path snapshot |
| 06:32:08 | `mastery_status` | returned the full path snapshot again |

The learner wrote an answer on 2026-12-02 about Zephyr layers. That answer replied
to a question asked on 2026-11-28. The tutor said the answer was accurate. The
tutor never saved a grade. At the same time, a spaced-repetition review was due for
a different, older objective. The engine put both jobs into one turn.

The model wrote about 95,000 characters of reasoning per model call. Its reasoning
kept saying "but the snapshot says review", "one more check", and "now write the
final response". It then started again. The learner saw the same waiting sentence
every 15 seconds.

---

## 3. Root cause chain

Six faults stack on top of each other. Fixing one fault leaves the others alive.

### Fault 1. The output budget is far too large

`~/deeptutor/data/user/settings/agents.yaml` sets `capabilities.chat.responding.max_tokens`
to `131072`. That value came from September. It was set for MiMo V2.6 Pro, whose
hidden reasoning consumed that budget. `deeptutor/agents/loop/pipeline.py:410`
returns `respond_max_tokens` as `loop_max_tokens`. That is the single per-round
token ceiling. Every round can emit 131,072 tokens before anything stops it.

### Fault 2. The new model streams its reasoning

The main model was changed to Go `hy4` on the morning of 2026-12-02. The catalog
sends `reasoning_effort: max` on both the `llm` and `task` profiles.
`scripts/litellm/config.yaml` says `hy4` publishes the effort levels `none` and
`high`, and merely accepts other values. It also returns its reasoning text.
Each round writes about 95,000 characters of reasoning. DeepTutor shows every chunk.

### Fault 3. The only guard is unreachable

`deeptutor/agents/loop/loop_state.py:15` defines `_reasoning_budget_exhausted`.
It fires only when a round is truncated, or when `completion_tokens` reaches
`max_tokens`. At 131,072, a 25,000-token reasoning round is nowhere near the cap.
The guard never fires. `deeptutor/agents/loop/agent_loop.py:841` prints
"The model is still reasoning; it has not produced an answer or tool action yet."
every 15 seconds. That notice does nothing.
`_STREAM_IDLE_TIMEOUT_SECONDS = 90.0` in the same file only covers a stream that
produces no chunk at all. `hy4` streams constantly, so it never trips.
`deeptutor/agents/loop/reasoning_recovery.py` offers the `stop` strategy, but the
active config uses `prompt`. `DEFAULT_CHAT_PARAMS` sits at
`deeptutor/services/config/loader.py:288`.

### Fault 4. Every tool call buys another full round

Each tool result starts a fresh model call with the whole context. That context
held about 20,000 tokens. `DEFAULT_MAX_ROUNDS = 8` sits at
`deeptutor/agents/loop/pipeline.py:107`. This turn used `mastery_mode`,
`mastery_quiz`, and two `mastery_status` calls. Each one cost three to four
minutes of reasoning.

### Fault 5. A tool failed and its error invites a retry

`deeptutor/learning/semantic_assessment.py:172` hides the real exception behind
"Assessment is unavailable; retry. No grade was saved." The tutor received that
text. Nothing counted repeated calls. The 2026-11-22 session found the same hole
and fixed only `mastery_assess`. The memo `_ASSESS_PACKET_BUILDS` sits at
`deeptutor/capabilities/mastery/tools.py:2326`.

### Fault 6. The model has no tie-breaker

`deeptutor/learning/policy.py:281` defines `next_objective`. Line 318 puts
`due_reviews` ahead of new learning. `deeptutor/learning/navigation.py:131` and
`:178` put `due_reviews` into the runtime snapshot. `deeptutor/learning/service.py:3023`
does the same. `deeptutor/learning/policy.py:439` counts them. Review mode refuses
anything the learner has not passed. So the answer about Zephyr layers stayed open.
The engine gave no rule that says which job wins. The model read both rules again
and again.

One separate symptom: tutoring memory was skipped. The request was 22,526 tokens
against a 20,000 token budget. That is not the loop. It leaves the tutor with less
context.

---

## 4. Design principles

These rules are settled. They govern every later section.

1. **One job per turn.** The job comes from the learner's latest message.
2. **One job per component.** Each component gets one job, its own tools, and its own time limit.
3. **The engine never injects review.** Review is a choice the learner makes.
4. **The engine owns state.** The engine stores grades, due dates, round counts, and time limits.
5. **An agent proposes.** The engine commits. No agent writes a grade.
6. **The chat transcript stays pure.** No review question and no review grade enter the chat message table.
7. **Long thinking stays.** That is the user's choice. A turn ends after one long, finished answer.
8. **No failure becomes a retry instruction.** A failed step records "Not graded" and stops.
9. **Background work never takes the paid fallback.**
10. **Replace the old loop.** The frontend protocol stays. The old loop is deleted.

---

## 5. Target architecture

### 5.1 Four components

| Component | Kind | Job | Model | Writes |
| --- | --- | --- | --- | --- |
| Tutor | PydanticAI agent | Teach the current lesson from the learner's message | Yes, `deeptutor-chat`, effort `max` | Chat messages, turn events |
| Assessor | PydanticAI agent | Grade one learner answer against one objective | Yes, `deeptutor-chat`, effort `max` | A proposed `Verdict` only |
| Card writer | PydanticAI agent | Write two or three review cards when a lesson is passed | Yes, `deeptutor-chat` | `review_cards` rows |
| Scheduler | Plain timed code | Read due dates and flip cards to `available` | No model | `review_cards.state`, `worker_state.last_run_at` |

The scheduler is not an agent. It has no judgment to make. The card writer is an
agent because writing a question needs language judgment. Different jobs get
different shapes.

The user asked whether the review worker can also be an agent. The answer is a
split. The date flip stays plain code. The card writing becomes an agent.

### 5.2 Boundaries

The engine owns these things. No model may change them directly.

- Grades and mastery evidence.
- Due dates and review strategy presets.
- The number of tool rounds.
- The wall-clock time limit.
- The turn lease and the fencing token.
- The popped-card pointer.

The agents own these things.

- Which knowledge base pages to read.
- When they have enough material.
- The words of the lesson, the verdict, or the card.

Engine verification stays. The engine checks that each cited passage exists in the
stored source. `SourceQuoteMismatch` in
`deeptutor/learning/semantic_assessment.py:42` already does this. Checking pages is
not choosing pages. Choosing pages belongs to the assessor.

### 5.3 The assessor as a delegate

PydanticAI supports agent delegation. A tool on the parent runs
`await assessor.run(...)`. Each delegation runs in its own run with its own message
history. The delegate never sees the parent conversation. That is the independence
we need.

**Use a hand-written delegation tool, not `SubAgents`.** The Harness `SubAgents`
capability exposes `delegate_task(agent_name, task)`. The tutor writes the `task`
text. The tutor can copy its own lesson into that text. That breaks independence.
A hand-written tool takes no text from the model. It reads the saved answer from
the server. It builds a fresh prompt for the assessor.

Two callers reach the same assessor:

- The tutor calls it as a delegate for a study answer.
- The engine calls it directly for a popped review card.

Both paths end the same way. The assessor proposes. The engine commits.

**One clock covers both agents.** A delegate inherits the parent deadline. Its own
`timeout=` can shorten that deadline. It cannot lengthen it. One `timeout=` on the
tutor run bounds both. One shared `CancellationToken` cancels both.
`usage=ctx.usage` puts both under one `UsageLimits`.

**Force the delegate call on the first step.** Use a per-step `tool_choice`
callable from a capability's `get_model_settings`. Without this, the tutor thinks
before the tool, the assessor thinks, then the tutor thinks again. That is three
long runs. With the forced call, the tutor thinks once, waits, and writes feedback.

### 5.4 Three guards on the delegation tool

The old loop began when `mastery_assess` failed and said "retry". Three rules stop
it from starting again.

1. The tool returns "Not graded" on failure. It never returns "retry".
2. The tool allows one call per turn. `max_calls=1` or an equivalent guard.
3. `DetectLoops(action='error')` ends repeated calls with `LoopDetectedError`.

`DetectLoops` also catches `repeated_thinking` while the response streams. That is
the exact shape of the 18 minute turn. It lives in `pydantic-ai-harness`, which is
on 0.x releases. Pin its version.

### 5.5 What the assessor receives

The assessor receives a self-contained package:

- The objective sentence, verbatim.
- The learner's answer, verbatim.
- The stored question contract, including equivalent terms.
- The list of knowledge bases it may search.
- Tools that read those knowledge bases.

`output_type` is the existing `Verdict` model. That model has `result`,
`confidence`, `feedback`, and `reference_answer`. Its `receipt()` sets `final`
only when the result is not `ungraded` and confidence is at least 0.8.

The assessor does not receive the tutor's lesson text. It does not receive chat
history. It does not receive the runtime snapshot. That absence is what makes it
independent.

The assessor has no memory of the tutor's analogy. The learner may use the tutor's
words instead of the textbook words. The stored card carries equivalent terms.
Pass that list to the assessor.

Exact match cards need no agent. A stored answer compared to the learner's text
needs no model. Only open answers and own-words checks go to the assessor.

### 5.6 What the tutor receives

The tutor receives the lesson title, the section, the learner's message, and the
list of knowledge bases. It has tools that read those knowledge bases and prepare a
lesson. It chooses the pages. It decides when it has enough. It writes the lesson.

No saved lesson packet. No server step that chooses pages. No rebuild when a
source changes. One agent, one task, its own tools. The engine supplies the lesson
title and the available knowledge bases. The engine does not supply selected text.

The automatic profile question is deleted. The stored profile stays. A fact is
recorded only when the learner offers one.

### 5.7 What the card writer receives

The engine triggers the card writer after it commits a passing grade. The card
writer receives the objective and the knowledge base list. It writes two or three
cards. Each card holds a question, an expected answer, options when needed, an
explanation, a difficulty, and equivalent terms. It writes them once, when the
lesson is passed. It does not see chat history. It does not see the tutor lesson
text. It runs on demand, not on a timer.

Preparing a card is therefore not a zero-model operation. The card writer is an
agent. The scheduler still makes zero model calls. The side window still opens
with no waiting.

### 5.8 Flow diagrams

Study answer:

```mermaid
flowchart TD
  L[Learner message] --> E{Engine router}
  E -->|study answer| T[Tutor run, one timeout]
  T -->|step 1, forced tool call| A[Assessor delegate, own history]
  A -->|Verdict proposal| C[Engine commits grade and due date]
  C --> T
  T -->|feedback text| U[Learner sees feedback]
```

Popped review card:

```mermaid
flowchart TD
  B[Learner clicks pop] --> I{Idle gate}
  I -->|busy| X[Pop refused, nothing changes]
  I -->|clear| P[Pin card above composer]
  P --> M[Learner types the answer]
  M --> R[Engine routes answer to assessor with card contract]
  R --> A[Assessor run]
  A -->|Verdict| C[Engine commits grade and due date]
  C --> G[Grade appears on pinned card]
  G --> K[Card closes, composer returns to study]
```

---

## 6. Data model

### 6.1 Existing tables that stay

These tables stay. The rework adds to them or stops reading parts of them.

| File | Table | Use after the rework |
| --- | --- | --- |
| `~/deeptutor/data/user/chat_history.db` | `sessions` | Chat transcript, pure study content |
| same | `messages` | Chat messages only |
| same | `turns` | Turn state, lease, fencing token |
| same | `turn_events` | Frontend event stream |
| same | `turn_submissions` | Client submission dedupe |
| same | `assessment_attempts` | Grade history |
| same | `notebook_entries` | Question bank, stored questions and answers |
| `~/deeptutor/data/user/workspace/learning/mastery/mastery.sqlite3` | `mastery_paths` | Path and outline |
| same | `mastery_events` | Progress events |
| same | `mastery_interactions` | The one open chat question |
| same | `mastery_path_leases` | One active turn per path |
| same | `mastery_path_sessions` | Session to path binding |
| same | `mastery_review_strategies` | Forgetting calculations and presets |
| same | `mastery_learning_evidence` | Mastery evidence |

Keep the scheduler that sets due dates. `deeptutor/learning/scheduler.py`,
`deeptutor/learning/review_strategy.py`, and their tests already work. Only the
delivery changes. A due date becomes a row in a queue. It stops being a mode.

Keep one distinction. The learner's own request to revisit a lesson stays. That
request is already a choice. It belongs in study mode.

### 6.2 New table: `review_cards`

Location: `~/deeptutor/data/user/workspace/learning/mastery/mastery.sqlite3`.
Add it through `mastery_schema_migrations`. Back up the file first.

```sql
CREATE TABLE review_cards (
    card_id           TEXT PRIMARY KEY,
    path_id           TEXT NOT NULL,
    knowledge_point_id TEXT NOT NULL,
    objective_text    TEXT NOT NULL,
    question_text     TEXT NOT NULL,
    expected_answer   TEXT NOT NULL,
    options_json      TEXT,              -- nullable, choice cards only
    explanation       TEXT NOT NULL,
    difficulty        TEXT NOT NULL,
    equivalent_terms  TEXT NOT NULL,     -- JSON array of accepted wording
    question_kind     TEXT NOT NULL,     -- 'exact' | 'open'
    source_refs_json  TEXT,              -- nullable, cited passages
    state             TEXT NOT NULL,     -- 'waiting' | 'available' | 'popped' | 'closed'
    due_at            REAL NOT NULL,
    created_at        REAL NOT NULL,
    graded_at         REAL,              -- nullable
    verdict_json      TEXT,              -- nullable
    FOREIGN KEY (path_id) REFERENCES mastery_paths(path_id)
);
CREATE INDEX review_cards_due ON review_cards(path_id, state, due_at);
```

`question_kind = 'exact'` skips the assessor. The engine compares the stored answer
to the learner text. `question_kind = 'open'` goes to the assessor.

Both kinds enter the pile. This answers the earlier open item about card types.

### 6.3 New table: `worker_state`

```sql
CREATE TABLE worker_state (
    singleton     INTEGER PRIMARY KEY CHECK (singleton = 1),
    last_run_at   REAL,
    leader_id     TEXT,
    last_error    TEXT
);
```

One row only. The built-in timed job service has one elected leader. Write
`last_run_at` at the end of every successful tick. The frontend reads this row.

### 6.4 New table: `popped_card`

```sql
CREATE TABLE popped_card (
    session_id   TEXT PRIMARY KEY,
    card_id      TEXT NOT NULL,
    popped_at    REAL NOT NULL,
    FOREIGN KEY (card_id) REFERENCES review_cards(card_id)
);
```

One row per session. This row is the router. It changes where the next learner
message goes. It never writes a chat message.

### 6.5 Card state machine

| From | Event | To | Writes |
| --- | --- | --- | --- |
| — | Engine commits a passing grade | `waiting` | Two or three card rows from the card writer |
| `waiting` | Scheduler tick, `due_at <= now` | `available` | `state`, `worker_state.last_run_at` |
| `available` | Learner clicks pop, idle gate clear | `popped` | `popped_card` row |
| `popped` | Learner clicks put back | `available` | Delete `popped_card` row |
| `popped` | Reload or session end | `available` | Delete `popped_card` row |
| `popped` | Engine commits the grade | `closed` | `graded_at`, `verdict_json`, delete `popped_card` |
| `popped` | Assessment fails | `popped` | No grade. Show "Not graded" |

No card disappears. No answer disappears. The due date only decides when a card
appears in the list. If the date moves, the card appears earlier or later.

The saved grade is history. It never changes. Grading the same card twice is a
normal check, not a new rule. Showing a card for the lesson in the chat is a
display choice, not a correctness problem. The three idempotency rules proposed
earlier are dropped.

### 6.6 What stays unread

Saved sessions hold `mastery_session_mode: review` in `preferences_json`. Leave the
old field in the database. Stop reading it. Review becomes a type on a card. Old
sessions keep their value and the engine ignores it.

Delete the dead review-mode code in a separate change. That change covers the tool
table, the prompt block, the playbook, the status tool, a server endpoint, and
three buttons.

### 6.7 The stuck session

Leave it alone. No migration step. The cancelled turn, the December 2 answer, and
the saved review mode stay as history. Handle it when it becomes an issue.

---

## 7. PydanticAI implementation

### 7.1 Install

`pydantic_ai` is absent from the virtual environment. Python is 3.12. Pydantic is
2.14.4. PydanticAI needs Python 3.11 or newer.

```sh
cd ~/Documents/DeepTutor
uv add "pydantic-ai-slim[openai]"
uv add "pydantic-ai-harness"
```

`pydantic-ai-harness` supplies `DetectLoops`. It is on 0.x releases. Pin the exact
version and record it in the dependency file. Its API can change between minor
versions.

Do not use the larger `pydantic-ai` package. It pulls Logfire, the command line
tool, Evals, and the web UI. This project needs none of them.

### 7.2 Model and provider wiring

The gateway serves OpenAI chat completions. Use `OpenAIChatModel`, not
`OpenAIResponsesModel`.

```python
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

model = OpenAIChatModel(
    'deeptutor-chat',
    provider=OpenAIProvider(
        base_url='http://127.0.0.1:4000/v1',
        api_key=GATEWAY_MASTER_KEY,
    ),
)
```

The gateway config already uses `os.environ/OPENCODE_GO_API_KEY` and
`master_key: os.environ/DEEPTUTOR_LITELLM_KEY` in `scripts/litellm/config.yaml`.
`scripts/litellm/serve.py` loads the Go key into the process. Read the local
master key from `~/deeptutor/litellm/proxy.key` at startup. Never print it. Never
commit it. `scripts/litellm/proxy_hooks.py:59` rejects an empty
`x-opencode-session` header and rejects the placeholder
`__deeptutor_conversation__`. Every agent request must carry a resolved session
header. Put that header in one shared agent factory, not in each tool.

Do not use the PydanticAI Gateway. The local gateway already exists.

### 7.3 Unified thinking

Long thinking stays. Set it once in the factory.

```python
from pydantic_ai.capabilities import Thinking

agent = Agent(model, capabilities=[Thinking(effort='max'), DetectLoops(action='error')])
```

`Thinking(effort='max')` maps to the provider's native format. The equivalent raw
setting is `model_settings={'thinking': 'max'}`. `openai_reasoning_effort` takes
precedence when set. Use the unified field only.

This replaces `reasoning_effort` in `model_catalog.json`. After the cutover, the
catalog value is ignored by the tutor path. Keep the old field until the old loop
is deleted.

**Version check before step 1.** The `ThinkingEffort` type in older releases lists
`minimal`, `low`, `medium`, `high`, and `xhigh`. The current capability docs also
accept `max`. Confirm the installed version accepts `max` before setting it. If it
does not, use `xhigh` for the capability and keep the gateway's
`reasoning_effort: max` in `ModelSettings` with `openai_reasoning_effort`. Do not
guess. Run one short probe through the gateway and read the first response.

The project declares `requires-python = ">=3.11,<3.15"` in `pyproject.toml`.
`uv add` edits that same file. Keep the existing constraint.

### 7.4 The limits, with exact names

`UsageLimits` has no wall-clock field. It has `request_limit`,
`tool_calls_limit`, `output_tokens_limit`, `total_tokens_limit`,
`input_tokens_limit`, `per_request_input_tokens_limit`, and `cost_limit`. The
default `request_limit` is 50. Set it to a small fixed number.

The wall-clock limit is `timeout=` on the run method. It covers every model
request, tool call, and hook. It raises `RunTimedOut`.

```python
from pydantic_ai import UsageLimits

limits = UsageLimits(request_limit=4, tool_calls_limit=6)
result = await agent.run(prompt, usage_limits=limits, timeout=600,
                         cancellation_token=token)
```

`RunTimedOut` keeps `exc.all_messages()`. It subclasses `RunCancelled` and
`TimeoutError`. On timeout, cancel the stream and finish with what completed. Do
not start a new round.

`ModelSettings` has three other time knobs:

| Knob | Bounds | Raises |
| --- | --- | --- |
| `first_event_timeout` | Wait for the first streamed part | `ModelRequestTimeout` with `setting='first_event_timeout'` |
| `request_timeout` | One whole model request | `ModelRequestTimeout` |
| `timeout` | Wait for each streamed chunk | `ModelTimeoutError` |

`first_event_timeout` stops applying once output starts. A long chain of reasoning
runs on. So `timeout=` on the run is the real bound. Set `first_event_timeout`
short, around 20 seconds. It catches a gateway that accepts a request and never
starts streaming.

`Agent(tool_timeout=...)` bounds one tool call. On expiry the model receives
"Timed out after N seconds." That is a retried tool result. It consumes the tool's
retry budget. Set it for knowledge base reads only.

`RunContext.deadline` and `ctx.remaining_time()` let a tool size its own work.
`ctx.usage_limits` exposes the remaining budget.

### 7.5 Cancellation

Use one `CancellationToken` per run. A token is single-use. Mint a fresh one for
each turn. Share it across the tutor and the assessor delegate. That cancels the
whole tree from the stop button.

```python
from pydantic_ai import CancellationToken, RunCancelled

token = CancellationToken()
# the websocket cancel_turn handler calls token.cancel()
```

Wire it to `deeptutor/api/contracts/turn_protocol.py:108`, which defines
`CancelTurnCommand` with `protocol_version: "2.0"`. The handler lives at
`deeptutor/api/routers/unified_ws.py:296`. `RunCancelled.all_messages()` gives the
completed history to persist.

`RunContext.cancel()` cancels from inside a tool. A delegate cancelling itself does
not cancel the parent. A shared token cancels both.

Do not use Harness `BackgroundTools` inside the chat turn. It delivers a result as
a follow-up user message. That creates a second job in the turn.

### 7.6 Streaming adapter

`run_stream_events()` yields `PartStartEvent` and `PartDeltaEvent`, ending with
`AgentRunResultEvent`. It does not assemble text for you. The adapter must piece
together streamed text and structured output itself.

Map PydanticAI parts to the existing `turn_events` types:

| PydanticAI part | `turn_events.type` | Notes |
| --- | --- | --- |
| Thinking part delta | `thinking` | Keep long thinking visible |
| Text part delta | `content` | Learner-facing prose |
| Tool call part | `tool_call` | Record name and arguments |
| Tool return part | `tool_result` | Record result |
| Final result event | `done` | End the turn |
| Cancelled or timed out | `error` | Plain text, never "retry" |

Keep the `protocol_version: "2.0"` websocket shape. Keep the `command_ack` event
from `deeptutor/api/contracts/turn_protocol.py:207`. Keep `turns.fencing_token`
and `state_version`. The frontend protocol stays.

The old `deeptutor/agents/loop/agent_loop.py:841` progress notice is deleted. It
reported waiting without stopping it. If a progress line is wanted, emit one only
when `ctx.remaining_time()` crosses a threshold.

### 7.7 The hand-written delegation tool

```python
@tutor.tool
async def grade_study_answer(ctx: RunContext[Dep]) -> str:
    """Grade the answer saved for this turn. Call once. Never retry."""
    answer = await store.load_answer(ctx.deps.turn_id)
    objective = await store.load_objective(ctx.deps.kp_id)
    terms = await store.load_equivalent_terms(ctx.deps.kp_id)
    prompt = build_assessor_prompt(answer, objective, terms)
    verdict = await assessor.run(
        prompt, usage=ctx.usage,
        usage_limits=assessor_limits,
        timeout=assessor_timeout,
    )
    receipt = await engine.commit_grade(ctx.deps.turn_id, verdict.output)
    return receipt.summary
```

Rules for this tool:

- No model-controlled arguments. The model cannot pass chat text into it.
- `usage=ctx.usage` aggregates usage under the parent `UsageLimits`.
- The delegate gets its own message history. It never sees the parent conversation.
- The delegate inherits the parent deadline. Its `timeout=` can only shorten it.
- The engine commits. The tool returns a receipt string.
- On any failure, return "Not graded". Raise no `ModelRetry`. Never say "retry".

The popped-card path skips the tutor. The engine calls `assessor.run` directly
with the card contract. It then commits the grade. No chat message is written.

### 7.8 Output types

Use `output_type=Verdict` on the assessor. PydanticAI uses Tool Output by default.
It registers the schema as an output tool. That works with the OpenAI-compatible
gateway. Wrap it in `ToolOutput(Verdict, name='submit_verdict')` only if the tool
name must be stable.

Keep `receipt()` in `deeptutor/learning/semantic_assessment.py` as the single place
that decides `final`. Do not let a model-supplied `passed` flag grant mastery. That
flag is already deprecated in the tool table.

Replace the generic error at `deeptutor/learning/semantic_assessment.py:172`. It
must name the real failure and say that no grade was saved. It must never include
the word "retry".

### 7.9 Loop detection

```python
from pydantic_ai_harness import DetectLoops

capabilities = [Thinking(effort='max'), DetectLoops(action='error')]
```

`DetectLoops` catches `repeated_call`, `repeated_result`, `repeated_text`,
`alternating_calls`, `repeated_thinking`, `repeated_stream_text`,
`repeated_tool_args`, and `repeated_parallel_call`. `RepetitionDetector` defaults
are 20 to 2000 character periods, 8 repeats, and 2000 total characters. It stops
the stream inside one response. That is the guard the old loop never had.

### 7.10 Tests

Use `TestModel` and `FunctionModel`. Use `Agent.override` to swap models. Set
`ALLOW_MODEL_REQUESTS=False` globally in the test suite. That blocks any real
gateway spend during tests.

The first test asserts the rule. Give it a pending unanswered study answer and a
due review for a different objective. Assert that the chat turn sees only the
learner's answer. Assert that no due review appears in the runtime snapshot.

Other tests:

- The delegation tool receives no learner text from the model.
- The assessor history contains no tutor lesson text.
- A failed assessor returns "Not graded" and no retry word.
- `DetectLoops` ends a repeated tool call.
- `RunTimedOut` keeps completed messages and ends the turn.
- `CancellationToken` cancels the tutor and the delegate together.
- Exact match cards never start an assessor run.
- Pop writes no row in `messages`.

---

## 8. Gateway and background work

### 8.1 No paid fallback for background jobs

`scripts/litellm/config.yaml` defines a fallback. `deeptutor-chat` falls back to
`deeptutor-openrouter` on an explicit Go allowance error.
`scripts/litellm/proxy_hooks.py:31` implements `QuotaOnlyRouter`. It allows that
fallback only for status codes 402, 403, and 429 with an allowance word.

The card writer and the assessor can run when the learner is not watching. They
must never take the paid fallback. Add a second model group in `config.yaml`:

```yaml
- model_name: deeptutor-worker
  litellm_params:
    model: openai/hy4
    api_base: https://opencode.ai/inference/go/openai/v1
    api_key: os.environ/OPENCODE_GO_API_KEY
    timeout: 120
    max_retries: 0
  model_info:
    id: deeptutor-go-hy4-worker
    mode: chat
    max_output_tokens: 8192
```

Do not add `deeptutor-worker` to `router_settings.fallbacks`. Set
`max_retries: 0`. If the Go endpoint refuses, the job records failure and stops.
No agent receives an instruction to try again.

The tutor keeps `deeptutor-chat` and its existing fallback. That is learner-facing
work. The learner can see it and cancel it.

### 8.2 Timeouts at the gateway

`config.yaml` sets `timeout: 600` and `stream_timeout: 600` for the chat alias.
Keep those for the tutor. The PydanticAI `timeout=` on the run is the real bound.
Set the worker alias to 120 seconds.

Do not lower `max_output_tokens` in the catalog to fix the loop. The rework fixes
the loop with one job per turn and one wall-clock limit. The old 131072 value stays
until the old loop is deleted.

### 8.3 Single leader for the scheduler

The built-in timed job service already elects one leader. Use it. One process
writes `worker_state.last_run_at`. That is why the frontend health indicator can
trust the value. The leader writes to the local SQLite file. Keep transactions
short while the server is running.

### 8.4 Session header

`proxy_hooks.py:62` requires a resolved `x-opencode-session`. The card writer has
no chat session. Give it a stable worker session id of its own. Never use the
placeholder value. Never forward a learner credential.

---

## 9. Front end

### 9.1 Where the code lives

The web app is Next.js. Relevant directories:

| Path | Use |
| --- | --- |
| `web/app/(workspace)/learning/` | Mastery route |
| `web/components/learning/` | Mastery components |
| `web/components/chat/` | Composer and transcript |
| `web/components/common/` | Shared panels and notices |
| `web/components/quiz/` | Existing card rendering |
| `web/components/sidebar/` | Button and drawer patterns |

Reuse the existing side drawer and notice helper. This design adds pieces. It does
not invent a new shell.

### 9.2 The side window

The side window is a list. It shows every card in `available` state. It is not a
second place to answer. Each row has two actions: **Pop** and **Put back**.

Each row shows the objective name, the oldest due date, and the question kind.
Mark cards older than a threshold as `overdue`. Cap the visible pile. Offer one
clear action to clear the pile.

The button that opens the window shows the count and the oldest due date. Show
"3 waiting" and nothing else. Add no red dot, no streak, and no "falling behind"
text.

### 9.3 The worker health indicator

The worker reads dates and writes rows. That takes milliseconds. There is no work
for the learner to wait for. A spinning circle would report work that is not
happening. So the indicator reports health, not progress.

The real risk is a silent worker. If the worker stops, the count stops growing.
The learner then sees zero waiting cards and believes nothing is due. A last-run
time catches it.

Five pieces make up the indicator:

1. The button shows the count and the oldest due date. Always.
2. The window header shows "Last checked 2 minutes ago" and one status dot.
3. The dot changes when no run succeeded for two intervals.
4. A "Check now" button runs the worker once on demand.
5. When a card becomes `available`, that card highlights once. No message appears.

Read `worker_state.last_run_at`. Do not poll the model.

One case needs a real progress state. If a card has no stored question, the card
writer agent must generate one. Then show "Preparing one card" with a spinner and
a cancel action. That job must use `deeptutor-worker` and never take the paid
fallback. Everything else is a database read.

### 9.4 Pop and put back

Pop is a learner choice. The engine never pops a card on its own. Pop writes no
chat message. Pop changes where the next learner message goes.

**Pop preconditions, all checked by one function:**

```
idle(session_id) == true
```

Idle means nothing is doing any work at that moment. The function returns false
when any of these is active:

- A chat turn is running.
- The lesson lock, `mastery_path_leases`, is held.
- An assessor run is in flight.
- A card writer run is in flight.
- A live stream is open.
- The quiet window after a `done` event is not over.

The quiet window belongs to the finishing turn. The lesson stays busy until the
turn closes. A new turn sent in that window is refused today. Keep that behaviour.

Add one more condition. Pop is allowed only when no study question waits for an
answer. The engine holds one open question per path. If both a study question and
a popped card wait, the next typed answer is ambiguous. One open question at a
time removes that.

**When the gate is busy:** show a short disabled reason. Change no state.

**When the gate is clear:**

1. Set `review_cards.state = 'popped'`.
2. Insert one `popped_card` row for the session.
3. Pin the card above the composer. Do not append a message.

### 9.5 The pinned card

The pinned card is a UI overlay. It is not a row in `messages`. It shows the
question, the options when present, and its source. It shows "Answer this card"
and a "Put back" button.

While a card is popped, the composer accepts only the answer to that card. Any
typed message is the answer. To continue the lesson, the learner puts the card
back first. Without this rule, a study message gets graded against the review
contract. That is a wrong grade.

The chat transcript stays a pure study transcript. No review question and no
review grade enter `messages`.

### 9.6 Answering and closing

1. The learner types the answer in the normal input.
2. The engine reads `popped_card` and routes the answer to the assessor.
3. Exact match cards skip the assessor. The engine compares the stored answer.
4. Open cards go to the assessor with the card contract and equivalent terms.
5. The assessor proposes a `Verdict`. The engine commits it.
6. The engine writes the grade and the next due date.
7. The grade appears on the pinned card. The card closes.
8. The engine deletes the `popped_card` row. The composer returns to study.

While the assessor reads sources, the card shows a loading state. That is honest.
Real work is happening.

If assessment fails, the card stays open. It shows "Not graded". The due date does
not change. No agent receives a retry instruction.

### 9.7 Put back

Put back changes no saved state about learning. It sets the card back to
`available` and deletes the `popped_card` row. The count on the button stays. The
chat returns to the study lesson. It works before an answer and after a pop.

Auto put-back on reload and on session end. That is settled. Without it, the
pointer can block the lesson forever.

### 9.8 The popup

One popup per hour. Four guards:

1. It appears only when the count is above five.
2. The hour starts when the learner dismisses it, not when it appears.
3. It appears only while the chat is idle. Never during streaming, a tool call,
   or a card answer.
4. Opening the side window cancels the pending popup.

It closes by itself after eight seconds. It offers "Open cards" and "Mute for
this session". Mute stops all popups for that session. A three hour study session
then gets at most three popups.

The idle guard is the important one. A popup during a streaming turn puts a second
demand on the learner at the moment the tutor is working.

The popup shows the count and the oldest due date. It adds no pressure language.

### 9.9 What the interface stops showing

The three review mode buttons above the chat are removed. The mode switch display
is removed. The repeated "still reasoning" notice is removed. The automatic
profile question is removed.

The stop button stays. It now cancels the whole PydanticAI run tree through the
shared `CancellationToken`.

---

## 10. Back end changes

### 10.1 One router, one job

The engine routes each learner message. It reads `popped_card` first.

| Condition | Route |
| --- | --- |
| `popped_card` row exists | Assessor with the card contract. No chat message. |
| No popped card, study answer | Tutor run with the forced delegation tool. |
| No popped card, normal message | Tutor run, one job from the learner. |

The engine never adds a due review to the turn. The runtime snapshot for the tutor
contains the lesson title, the section, the learner message, and the knowledge
base list. It contains no due list. It contains no mode switch instruction.

### 10.2 Files to change

| File | Change |
| --- | --- |
| `deeptutor/learning/policy.py:281` | Remove due reviews from `next_objective`. Line 318 stops sorting them ahead. |
| `deeptutor/learning/policy.py:439` | Stop counting due reviews for the chat snapshot. |
| `deeptutor/learning/navigation.py:131`, `:178` | Remove `due_reviews` from the runtime snapshot. |
| `deeptutor/learning/service.py:3023` | Remove `due_reviews` from the snapshot. |
| `deeptutor/capabilities/mastery/prompts/en/mastery_loop.yaml` | Delete the review block and the lines that tell the tutor to switch mode. |
| `deeptutor/capabilities/mastery/tools.py` | Remove review-mode gating from the tool table. Keep grading available in study. |
| `deeptutor/capabilities/mastery/tools.py:2326` | Delete `_ASSESS_PACKET_BUILDS` and server-side packet assembly. The assessor fetches its own pages. |
| `deeptutor/learning/semantic_assessment.py:172` | Replace the generic error. Name the real failure. Never say "retry". |
| `deeptutor/api/routers/mastery_path.py` | Remove the mode-change endpoint. Add the card endpoints in section 10.3. |
| `deeptutor/api/routers/unified_ws.py:296` | Keep `cancel_turn`. Wire it to `CancellationToken`. |
| `deeptutor/agents/loop/*` | Delete after the adapter is live. See section 11. |

Keep `deeptutor/learning/scheduler.py` and
`deeptutor/learning/review_strategy.py`. They compute due dates. Only delivery
changes. Keep their tests.

### 10.3 New endpoints

| Method | Path | Job |
| --- | --- | --- |
| `GET` | `/api/learning/mastery/review-cards` | List `available` cards, count, oldest due date |
| `GET` | `/api/learning/mastery/worker-state` | `last_run_at` and leader health |
| `POST` | `/api/learning/mastery/review-cards/{card_id}/pop` | Run the idle gate, then pin the card |
| `POST` | `/api/learning/mastery/review-cards/{card_id}/put-back` | Return to `available`, clear the pointer |
| `POST` | `/api/learning/mastery/worker/check-now` | Run one scheduler tick on demand |
| `POST` | `/api/learning/mastery/review-cards/clear` | Cap and clear action for the pile |

The answer to a popped card goes through the same message route as a study answer.
The engine decides by `popped_card`. No new answer endpoint is needed.

Grading is engine-owned. `POST /progress/{book_id}/skip-question` at
`deeptutor/api/routers/mastery_path.py:1380` stays for the chat question. The card
grade does not touch it.

`_cancel_active_learning_turn` at `deeptutor/api/routers/mastery_path.py:108`
stays for the lease. The popped-card pointer is not a turn lease.

### 10.4 Lease and recovery

Keep `mastery_path_leases`. Keep `turns.fencing_token` and `state_version`. Keep
`deeptutor/runtime/coordination/recovery.py`. A worker that disappears still
produces a clear failure. That recovery marks an orphan turn as failed with
"The worker executing this turn was lost; regenerate to retry". Replace that text
with a plain "Not graded" equivalent for the new path. Never give a retry
instruction to an agent.

### 10.5 What is deleted, in a separate change

After the new path is live, delete the old review mode. One change per group:

1. The review block in the mastery prompt.
2. The playbook line that says to quiz due items again.
3. The due list injection in `mastery_status`.
4. The server endpoint that accepts a mode change.
5. The three review buttons in the front end.
6. The `mastery_session_mode` read path.

Leave the saved values in the database. Do not migrate them.

---

## 11. Replacing the old loop

The user chose replacement. Do not run PydanticAI beside the old loop. Do not add
a feature flag that keeps both paths alive.

The old loop owns these things. Each one moves to the adapter:

| Old owner | New owner |
| --- | --- |
| `deeptutor/agents/loop/agent_loop.py` streaming | `run_stream_events()` plus the adapter in 7.6 |
| `deeptutor/agents/loop/pipeline.py` round cap | `UsageLimits(request_limit=...)` |
| `agent_loop.py:841` progress notice | Deleted |
| `deeptutor/agents/loop/loop_host.py` empty-round recovery | `DetectLoops` and `RunTimedOut` handling |
| `deeptutor/agents/loop/reasoning_recovery.py` | Deleted. `timeout=` replaces it. |
| `deeptutor/agents/loop/loop_state.py:15` | Deleted. `timeout=` replaces it. |
| `deeptutor/agents/chat/prompts/en/agentic_chat.yaml` | Replaced by agent `instructions`. |
| `mastery_prepare_lesson`, `rag`, `mastery_status`, `mastery_assess` as tutor tools | New tool set in section 7.7 and section 5.6 |

The frontend protocol stays. `turn_events`, `turns`, `messages`, the websocket
`protocol_version: "2.0"`, and `command_ack` keep their shapes. Only the producer
changes.

This is the largest part of the work. There is no fallback path. Test the adapter
with `TestModel` before deleting any old file.

---

## 12. Ordered work steps

Steps 1 to 5 stop the slow turn. Steps 6 to 11 build the review choice.
Step 12 removes the old code.

1. Add the dependencies. Build one shared agent factory. It sets the model, the
   limits, `Thinking`, `DetectLoops`, the cancel token, and the session header.
2. Write the first test with `TestModel`. Assert that a due review never enters
   the chat turn. Set `ALLOW_MODEL_REQUESTS=False`.
3. Write the streaming adapter. Map PydanticAI events to existing `turn_events`.
   Keep the websocket protocol. Test with `FunctionModel`.
4. Cut over the tutor run. Remove due reviews from `next_objective` and the
   runtime snapshot. Delete the automatic profile question.
5. Build the assessor delegate. Replace `mastery_assess` in the tutor turn. Force
   the delegate call on the first step. Replace the generic "retry" error.
6. Add the `review_cards`, `worker_state`, and `popped_card` tables. Back up the
   SQLite file first. Add the migration row.
7. Add the scheduler and the health indicator. Use the elected leader. No model.
8. Add the card writer agent. Trigger it after a passing grade. Use
   `deeptutor-worker` with no paid fallback.
9. Add the side window, the count button, and the popup. Add the card endpoints.
10. Add pop, put back, the pinned card, and the idle gate. Add auto put-back on
    reload and session end.
11. Wire the card answer route to the assessor. Add the loading state and the
    "Not graded" state.
12. Delete the old agent loop, the old review mode, and the old prompt blocks.
    Keep the scheduler and the forgetting calculations.

Run `~/deeptutor/start.sh restart` after each step that changes the backend. Check
that ports 8001, 3782, and 4000 answer 200.

---

## 13. Verification

### 13.1 The original failure must not return

Replay the exact state that caused the 18 minute turn. Use a copied workspace.

- Path `topic_1631e1c738ae4b23a8a5ec398ab1137a`.
- A study answer about Zephyr layers on 2026-12-02.
- A due review for the older RTOS-versus-bare-metal objective.
- A saved `mastery_session_mode: review`.

Assert all of these:

| Check | Expected |
| --- | --- |
| Due review in the runtime snapshot | Absent |
| Jobs in the tutor prompt | One, from the learner message |
| Mode switch during the turn | None |
| Turn ends | Yes, with one long finished answer |
| `turn_events` type `progress` with "still reasoning" | Zero |
| Repeated `mastery_status` calls | Zero |
| Grade for the Zephyr answer | Saved by the engine |
| Old review mode value | Ignored |

### 13.2 Latency checks

Long thinking stays. Measure the wall clock, not the token count.

| Check | Expected |
| --- | --- |
| One turn exceeds `timeout=` | Never. `RunTimedOut` ends it. |
| Long thinking runs per study answer | Two: tutor once, assessor once |
| Gateway request with no first part after 20 seconds | `ModelRequestTimeout` |
| `CancellationToken` from the stop button | Cancels tutor and delegate together |
| `DetectLoops` on a repeated tool call | `LoopDetectedError`, run ends |

### 13.3 Review choice checks

| Check | Expected |
| --- | --- |
| Pop while a turn runs | Refused, no state change |
| Pop while a study question waits | Refused, no state change |
| Pop when idle | Card pinned, no row in `messages` |
| Answer while pinned | Routed to the assessor with the card contract |
| Exact match card | No assessor run |
| Failed assessment | "Not graded", no retry word, card stays open |
| Put back | No learning state change |
| Reload or session end | Auto put-back, pointer cleared |
| Popup frequency | At most one per hour |
| Popup during streaming | Never |
| Worker alias on allowance error | No paid fallback, job records failure |
| `worker_state.last_run_at` | Advances after each successful tick |

### 13.4 Regression checks

- `deeptutor/learning/tests/test_scheduler.py` passes.
- `deeptutor/learning/tests/test_review_strategy.py` passes.
- `deeptutor/learning/tests/test_mastery_mode.py` is retired or rewritten.
- `deeptutor/learning/tests/test_mastery_assess_partial.py` still passes.
- `deeptutor/learning/tests/test_mastery_state_integrity.py` still passes.
- The gateway proxy tests pass. Run the nine tests from the fork.
- `deeptutor doctor --online` passes after the restart.
- `~/deeptutor/start.sh status` reports all three services.

### 13.5 Rollback

Keep the old loop in version control history. Use `jj` to revert a step. Back up
these files before each step:

- `~/deeptutor/data/user/settings/agents.yaml`
- `~/deeptutor/data/user/settings/model_catalog.json`
- `~/deeptutor/data/user/workspace/learning/mastery/mastery.sqlite3`
- `~/deeptutor/data/user/chat_history.db`
- `scripts/litellm/config.yaml`

Keep the short transactions rule for SQLite while the server runs. Use
`PRAGMA foreign_keys=ON` for any manual row deletion.

---

## 14. Honest costs and risks

1. **Three model runs per study answer become two.** The forced first-step tool
   call removes one. Tutor thinks once, waits, then writes feedback. Two long runs
   remain. That is the user's accepted price.
2. **Three agents spend the Go allowance.** Exact match cards skip the assessor.
   The card writer runs once per passed lesson. The scheduler has no model.
3. **The assessor can pick a weak page.** A server step prevents that. That server
   step is the spoon-feeding complexity the user rejected. Correcting one weak
   page later costs less than code that chooses pages for the model.
4. **The assessor has no memory of the tutor's analogy.** Equivalent terms from
   the stored card reduce wrong grades.
5. **`pydantic-ai-harness` is on 0.x releases.** Pin the version. Read the release
   notes before any upgrade.
6. **Replacement has no fallback path.** Test the adapter before deleting old files.
7. **The old stuck session stays broken.** No migration. Handle it when it matters.
8. **A learner can skip cards.** Fewer reviews is the result. The window shows the
   count and the oldest due date. Nothing forces the learner.
9. **Two callers reach one assessor.** Both must use the same `Verdict` and the
   same engine commit. Keep one shared function for that path.

---

## 15. Implementation decisions owned by the agent

These are not user decisions. The implementing agent sets them.

- The exact `timeout=` seconds and `UsageLimits` numbers.
- The adapter module layout and file names.
- The `deeptutor-worker` alias details in `config.yaml`.
- The worker tick interval and the dot threshold for the health indicator.
- The card pile cap and the overdue threshold.
- The exact test file names.

---

## 16. Decision provenance

These conversations produced the design. Read them again before starting.

| File | Contribution |
| --- | --- |
| `~/.pi/agent/sessions/--Users-raakeshkamal-repos-gitlab-t212-alert--/2026-12-02T06-29-33-551Z_01a23571-b2ef-742c-ac08-f089762760b3.jsonl` | First diagnosis, the review-as-choice plan, two-step recommendation |
| `~/.pi/agent/sessions/--Users-raakeshkamal-repos-gitlab-t212-alert--/2026-12-02T07-02-46-914Z_01a23590-1d82-742c-ac08-f08dfe652474.jsonl` | Drops the three idempotency rules. Four-line design. |
| `~/.pi/agent/sessions/--Users-raakeshkamal-repos-gitlab-t212-alert--/2026-12-02T06-59-49-635Z_01a2358d-6902-742c-ac08-f08b802e1a0b.jsonl` | Deletes the profile question. Tutor stays an agent with its own tools. |
| Main conversation, 2026-12-02 | Assessment as an independent agent, PydanticAI, pop and put back, all settled answers |

Key user decisions, verbatim where short:

- "i accept the long thinking of the model that is on purpose"
- "review should be choice dude. it should never fuck with interfere with current learning"
- "replace bro. drain the slop"
- "it should just go straight to assesor that is more simple"
- "idle means nothing is doing any work ATM"
- "i honestly could not care less about old slop"

---

## 17. Reference: exact source locations

| Location | Fact |
| --- | --- |
| `deeptutor/agents/loop/agent_loop.py:841` | The 15 second reasoning progress notice |
| `deeptutor/agents/loop/agent_loop.py` | `_STREAM_IDLE_TIMEOUT_SECONDS = 90.0` |
| `deeptutor/agents/loop/pipeline.py:107` | `DEFAULT_MAX_ROUNDS = 8` |
| `deeptutor/agents/loop/pipeline.py:410` | `loop_max_tokens` returns `respond_max_tokens` |
| `deeptutor/agents/loop/loop_state.py:15` | `_reasoning_budget_exhausted` |
| `deeptutor/agents/loop/reasoning_recovery.py:29` | Strategies `prompt`, `stop`, `increase_output_budget` |
| `deeptutor/agents/loop/loop_host.py:285` | `recover_empty` and the reasoning-only nudge |
| `deeptutor/services/config/loader.py:288` | `DEFAULT_CHAT_PARAMS` |
| `deeptutor/services/config/loader.py:339` | `_STAGED_CAPABILITY_DEFAULTS` with `chat` |
| `deeptutor/learning/semantic_assessment.py:46` | `Verdict` with `result`, `confidence`, `feedback`, `reference_answer` |
| `deeptutor/learning/semantic_assessment.py:53` | `receipt()` sets `final` at confidence 0.8 |
| `deeptutor/learning/semantic_assessment.py:162` | `_complete_json` with `max_tokens=8192` |
| `deeptutor/learning/semantic_assessment.py:172` | "Assessment is unavailable; retry. No grade was saved." |
| `deeptutor/capabilities/mastery/tools.py:1182` | `MasteryQuizTool`, "THE TURN ENDS HERE" |
| `deeptutor/capabilities/mastery/tools.py:1607` | `_end_turn_on_card` |
| `deeptutor/capabilities/mastery/tools.py:2326` | `_ASSESS_PACKET_BUILDS` |
| `deeptutor/capabilities/mastery/loop.py:169`, `:661` | `_card_end_marker` |
| `deeptutor/learning/policy.py:194`, `:281`, `:318`, `:439` | `due_reviews` and `next_objective` |
| `deeptutor/learning/navigation.py:131`, `:178` | Due list in the snapshot |
| `deeptutor/api/contracts/turn_protocol.py:108` | `CancelTurnCommand` |
| `deeptutor/api/contracts/turn_protocol.py:207` | `CommandAckEvent` |
| `deeptutor/api/routers/unified_ws.py:296` | `cancel_turn` handler |
| `deeptutor/api/routers/mastery_path.py:108`, `:1380` | Lease cancel and skip question |
| `deeptutor/runtime/coordination/recovery.py:92` | Worker-lost failure text |
| `scripts/litellm/config.yaml` | `deeptutor-chat` to `openai/hy4`, timeout 600, one paid fallback |
| `scripts/litellm/proxy_hooks.py:31`, `:59` | `QuotaOnlyRouter` and the session header rule |
| `~/deeptutor/start.sh` | Starts gateway, backend on 8001, frontend on 3782 |

---

## 18. Reference: PydanticAI API names used here

| Name | Use |
| --- | --- |
| `Agent` | Tutor, assessor, card writer |
| `OpenAIChatModel`, `OpenAIProvider` | Local gateway at `127.0.0.1:4000/v1` |
| `Thinking(effort='max')` | Unified thinking level |
| `DetectLoops(action='error')` | Repeated calls and repeated thinking |
| `LoopDetectedError` | Ends a looping run |
| `UsageLimits` | Request and tool-call caps. No wall clock. |
| `timeout=` on `run` | Wall-clock limit for the whole run |
| `RunTimedOut`, `RunCancelled` | Completed history after a stop |
| `ModelSettings` | `first_event_timeout`, `request_timeout`, `timeout` |
| `first_event_timeout` | Wait for the first streamed part |
| `CancellationToken` | Stop button across the run tree |
| `RunContext.deadline`, `ctx.remaining_time()` | Tool-side deadline checks |
| `run_stream_events()` | `PartStartEvent`, `PartDeltaEvent`, `AgentRunResultEvent` |
| `output_type=Verdict` | Structured verdict from the assessor |
| `ToolOutput` | Optional named output tool |
| `usage=ctx.usage` | Shared usage across parent and delegate |
| `TestModel`, `FunctionModel`, `Agent.override` | Tests with no model calls |
| `ALLOW_MODEL_REQUESTS=False` | Blocks real spend in tests |
| `agent delegation` by hand | Assessor with its own message history |
| `BackgroundTools` | Do not use inside the chat turn |

Verified against the PydanticAI documentation on 2026-12-02. The relevant pages
are `/docs/ai/install/`, `/docs/ai/core-concepts/timeouts/`, `/docs/ai/api/pydantic-ai/usage/`,
`/docs/ai/guides/multi-agent-applications/`, `/docs/ai/harness/detect-loops/`, and
`/docs/ai/core-concepts/agent`.

---

**End of plan. No code has been changed by this document.**

