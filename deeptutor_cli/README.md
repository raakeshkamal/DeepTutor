# DeepTutor CLI

An agent-first command line for DeepTutor. Two paths carry almost everything:

- **`run`** — one turn of any capability, built to be called by an agent.
- **`chat`** — an interactive REPL, built for a person.

## Install from this checkout

```bash
cd DeepTutor
uv sync                                  # Python dependencies, including LiteLLM
uv run deeptutor init --home ~/deeptutor # writes data/user/settings for that runtime home
uv run deeptutor start                   # backend on :8001, frontend on :3782
```

`deeptutor start` launches both processes in the foreground. Add `--detach` to
return to the shell, then `deeptutor stop` to shut them down again. The runtime
home holds settings, knowledge bases and sessions, so `DEEPTUTOR_HOME` selects
which set of them the CLI reads.

The web UI is only needed for the browser surface. The CLI runs without it.

## Commands

| Command | What it does |
| --- | --- |
| `init` | Create or update `data/user/settings` for this workspace |
| `run` | Run one capability in a single turn |
| `chat` | Interactive chat REPL |
| `start` / `stop` | Launch or stop the backend and frontend together |
| `serve` | Start the API server only |
| `kb` | Create, extend, search and score knowledge bases |
| `skill` / `skills` | Manage skills and install from hubs |
| `config` | Inspect and apply configuration |
| `session` | Manage shared sessions |
| `provider` | Provider OAuth login |
| `workspace` | Manage the user content workspace |
| `module` | Install, remove and inspect optional modules |
| `plugin` | List plugins |

`deeptutor <command> --help` prints the full option list for that command.

## `run`

```bash
deeptutor run mastery_path "teach me vectors" --format json
```

`run` takes a capability name and a message. Useful options:

- `--session <id>` resume an existing session instead of starting one.
- `--kb <name>` attach a knowledge base (repeatable).
- `--tool <name>` enable a specific tool (repeatable).
- `--language/-l` response language; this build answers in English.
- `--config key=value` capability configuration, repeatable.
- `--format rich|json` render for a terminal, or print the raw turn payload.

## `chat`

```bash
deeptutor chat --capability mastery_path --kb rust-month-of-lunches
```

`chat` opens a REPL on one session. `--session` resumes, `--capability` picks the
capability the first turn uses, and `--kb`, `--tool` and `--language` behave as
they do for `run`. Type `exit` or press Ctrl-D to leave.

## Knowledge bases

```bash
deeptutor kb create rust-month-of-lunches --doc ~/books/rust.pdf
deeptutor kb list
deeptutor kb search rust-month-of-lunches "borrow checker"
```

A knowledge base is built once and searched many times. `kb eval` scores
retrieval against a question set, and `kb eval-diff` compares two of those
reports so a change to the index can be measured instead of guessed.

## Settings

Settings are JSON and YAML files under `data/user/settings/` in the runtime
home. `deeptutor config` prints the effective values. Project-root `.env` files
are not read. Inference lives in `deeptutor/inference.yaml`, and the secrets it
needs are resolved at load time from the environment or the model catalog.

## Environment

- `DEEPTUTOR_HOME` — runtime home directory. Defaults to `~/deeptutor`.
- `DEEPTUTOR_INFERENCE_CONFIG` — path to an inference contract other than the shipped one.
- `DEEPTUTOR_ROUTER_PRIMARY_KEY` — the router credential. When unset, it is
  resolved from `OPENROUTER_API_KEY` or from the model catalog.
