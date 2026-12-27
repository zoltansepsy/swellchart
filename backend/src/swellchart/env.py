"""Runtime configuration from environment variables.

Secrets live in each platform's own store (Railway variables in production, `.env` locally).
Settings users change in the app are not here: they live in the `analysis_settings` (shared) and
`user_settings` (personal) tables, see `swellchart.settings`.
"""

import logging
from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    # The repository root's .env when run from backend/, or a .env in the working directory.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    # Postgres connection string (Supabase pooler in production, the CLI's database locally).
    database_url: SecretStr | None = None

    # Supabase project URL, used to fetch the JWT signing keys (JWKS) that verify sign-in tokens.
    supabase_url: str | None = None
    # The `iss` claim Supabase puts in its tokens. Defaults to SUPABASE_URL + /auth/v1; set it when
    # the API reaches Supabase at another address than the browser does (Docker Compose).
    supabase_jwt_issuer: str | None = None
    # Legacy HS256 secret. Only needed where tokens are still signed with it, such as an older
    # local Supabase CLI setup. Asymmetric keys from the JWKS endpoint are preferred.
    supabase_jwt_secret: SecretStr | None = None
    supabase_service_role_key: SecretStr | None = None

    # Require a TOTP-verified session (JWT claim aal = aal2).
    require_mfa: bool = True

    # Origins allowed to call the API from a browser (the Vercel app and local Vite).
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    databento_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    # One bot for every user; each user's chat id is stored with their account once linked.
    # The worker only: the API never calls Telegram.
    telegram_bot_token: SecretStr | None = None
    # The web app's origin, for the links in alerts (https://app.example.com). The worker only.
    web_app_url: str | None = None

    # Bybit account sync (M9, `swellchart.account`). The API seals members' keys with this; only
    # the worker can open them, with the private half in `WorkerSecrets`. Unset or empty: no key
    # can be taken. The pair comes from `swellchart-admin bybit keygen`.
    bybit_key_seal_public_key: str | None = None
    # API only: the worker's static outbound addresses (a JSON list), for members' IP binding.
    worker_outbound_ips: list[str] = Field(default_factory=list)

    # The one switch of the Tree News connection (`swellchart.news.tree`). The worker only.
    tree_news_enabled: bool = False

    # Dead-man's-switch URL the worker pings every minute (for example Healthchecks.io).
    healthcheck_ping_url: str | None = None

    # Binance REST base for market data when api.binance.com refuses this host's region (HTTP 451),
    # for example https://data-api.binance.vision. Unset or empty: ccxt's default.
    binance_api_url: str | None = None

    # Sent to www.bls.gov only, in the User-Agent: they ask automated clients for a contact. Unset:
    # requests carry none. The worker and the command line only.
    calendar_contact_email: str | None = None

    # The backtest service's size, infrastructure rather than analysis settings: chunks run at
    # once (also capped by the CPUs), and the memory one chunk's process may use before it fails.
    backtest_workers: int = Field(default=4, ge=1, le=32)
    backtest_chunk_max_rss_mb: int = Field(default=1536, ge=256)

    @field_validator("tree_news_enabled", mode="before")
    @classmethod
    def _unreadable_is_off(cls, value: object) -> bool:
        """A slip in this switch must not stop the worker and its market data."""
        text = str(value).strip().lower()
        if text in ("1", "true", "yes", "on", "t", "y"):
            return True
        if text not in ("0", "false", "no", "off", "f", "n", ""):
            logging.getLogger("swellchart.worker").warning(
                "TREE_NEWS_ENABLED is neither true nor false: Tree News is off"
            )
        return False

    @property
    def jwt_issuer(self) -> str | None:
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer
        return f"{self.supabase_url.rstrip('/')}/auth/v1" if self.supabase_url else None


class WorkerSecrets(BaseSettings):
    """What only the worker may load, apart from `Env` so that no other process ever holds it."""

    model_config = Env.model_config

    # Opens members' Bybit keys. Unset or empty: account sync is off.
    bybit_key_seal_private_key: SecretStr | None = None

    # Tree News's free key, sent as `login <key>`. Unset or empty: no login is sent.
    tree_news_api_key: SecretStr | None = None


class RelaySecrets(BaseSettings):
    """The tunnel to a relay with a fixed address, for the account sync (`account.relay`). The
    worker only; also `swellchart-admin bybit relay-check`. All text: a wrong value is reported by
    name there, not quoted by pydantic."""

    model_config = Env.model_config

    bybit_relay_address: str | None = None
    bybit_relay_port: str | None = None  # default 22
    bybit_relay_user: str | None = None  # default swellchart-relay
    bybit_relay_host_key: str | None = None  # "ssh-ed25519 AAAA…"
    bybit_relay_private_key: SecretStr | None = None  # the OpenSSH file, or its base64 in one line


@lru_cache
def get_env() -> Env:
    return Env()
