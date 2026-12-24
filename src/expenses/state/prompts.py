"""Pending-prompt record (TR-7 DD-6, FR-16).

Which Telegram prompts are awaiting an answer, as ``(chat_id, message_id)`` pairs, so a
restarted application can find and remove the ones a previous run left behind (the Bot
API cannot list a chat's messages).

Unlike the processed-transaction log this is not append-only: entries are removed when a
workflow completes and the set is tiny (normally zero or one), so the file is a small
JSON document rewritten whole and atomically. There is no in-memory mirror — every
operation reads the file.

Reading is tolerant by design: a missing, unreadable or malformed file means "no pending
prompts". The worst outcome is a leftover message in the chat, which must never stop the
application from starting.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

Prompt = tuple[int, int]  # (chat_id, message_id)


class PendingPromptStore:
    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)

    def all(self) -> list[Prompt]:
        """Every recorded prompt, oldest first."""
        if not self._path.exists():
            return []
        try:
            document = json.loads(self._path.read_text(encoding="utf-8"))
            entries = document["prompts"]
            if not isinstance(entries, list):
                raise TypeError("'prompts' is not a list")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("ignoring unreadable pending-prompts file %s: %s", self._path, exc)
            return []
        prompts: list[Prompt] = []
        for entry in entries:
            try:
                prompt = (int(entry["chat_id"]), int(entry["message_id"]))
            except (KeyError, TypeError, ValueError):
                logger.warning("ignoring malformed pending-prompt entry %r", entry)
                continue
            if prompt not in prompts:
                prompts.append(prompt)
        return prompts

    def add(self, chat_id: int, message_id: int) -> None:
        """Record a prompt that now awaits an answer. No-op if already recorded."""
        prompts = self.all()
        if (chat_id, message_id) in prompts:
            return
        self._write([*prompts, (chat_id, message_id)])

    def discard(self, chat_id: int, message_id: int) -> None:
        """Forget a prompt (answered, or removed from the chat). No-op if absent."""
        prompts = self.all()
        if (chat_id, message_id) not in prompts:
            return
        self._write([prompt for prompt in prompts if prompt != (chat_id, message_id)])

    def _write(self, prompts: list[Prompt]) -> None:
        """Replace the file atomically: a crash leaves the old or the new version."""
        document = {
            "prompts": [
                {"chat_id": chat_id, "message_id": message_id} for chat_id, message_id in prompts
            ]
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(document, handle)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self._path)
