"""Authentication and roles (spec: API; Users and access).

The web app signs in through Supabase Auth (email, password and TOTP; sign-ups disabled) and sends
the session's access token as a bearer token. The API verifies the token, requires a TOTP-verified
session unless REQUIRE_MFA is off, and accepts only members: users an admin has invited.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.types import Options

from swellchart.db import get_member_store
from swellchart.env import Env, get_env
from swellchart.users import Member, MemberStore

ASYMMETRIC_ALGORITHMS = ["ES256", "RS256", "EdDSA"]
AUDIENCE = "authenticated"

_bearer = HTTPBearer(auto_error=False)


@lru_cache
def _jwks_client(supabase_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json")


def decode_token(token: str, env: Env) -> dict[str, Any]:
    """Verify a Supabase access token and return its claims. Raises jwt.InvalidTokenError."""
    alg = jwt.get_unverified_header(token).get("alg")
    issuer = env.jwt_issuer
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


def _current_member(
    credentials: HTTPAuthorizationCredentials | None, env: Env, members: MemberStore
) -> Member:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Sign in required",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized
    try:
        claims = decode_token(credentials.credentials, env)
        user_id = UUID(str(claims["sub"]))
        session_id = UUID(str(claims["session_id"]))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise unauthorized from exc
    if env.require_mfa and claims.get("aal") != "aal2":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "TOTP verification required")
    member = members.get(user_id)
    if member is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has no access to Swellchart")
    # A signed token outlives its session: after a reset or sign-out it stays valid until it
    # expires, so the session itself must still exist.
    if not members.session_active(user_id, session_id):
        raise unauthorized
    return member


def require_signed_in(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    env: Annotated[Env, Depends(get_env)],
    members: Annotated[MemberStore, Depends(get_member_store)],
) -> Member:
    """Any member, including one who still has to replace their one-time password."""
    return _current_member(credentials, env, members)


def require_user(member: Annotated[Member, Depends(require_signed_in)]) -> Member:
    """A member who has set their own password: what every endpoint but /me requires."""
    if member.must_change_password:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Set a new password first")
    return member


def require_admin(member: Annotated[Member, Depends(require_user)]) -> Member:
    if not member.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    return member


SignedInDep = Annotated[Member, Depends(require_signed_in)]
UserDep = Annotated[Member, Depends(require_user)]
AdminDep = Annotated[Member, Depends(require_admin)]
