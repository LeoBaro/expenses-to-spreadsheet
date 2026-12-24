"""ExpenseBot outbound calls against a fake PTB application (TR-6)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from telegram.error import BadRequest, Forbidden, NetworkError

from expenses.telegram_bot.bot import ExpenseBot
from expenses.telegram_bot.ports import LoggingUpdateHandler

CHAT = 42


class _TelegramBot:
    """Records delete/edit calls; raises the configured error instead, if any."""

    def __init__(self, *, delete_error=None, edit_error=None):
        self.delete_error = delete_error
        self.edit_error = edit_error
        self.deleted = []
        self.edited = []

    async def delete_message(self, chat_id, message_id):
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append((chat_id, message_id))

    async def edit_message_text(self, text, **kwargs):
        if self.edit_error is not None:
            raise self.edit_error
        self.edited.append((text, kwargs))


def _bot(telegram_bot):
    application = SimpleNamespace(
        bot=telegram_bot,
        add_handler=lambda handler: None,
        add_error_handler=lambda handler: None,
    )
    return ExpenseBot(application, LoggingUpdateHandler())


# --- retire_prompt (FR-16) -------------------------------------------------------


async def test_retire_prompt_deletes_the_message():
    telegram_bot = _TelegramBot()
    await _bot(telegram_bot).retire_prompt(CHAT, 101, "expired")
    assert telegram_bot.deleted == [(CHAT, 101)]
    assert telegram_bot.edited == []


async def test_retire_prompt_marks_as_expired_when_deletion_is_refused():
    """Telegram won't delete a message older than 48 hours: strip it instead."""
    telegram_bot = _TelegramBot(delete_error=BadRequest("Message can't be deleted for everyone"))
    await _bot(telegram_bot).retire_prompt(CHAT, 101, "expired")

    ((text, kwargs),) = telegram_bot.edited
    assert text == "expired"
    assert kwargs == {"chat_id": CHAT, "message_id": 101}  # no reply_markup → buttons gone


async def test_retire_prompt_gives_up_quietly_when_the_message_is_gone():
    telegram_bot = _TelegramBot(
        delete_error=BadRequest("Message to delete not found"),
        edit_error=BadRequest("Message to edit not found"),
    )
    await _bot(telegram_bot).retire_prompt(CHAT, 101, "expired")  # must not raise


@pytest.mark.parametrize("error", [NetworkError("httpx.ConnectError: "), Forbidden("blocked")])
async def test_retire_prompt_propagates_errors_worth_retrying(error):
    telegram_bot = _TelegramBot(delete_error=error)
    with pytest.raises(type(error)):
        await _bot(telegram_bot).retire_prompt(CHAT, 101, "expired")
    assert telegram_bot.edited == []  # not a refusal: don't fall back to the edit


async def test_retire_prompt_propagates_a_network_error_on_the_fallback_edit():
    telegram_bot = _TelegramBot(
        delete_error=BadRequest("Message can't be deleted for everyone"),
        edit_error=NetworkError("httpx.ConnectError: "),
    )
    with pytest.raises(NetworkError):
        await _bot(telegram_bot).retire_prompt(CHAT, 101, "expired")
