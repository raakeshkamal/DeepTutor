"""Unified repository-backed session management."""

from .protocol import SessionStoreProtocol
from .sqlite_store import (
    SQLiteSessionStore,
    get_sqlite_session_store,
    get_sqlite_session_store_for,
    make_imported_session_id,
)
from .turn_runtime import TurnRuntimeManager, get_turn_runtime_manager

def get_session_store() -> SessionStoreProtocol:
    """Return the session store: SQLite is the only session backend."""
    return get_sqlite_session_store()


__all__ = [
    "SessionStoreProtocol",
    "SQLiteSessionStore",
    "TurnRuntimeManager",
    "get_session_store",
    "get_sqlite_session_store",
    "get_sqlite_session_store_for",
    "get_turn_runtime_manager",
    "make_imported_session_id",
]
