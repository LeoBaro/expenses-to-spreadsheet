"""State Manager (TR-7).

Guarantees idempotent processing (FR-13): tracks processed transaction identifiers in
an append-only local file, mirrored by an in-memory set for O(1) membership checks.
Runtime state, not business data.

Also keeps the pending-prompt record (FR-16): which Telegram prompts are awaiting an
answer, so a restarted application can remove the ones left behind.
"""

from expenses.state.manager import StateManager
from expenses.state.prompts import PendingPromptStore

__all__ = ["PendingPromptStore", "StateManager"]
