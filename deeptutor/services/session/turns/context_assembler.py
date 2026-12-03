"""Context-builder boundary used by the turn executor."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from deeptutor.services.session.protocol import SessionStoreProtocol


class TurnContextAssembler:
    """Create the history/context assembler behind an injectable seam."""

    if TYPE_CHECKING:
        store: SessionStoreProtocol

    def _create_context_builder(self) -> Any:
        """Mastery is the only workspace, so tutoring memory is the only plan."""

        from deeptutor.capabilities.mastery.memory import MasteryContextBuilder

        return MasteryContextBuilder(self.store, defer_summary=True)
