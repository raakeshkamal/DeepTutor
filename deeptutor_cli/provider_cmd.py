"""CLI commands for provider auth and access validation."""

from __future__ import annotations


import httpx
import typer


from .common import maybe_run


def register(app: typer.Typer) -> None:
    @app.command("login")
    def provider_login(
        provider: str = typer.Argument(
            ...,
            help=(
                "Provider: github-copilot (GitHub device login)"
            ),
        ),
    ) -> None:
        """Authenticate or validate provider access."""
        key = provider.strip().lower().replace("-", "_")
        if key == "github_copilot":
            maybe_run(_login_github_copilot())
            return
        raise typer.BadParameter(f"Unknown provider {provider}. Supported: github-copilot")


async def _login_github_copilot() -> None:
    """Authenticate with GitHub device flow and validate Copilot access."""
    try:
        from deeptutor.services.github_copilot_auth import (
            list_github_copilot_models,
            login_github_copilot,
        )
    except ImportError:
        typer.echo(
            "GitHub Copilot login dependencies are not installed. Install CLI deps: "
            "python -m pip install -e ./packaging/deeptutor-cli"
        )
        raise typer.Exit(code=1)
    try:
        token = await login_github_copilot(print_fn=typer.echo)
        typer.echo(
            "GitHub sign-in saved in DeepTutor's owner-private storage. Validating Copilot..."
        )
        models = await list_github_copilot_models()
        if not models:
            raise RuntimeError("No usable GitHub Copilot models are available for this account.")
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError) as exc:
        typer.echo(f"GitHub Copilot login failed: {exc}")
        raise typer.Exit(code=1) from exc
    account = getattr(token, "account_id", None) or "current account"
    typer.echo(f"GitHub Copilot login succeeded for {account}.")
    typer.echo(f"Available model: {models[0]}")


