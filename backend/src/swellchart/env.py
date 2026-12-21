"""Runtime configuration from environment variables.

Secrets live in each platform's own store (Railway variables in production, `.env` locally).
Owner-editable analysis settings are not here: they live in the `settings` table, see
`swellchart.settings`.
"""

from functools import lru_cache
from uuid import UUID

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Postgres connection string (Supabase pooler in production, the CLI's database locally).
    database_url: SecretStr | None = None

    # Supabase project URL, used to fetch the JWT signing keys (JWKS) that verify sign-in tokens.
    supabase_url: str | None = None
    # Legacy HS256 secret. Only needed where tokens are still signed with it, such as an older
    # local Supabase CLI setup. Asymmetric keys from the JWKS endpoint are preferred.
    supabase_jwt_secret: SecretStr | None = None
    supabase_service_role_key: SecretStr | None = None

    # The only Supabase user id the API accepts (spec: API).
    owner_user_id: UUID | None = None
    # Require a TOTP-verified session (JWT claim aal = aal2).
    require_mfa: bool = True

    # Origins allowed to call the API from a browser (the Vercel app and local Vite).
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    databento_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    # Dead-man's-switch URL the worker pings every minute (for example Healthchecks.io).
    healthcheck_ping_url: str | None = None


@lru_cache
def get_env() -> Env:
    return Env()
