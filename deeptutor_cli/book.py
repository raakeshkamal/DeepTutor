"""``deeptutor book ...`` CLI commands for the new BookEngine.

Currently exposes maintenance commands. (Authoring/reading still goes through
the API + web frontend.)
"""

from __future__ import annotations

import json

import typer

from .common import console


def register(app: typer.Typer) -> None:
    @app.command("list")
    def list_books() -> None:
        # mastery-only: deeptutor.book was removed
        return None

    @app.command("health")
    def health(
        book_id: str = typer.Argument(..., help="Book id."),
    ) -> None:
        # mastery-only: deeptutor.book was removed
        return None

    @app.command("refresh-fingerprints")
    def refresh_fingerprints(
        book_id: str = typer.Argument(..., help="Book id."),
    ) -> None:
        # mastery-only: deeptutor.book was removed
        return None
