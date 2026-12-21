"""Owner-only authentication (spec: API).

The web app signs in through Supabase Auth (email, password and TOTP; sign-ups disabled) and sends
the session's access token as a bearer token. The API verifies the token and accepts only the
owner's user id, with a TOTP-verified session unless REQUIRE_MFA is off.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.types import Options

from swellchart.env import Env, get_env

ASYMMETRIC_ALGORITHMS = ["ES256", "RS256", "EdDSA"]
AUDIENCE = "authenticated"

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class Owner:
    user_id: UUID


@lru_cache
def _jwks_client(supabase_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json")


def decode_token(token: str, env: Env) -> dict[str, Any]:
    """Verify a Supabase access token and return its claims. Raises jwt.InvalidTokenError."""
    alg = jwt.get_unverified_header(token).get("alg")
    issuer = f"{env.supabase_url.rstrip('/')}/auth/v1" if env.supabase_url else None
    options: Options = {"require": ["exp", "sub", "aud"], "verify_iss": issuer is not None}
    # The algorithm list is fixed per key type, so a token cannot pick how it is verified.
    if alg == "HS256":
        if env.supabase_jwt_secret is None:
            raise jwt.InvalidTokenError("HS256 tokens are not accepted: no JWT secret configured")
        claims: dict[str, Any] = jwt.decode(
            token,
            env.supabase_jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=issuer,
            options=options,
        )
        return claims
    if alg in ASYMMETRIC_ALGORITHMS:
        if env.supabase_url is None:
            raise jwt.InvalidTokenError("SUPABASE_URL is not configured")
        key = _jwks_client(env.supabase_url).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=ASYMMETRIC_ALGORITHMS,
            audience=AUDIENCE,
            issuer=issuer,
            options=options,
        )
        return claims
    raise jwt.InvalidTokenError(f"Unsupported algorithm: {alg}")


def require_owner(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    env: Annotated[Env, Depends(get_env)],
) -> Owner:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Sign in required",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized
    if env.owner_user_id is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "OWNER_USER_ID is not configured")
    try:
        claims = decode_token(credentials.credentials, env)
        user_id = UUID(str(claims["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise unauthorized from exc
    if user_id != env.owner_user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not the owner")
    if env.require_mfa and claims.get("aal") != "aal2":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "TOTP verification required")
    return Owner(user_id=user_id)


OwnerDep = Annotated[Owner, Depends(require_owner)]
