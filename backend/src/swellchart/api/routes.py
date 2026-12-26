"""REST endpoints (spec: UI, alerts and API).

Members, settings and data endpoints; each module's own endpoints are in its own router.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, ValidationError

from swellchart.api.auth import AdminDep, SignedInDep, UserDep
from swellchart.api.watchlist import REQUIRED_WATCHED, setting_value
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import (
    AnalysisSettingsStore,
    UserSettingsStore,
    get_analysis_settings_store,
    get_member_store,
    get_user_settings_store,
)
from swellchart.env import get_env
from swellchart.settings import AnalysisSettings, UserSettings, merge_overrides
from swellchart.users import (
    AuthAdmin,
    Member,
    MemberStore,
    Role,
    SupabaseAuthAdmin,
    UserError,
    invite,
    remove,
    reset_sign_in,
)

router = APIRouter()

AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]
UserStoreDep = Annotated[UserSettingsStore, Depends(get_user_settings_store)]
MembersDep = Annotated[MemberStore, Depends(get_member_store)]


def get_auth_admin() -> Iterator[AuthAdmin]:
    try:
        auth_admin = SupabaseAuthAdmin(get_env())
    except UserError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    try:
        yield auth_admin
    finally:
        auth_admin.close()


AuthAdminDep = Annotated[AuthAdmin, Depends(get_auth_admin)]


def _apply[S: (AnalysisSettings, UserSettings)](
    model: type[S], stored: dict[str, Any], changes: dict[str, Any]
) -> S:
    try:
        return model.from_overrides(merge_overrides(stored, changes))
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            exc.errors(include_url=False, include_context=False, include_input=False),
        ) from exc


def _named_watched(changes: dict[str, Any]) -> list[str]:
    """The settings among `changes` that must name a watched instrument."""
    return [
        path
        for path in REQUIRED_WATCHED
        if isinstance(changes.get(path.split(".")[0]), dict)
        and path.split(".")[1] in changes[path.split(".")[0]]
    ]


def _require_watched(settings: AnalysisSettings, named: list[str], watched: set[str]) -> None:
    """The plan instrument and the BTC wave series must be watched instruments: an unwatched one
    could not be followed, and /admin/instruments would refuse to unwatch what names it."""
    issues = [
        {
            "type": "value_error",
            "loc": path.split("."),
            "msg": f"Not a watched instrument: {setting_value(settings, path)}",
        }
        for path in named
        if setting_value(settings, path) not in watched
    ]
    if issues:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, issues)


# The signed-in user ---------------------------------------------------------------------------


class MemberOut(BaseModel):
    user_id: UUID
    email: str | None
    display_name: str | None
    role: Role
    must_change_password: bool

    @classmethod
    def of(cls, member: Member) -> MemberOut:
        return cls(
            user_id=member.user_id,
            email=member.email,
            display_name=member.display_name,
            role=member.role,
            must_change_password=member.must_change_password,
        )


class MeOut(MemberOut):
    """The signed-in member's own account. An admin's list of members does not carry the date."""

    member_since: datetime | None


@router.get("/me", tags=["users"])
def read_me(member: SignedInDep) -> MeOut:
    return MeOut(**MemberOut.of(member).model_dump(), member_since=member.member_since)


@router.post("/me/password-changed", status_code=status.HTTP_204_NO_CONTENT, tags=["users"])
def password_changed(member: SignedInDep, members: MembersDep) -> None:
    """Called by the web app right after the user replaced their one-time password. Checks that the
    password really changed: a client cannot skip the step by calling this alone."""
    if not members.password_changed(member.user_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose a new password first")


# Settings ---------------------------------------------------------------------------------------


@router.get("/settings", tags=["settings"])
def read_settings(member: UserDep, store: UserStoreDep) -> UserSettings:
    """The signed-in user's own settings: risk, plan filters, fees, alerts, display."""
    return UserSettings.from_overrides(store.load_overrides(member.user_id))


@router.get("/settings/defaults", tags=["settings"])
def read_settings_defaults(_: UserDep) -> UserSettings:
    """The code's defaults. A client shows them and resets a field by PUTting the default back:
    a saved value equal to its default is not stored, so the field follows the code again."""
    return UserSettings()


@router.put("/settings", tags=["settings"])
def update_settings(
    member: UserDep, store: UserStoreDep, changes: Annotated[dict[str, Any], Body()]
) -> UserSettings:
    """Apply a partial change, for example {"risk": {"max_leverage": 5}}.

    Only values that differ from the defaults are stored, so a default the user never changed
    follows the code when it is retuned.
    """
    saved: list[UserSettings] = []

    def change(stored: dict[str, Any]) -> dict[str, Any]:
        settings = _apply(UserSettings, stored, changes)
        saved.append(settings)
        return settings.model_dump(mode="json", exclude_defaults=True)

    store.change_overrides(member.user_id, change)
    return saved[0]


@router.get("/analysis-settings", tags=["settings"])
def read_analysis_settings(_: UserDep, store: AnalysisStoreDep) -> AnalysisSettings:
    """The shared engine settings. Every member can read them; only an admin changes them."""
    return AnalysisSettings.from_overrides(store.load_overrides())


@router.get("/analysis-settings/defaults", tags=["settings"])
def read_analysis_settings_defaults(_: UserDep) -> AnalysisSettings:
    return AnalysisSettings()


@router.put("/analysis-settings", tags=["settings"])
def update_analysis_settings(
    _: AdminDep,
    store: AnalysisStoreDep,
    reader: Annotated[MarketReader, Depends(get_market_reader)],
    changes: Annotated[dict[str, Any], Body()],
) -> AnalysisSettings:
    named = _named_watched(changes)
    # Read before the settings are locked: no second connection is taken under the lock.
    watched = {i.key for i in reader.instruments() if i.watched} if named else set()
    saved: list[AnalysisSettings] = []

    def change(stored: dict[str, Any]) -> dict[str, Any]:
        settings = _apply(AnalysisSettings, stored, changes)
        _require_watched(settings, named, watched)
        saved.append(settings)
        return settings.model_dump(mode="json", exclude_defaults=True)

    store.change_overrides(change)
    return saved[0]


# Members (admin) --------------------------------------------------------------------------------


class InviteIn(BaseModel):
    email: EmailStr
    role: Role = "trader"
    display_name: str | None = None


class InviteOut(MemberOut):
    # Shown once; pass it on privately. The user must replace it at first sign-in.
    temporary_password: str


@router.get("/admin/users", tags=["users"])
def list_users(_: AdminDep, members: MembersDep) -> list[MemberOut]:
    return [MemberOut.of(m) for m in members.list()]


@router.post("/admin/users", status_code=status.HTTP_201_CREATED, tags=["users"])
def invite_user(
    _: AdminDep, body: InviteIn, members: MembersDep, auth_admin: AuthAdminDep
) -> InviteOut:
    try:
        invitation = invite(body.email, body.role, body.display_name, auth_admin, members)
    except UserError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return InviteOut(
        **MemberOut.of(invitation.member).model_dump(),
        temporary_password=invitation.temporary_password,
    )


class ResetOut(BaseModel):
    # Shown once, like an invitation's.
    temporary_password: str


@router.post("/admin/users/{user_id}/reset", tags=["users"])
def reset_user_sign_in(
    admin: AdminDep, user_id: UUID, members: MembersDep, auth_admin: AuthAdminDep
) -> ResetOut:
    """For a member who lost their password or authenticator: a new one-time password, every
    session signed out and TOTP removed. Their data stays. Not for admins (see users.py)."""
    try:
        password = reset_sign_in(user_id, admin.user_id, auth_admin, members)
    except UserError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return ResetOut(temporary_password=password)


@router.delete("/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["users"])
def remove_user(
    admin: AdminDep, user_id: UUID, members: MembersDep, auth_admin: AuthAdminDep
) -> None:
    """Removes the account and, by cascade, every personal row it owns. Not for admins."""
    try:
        remove(user_id, admin.user_id, auth_admin, members)
    except UserError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
