"""Runtime configuration (seed for TR-0).

Only the settings needed by the Transaction Poller are defined here for now; other
components will extend this as they are implemented.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EXPENSES_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Enable Banking ---
    eb_api_base_url: str = "https://api.enablebanking.com"
    eb_application_id: str = ""
    eb_private_key_path: Path | None = None
    # Account UID obtained from the one-time consent/session flow (POST /sessions).
    eb_account_uid: str = ""
    # Server-side status filter; "BOOK" returns only settled transactions.
    eb_transaction_status: str = "BOOK"
    # Whitelisted redirect URL registered with the application; used by the
    # one-time consent flow (expenses-consent). Production Enable Banking requires
    # an HTTPS, publicly-resolvable URL (localhost/http are rejected). This static
    # GitHub Pages page just displays the ?code= for you to copy back; it serves and
    # stores nothing. Must match a redirect URL whitelisted in the EB application.
    eb_redirect_url: str = "https://leobaro.github.io/expenses-to-spreadsheet/callback.html"
    # Requested consent lifetime (access.valid_until) in days. PSD2 allows up to ~180,
    # but each bank caps it (Revolut ~90). If `authorize` is rejected, lower this. The
    # longer it is, the less often you re-run the interactive consent flow.
    eb_consent_valid_days: int = Field(default=90, ge=1, le=180)

    # --- Polling ---
    poll_interval_seconds: int = Field(default=900, ge=30)
    poll_lookback_days: int = Field(default=7, ge=1)
    # Expected account currency; mismatches are surfaced, not silently accepted.
    expected_currency: str = "EUR"

    # --- Google Sheets ---
    google_credentials_path: Path | None = None
    # The current-year spreadsheet id (from the sheet URL). Not a secret.
    google_spreadsheet_id: str = ""
    support_sheet_name: str = "Support"
    ignore_sheet_name: str = "Ignore"

    # --- State (idempotency) ---
    # Local runtime state file for processed transaction ids (FR-13). Must live on a
    # durable volume that survives restarts. Year-keying is a TR-0 concern (DD-4).
    state_file_path: Path = Path("state/processed_transactions.log")
    # Telegram prompts awaiting an answer (FR-16), so a restart can remove the stale
    # ones. Keep it on the same durable volume as the state file.
    pending_prompts_file_path: Path = Path("state/pending_prompts.json")

    # --- HTTP server (TR-0) ---
    # The FastAPI app exposes only a health endpoint; the real work runs on the
    # internal asyncio scheduler. Bind to loopback by default (single container).
    server_host: str = "127.0.0.1"
    server_port: int = Field(default=8000, ge=1, le=65535)

    # --- Telegram ---
    telegram_bot_token: str = ""
    # The single user's chat id (notifications target it). Discover it by sending
    # /start to the bot while `expenses-telegram run` is polling.
    telegram_chat_id: int | None = None

    @field_validator("telegram_chat_id", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        # An empty/whitespace env var (e.g. EXPENSES_TELEGRAM_CHAT_ID=) means "unset".
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    def private_key(self) -> str:
        if self.eb_private_key_path is None:
            raise ValueError("EXPENSES_EB_PRIVATE_KEY_PATH is not configured")
        return Path(self.eb_private_key_path).read_text()
