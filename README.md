# DeepTutor — mastery-only build

A deliberately reduced DeepTutor: one tutoring capability (`mastery_path`),
thirteen tools, one knowledge base, English only. It is not the upstream
product — no chat mode, web tools, settings screen, or desktop app. The
cleanup contract in `docs-for-dev/cleanup-contract.md` is the source of
truth for what exists and what does not.

## Requirements

- Python 3.11–3.12 with [uv](https://docs.astral.sh/uv/)
- Node.js 22 (frontend)

## Install

```bash
uv sync --frozen
cd web && npm ci && cd ..
```

## Provider key

The router is configured by `deeptutor/inference.yaml`. It needs one
credential, `DEEPTUTOR_ROUTER_PRIMARY_KEY`, from the environment or from a
declared secret source. Set it before first run:

```bash
export DEEPTUTOR_ROUTER_PRIMARY_KEY=<your OpenRouter key>
```

## Knowledge base

Build one from a document (PDF or text) before teaching:

```bash
deeptutor kb create my-kb --doc ./books/example.pdf
deeptutor kb list
```

## Run

```bash
deeptutor doctor   # reports anything missing: key, YAML, knowledge base, ports
deeptutor start
```

Open <http://localhost:3782>. The first screen is the mastery home: your
learning paths, with **New topic** to create one. The backend serves on
port 8001 (settings), bound to loopback by default.

## Develop

```bash
uv run pytest -q          # API stopped, separate DEEPTUTOR_HOME
cd web && npm run typecheck && npm run build
```

See `AGENTS.md` for the architecture map and `deeptutor doctor` output
whenever setup is in doubt.
