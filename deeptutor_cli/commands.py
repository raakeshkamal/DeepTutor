"""CLI command registrars consolidated from small command modules."""

from __future__ import annotations


# --- workspace_cmd ---
from pathlib import Path

import typer


def register_workspace(app: typer.Typer) -> None:
    @app.command("show")
    def show() -> None:
        """Show the active content workspace."""
        from deeptutor.services.workspace import get_content_workspace_service

        payload = get_content_workspace_service().describe_current()
        typer.echo(f"Path: {payload['path']}")
        typer.echo(f"Status: {payload['status']}")
        typer.echo(f"Output security: {payload['security_level']}")

    @app.command("set")
    def set_workspace(folder: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
        """Use FOLDER as the active content workspace."""
        from deeptutor.services.workspace import WorkspaceError, get_content_workspace_service

        try:
            binding = get_content_workspace_service().set_workspace(folder)
        except WorkspaceError as exc:
            raise typer.BadParameter(str(exc)) from exc
        typer.echo(f"Workspace set to {binding.root}")

    @app.command("reset")
    def reset() -> None:
        """Return to DeepTutor's default content workspace."""
        from deeptutor.services.workspace import WorkspaceError, get_content_workspace_service

        try:
            binding = get_content_workspace_service().set_workspace(None)
        except WorkspaceError as exc:
            raise typer.BadParameter(str(exc)) from exc
        typer.echo(f"Workspace reset to {binding.root}")

# --- plugin ---
from dataclasses import asdict
import json

from rich.console import Console
from rich.table import Table
import typer

console = Console()


def register_plugin(app: typer.Typer) -> None:
    @app.command("list")
    def plugin_list() -> None:
        """List the registered mastery capability and its tools."""
        from deeptutor.runtime.registry.capability_registry import get_capability_registry
        from deeptutor.runtime.registry.tool_registry import get_tool_registry

        table = Table(title="Registered mastery surface")
        table.add_column("Name", style="bold")
        table.add_column("Type")
        table.add_column("Status")
        table.add_column("Description")

        for definition in get_tool_registry().get_definitions():
            table.add_row(definition.name, "tool", "enabled", definition.description[:80])

        for manifest in get_capability_registry().get_manifests():
            table.add_row(
                manifest["name"],
                "capability",
                "enabled",
                manifest["description"][:80],
            )
        console.print(table)

    @app.command("info")
    def plugin_info(
        name: str = typer.Argument(..., help="Registered tool or capability name."),
    ) -> None:
        """Show details of a registered tool or capability."""
        from deeptutor.runtime.registry.capability_registry import get_capability_registry
        from deeptutor.runtime.registry.tool_registry import get_tool_registry

        tool = get_tool_registry().get(name)
        if tool:
            console.print_json(json.dumps(tool.get_definition().to_openai_schema(), indent=2))
            return

        capability = get_capability_registry().get(name)
        if capability:
            from deeptutor.app import DeepTutorApp

            availability = DeepTutorApp().get_capability_availability(name)
            console.print_json(
                json.dumps(
                    {
                        "name": capability.manifest.name,
                        "description": capability.manifest.description,
                        "cli_aliases": capability.manifest.cli_aliases,
                        "stages": capability.manifest.stages,
                        "tools_used": capability.manifest.tools_used,
                        "config_defaults": capability.manifest.config_defaults,
                        "availability": asdict(availability),
                    },
                    indent=2,
                )
            )
            return

        console.print(f"[red]'{name}' not found.[/]")
        raise typer.Exit(code=1)

# --- session_cmd ---
import json

import typer

from deeptutor.app import DeepTutorApp

from .chat import ChatState, _chat_repl
from .common import console, maybe_run, print_session_table


def register_session(app: typer.Typer) -> None:
    @app.command("list")
    def list_sessions(
        limit: int = typer.Option(20, "--limit", help="Maximum sessions to show."),
    ) -> None:
        """List existing sessions."""
        maybe_run(_list_sessions(limit))

    @app.command("show")
    def show_session(
        session_id: str = typer.Argument(..., help="Session id."),
        fmt: str = typer.Option("rich", "--format", help="Output format: rich | json."),
    ) -> None:
        """Show a session and its persisted messages."""
        maybe_run(_show_session(session_id, fmt))

    @app.command("open")
    def open_session(
        session_id: str = typer.Argument(..., help="Session id."),
    ) -> None:
        """Enter the interactive chat REPL with an existing session."""
        maybe_run(_chat_repl(ChatState(session_id=session_id)))

    @app.command("delete")
    def delete_session(
        session_id: str = typer.Argument(..., help="Session id."),
    ) -> None:
        """Move a session to the recycle bin (soft delete, recoverable)."""
        maybe_run(_delete_session(session_id))

    @app.command("rename")
    def rename_session(
        session_id: str = typer.Argument(..., help="Session id."),
        title: str = typer.Option(..., "--title", help="New session title."),
    ) -> None:
        """Rename a session."""
        maybe_run(_rename_session(session_id, title))


async def _list_sessions(limit: int) -> None:
    client = DeepTutorApp()
    sessions = await client.list_sessions(limit=limit)
    print_session_table(sessions)


async def _show_session(session_id: str, fmt: str) -> None:
    client = DeepTutorApp()
    session = await client.get_session(session_id)
    if session is None:
        console.print(f"[red]Session not found:[/] {session_id}")
        raise typer.Exit(code=1)

    if fmt == "json":
        console.print_json(json.dumps(session, ensure_ascii=False, default=str))
        return

    console.print(f"[bold]{session.get('title', '')}[/] ({session.get('id', '')})")
    console.print(
        f"[dim]capability={session.get('capability', '') or 'chat'} "
        f"status={session.get('status', '')} "
        f"messages={len(session.get('messages', []))}[/]",
        highlight=False,
    )
    for message in session.get("messages", []):
        role = str(message.get("role", "")).upper()
        content = str(message.get("content", "") or "").strip()
        console.print(f"\n[cyan]{role}[/]")
        if content:
            console.print(content)


async def _delete_session(session_id: str) -> None:
    client = DeepTutorApp()
    success = await client.delete_session(session_id)
    if not success:
        console.print(f"[red]Session not found:[/] {session_id}")
        raise typer.Exit(code=1)
    console.print(f"Deleted session {session_id}")


async def _rename_session(session_id: str, title: str) -> None:
    client = DeepTutorApp()
    success = await client.rename_session(session_id, title)
    if not success:
        console.print(f"[red]Session not found:[/] {session_id}")
        raise typer.Exit(code=1)
    console.print(f"Renamed {session_id} -> {title}")

# --- config_cmd ---
from pathlib import Path

from rich.console import Console
import typer

console = Console()


def register_config(app: typer.Typer) -> None:
    @app.command("providers")
    def config_providers() -> None:
        """List supported setup providers and their defaults as JSON."""
        import json

        from .setup_config import provider_options

        console.print_json(json.dumps(provider_options()))

    @app.command("apply")
    def config_apply(
        file: Path = typer.Argument(..., help="Setup JSON file (see docs-for-dev/AGENT_SETUP.md)."),
        home: Path | None = typer.Option(None, "--home", help="Runtime workspace root."),
        check: bool = typer.Option(
            False, "--check", help="Validate without writing settings or contacting providers."
        ),
    ) -> None:
        """Apply LLM, embedding, search, and port configuration without prompts."""
        import json

        from pydantic import ValidationError

        from .setup_config import (
            SetupConfig,
            apply_setup,
            prepare_profiles,
            prepare_system,
            select_runtime_home,
        )

        try:
            config = SetupConfig.model_validate(json.loads(file.read_text(encoding="utf-8")))
            profiles = prepare_profiles(config)
            runtime_home = select_runtime_home(home)
            system = prepare_system(config)
            if not check:
                apply_setup(profiles, system)
        except ValidationError as exc:
            # Never include input values: a rejected literal api_key may be a secret.
            errors = [
                {"field": ".".join(map(str, error["loc"])), "message": error["msg"]}
                for error in exc.errors(include_input=False, include_url=False)
            ]
            console.print_json(json.dumps({"ok": False, "errors": errors}))
            raise typer.Exit(code=2) from None
        except (OSError, ValueError) as exc:
            console.print_json(json.dumps({"ok": False, "error": str(exc)}))
            raise typer.Exit(code=2) from None

        console.print_json(
            json.dumps(
                {
                    "ok": True,
                    "status": "validated" if check else "applied",
                    "runtime_home": str(runtime_home),
                    "sections": [
                        name
                        for name in ("llm", "embedding", "search", "system")
                        if getattr(config, name) is not None
                    ],
                }
            )
        )

    @app.command("show")
    def config_show(
        home: Path | None = typer.Option(None, "--home", help="Runtime workspace root."),
    ) -> None:
        """Show current configuration."""
        import json

        if home is not None:
            from .setup_config import select_runtime_home

            select_runtime_home(home)

        from deeptutor.services.config import (
            load_config_with_main,
            load_system_settings,
            resolve_embedding_runtime_config,
            resolve_llm_runtime_config,
            resolve_search_runtime_config,
        )

        system_settings = load_system_settings()
        llm_runtime = resolve_llm_runtime_config()
        search_runtime = resolve_search_runtime_config()
        llm_info = {
            "binding_hint": llm_runtime.binding_hint,
            "provider": llm_runtime.provider_name,
            "provider_mode": llm_runtime.provider_mode,
            "model": llm_runtime.model,
            "base_url": llm_runtime.effective_url,
            "api_version": llm_runtime.api_version,
            "extra_headers": {name: "***" for name in llm_runtime.extra_headers},
            "api_key": "***" if llm_runtime.api_key else "(not set)",
        }
        try:
            embedding_runtime = resolve_embedding_runtime_config()
            embedding_info = {
                "status": "configured",
                "binding_hint": embedding_runtime.binding_hint,
                "provider": embedding_runtime.provider_name,
                "provider_mode": embedding_runtime.provider_mode,
                "model": embedding_runtime.model,
                "base_url": embedding_runtime.effective_url,
                "api_version": embedding_runtime.api_version,
                "extra_headers": {name: "***" for name in embedding_runtime.extra_headers},
                "api_key": "***" if embedding_runtime.api_key else "(not set)",
                "dimension": embedding_runtime.dimension,
            }
        except ValueError as exc:
            embedding_info = {
                "status": "not_configured",
                "message": str(exc),
            }

        try:
            main_cfg = load_config_with_main("main.yaml")
        except Exception:
            main_cfg = {}

        console.print_json(
            json.dumps(
                {
                    "ports": {
                        "backend": system_settings["backend_port"],
                        "frontend": system_settings["frontend_port"],
                    },
                    "llm": llm_info,
                    "embedding": embedding_info,
                    "search": {
                        "provider": search_runtime.provider or "(optional)",
                        "requested_provider": search_runtime.requested_provider or "(optional)",
                        "status": search_runtime.status,
                        "fallback_reason": search_runtime.fallback_reason,
                        "base_url": search_runtime.base_url,
                        "proxy": search_runtime.proxy,
                        "api_key": "***" if search_runtime.api_key else "(not set)",
                    },
                    "language": main_cfg.get("system", {}).get("language", "en"),
                    "tools": list(main_cfg.get("tools", {}).keys()),
                },
                indent=2,
                ensure_ascii=False,
            )
        )

# --- doctor ---
import socket


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def run_doctor() -> int:
    problems = 0

    from deeptutor.inference_contract import contract_candidates, load_contract

    contract_path = next(
        (str(path) for path in contract_candidates() if path.is_file()), None
    )
    contract = None
    if contract_path is None:
        print("YAML        missing: no inference.yaml found")
        problems += 1
    else:
        try:
            contract = load_contract()
            print(f"YAML        ok      {contract_path} (schema {contract.schema_version})")
        except Exception as exc:
            print(f"YAML        INVALID {contract_path}: {exc}")
            problems += 1

    if contract is None:
        print("Key         unknown (contract did not load)")
        problems += 1
    else:
        from deeptutor.inference_contract import secret_value

        missing = [
            spec.env for spec in contract.secrets if not secret_value(spec.env)
        ]
        if missing:
            print(f"Key         missing {', '.join(missing)}")
            problems += 1
        else:
            names = ", ".join(spec.env for spec in contract.secrets) or "none declared"
            print(f"Key         ok      {names} present")

    try:
        from deeptutor.knowledge.manager import KnowledgeBaseManager
        from deeptutor.services.path_service import get_path_service

        # Same base the kb CLI commands use, not the manager's cwd-relative
        # default, so doctor agrees with `deeptutor kb list` anywhere.
        base_dir = get_path_service().project_root / "data" / "knowledge_bases"
        names = KnowledgeBaseManager(base_dir=str(base_dir)).list_knowledge_bases()
    except Exception as exc:
        names = []
        print(f"Knowledge base unknown ({type(exc).__name__})")
    if names:
        print(f"Knowledge base ok      {len(names)} configured: {', '.join(names)}")
    elif contract is not None:
        print("Knowledge base missing  no knowledge base configured yet")
        problems += 1

    try:
        from deeptutor.services.config import load_system_settings

        settings = load_system_settings()
        for label, key in (("backend", "backend_port"), ("frontend", "frontend_port")):
            port = int(settings[key])
            state = "in use (already running?)" if _port_in_use(port) else "free"
            print(f"Ports       {label} {port} {state}")
    except Exception as exc:
        print(f"Ports       unknown ({type(exc).__name__})")

    if problems:
        print(f"Doctor: NOT READY ({problems} problem(s))")
        return 1
    print("Doctor: ready")
    return 0
