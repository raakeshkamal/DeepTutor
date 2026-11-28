"""
CLI commands for managing partner instances.
"""

from __future__ import annotations

import asyncio

from rich.console import Console
from rich.table import Table
import typer

console = Console()


def register(app: typer.Typer) -> None:
    @app.command("list")
    def partner_list() -> None:
        # mastery-only: deeptutor.services.partners was removed
        return None

    @app.command("start")
    def partner_start(
        name: str = typer.Argument(..., help="Partner ID to start."),
    ) -> None:
        # mastery-only: deeptutor.services.partners was removed
        return None

    @app.command("stop")
    def partner_stop(
        name: str = typer.Argument(..., help="Partner ID to stop."),
    ) -> None:
        # mastery-only: deeptutor.services.partners was removed
        return None

    @app.command("create")
    def partner_create(
        name: str = typer.Argument(..., help="Partner ID."),
        display_name: str = typer.Option("", "--name", "-n", help="Display name."),
        soul: str = typer.Option("", "--soul", "-s", help="Soul markdown (the persona)."),
        model: str = typer.Option("", "--model", "-m", help="Model override."),
    ) -> None:
        # mastery-only: deeptutor.services.partners.workspace was removed
        return None
