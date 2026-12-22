"""REST endpoints (spec: UI, alerts and API).

Every endpoint the spec lists is declared here so the API surface is visible from day one.
Endpoints whose module is not built yet answer 501 and name the milestone that delivers them.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any, NoReturn
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, ValidationError

from swellchart.api.auth import AdminDep, SignedInDep, UserDep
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


def _not_built(milestone: str) -> NoReturn:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, f"Not built yet: arrives in {milestone}")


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


# The data settings that name an instrument members must be able to follow.
_WATCHED_SETTINGS = ("plan_instrument", "wave_series_btc")


def _require_watched(
    settings: AnalysisSettings, changes: dict[str, Any], reader: MarketReader
) -> None:
    """The plan instrument and the BTC wave series must be watched instruments: an unwatched one
    could not be followed, and /admin/instruments would refuse to unwatch what names it."""
    data_changes = changes.get("data")
    named = [
        name
        for name in _WATCHED_SETTINGS
        if isinstance(data_changes, dict) and name in data_changes
    ]
    if not named:
        return
    watched = {i.key for i in reader.instruments() if i.watched}
    issues = [
        {
            "type": "value_error",
            "loc": ["data", name],
            "msg": f"Not a watched instrument: {getattr(settings.data, name)}",
        }
        for name in named
        if getattr(settings.data, name) not in watched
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


@router.get("/me", tags=["users"])
def read_me(member: SignedInDep) -> MemberOut:
    return MemberOut.of(member)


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
    settings = _apply(UserSettings, store.load_overrides(member.user_id), changes)
    store.save_overrides(member.user_id, settings.model_dump(mode="json", exclude_defaults=True))
    return settings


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
    settings = _apply(AnalysisSettings, store.load_overrides(), changes)
    _require_watched(settings, changes, reader)
    store.save_overrides(settings.model_dump(mode="json", exclude_defaults=True))
    return settings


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


# Not built yet ----------------------------------------------------------------------------------


@router.get("/gaps", tags=["gaps"])
def list_gaps(_: UserDep) -> None:
    _not_built("M2 Gaps")


@router.get("/gaps/stats", tags=["gaps"])
def gap_stats(_: UserDep) -> None:
    _not_built("M2 Gaps")


@router.get("/gaps/reconciliation", tags=["gaps"])
def gap_reconciliation(_: UserDep) -> None:
    _not_built("M2 Gaps")


@router.get("/scenarios", tags=["scenarios"])
def list_scenarios(_: UserDep) -> None:
    _not_built("M4 Wave engine v1")


@router.get("/scenarios/{scenario_id}", tags=["scenarios"])
def get_scenario(_: UserDep, scenario_id: str) -> None:
    _not_built("M4 Wave engine v1")


@router.get("/analysis/summary", tags=["scenarios"])
def analysis_summary(_: UserDep) -> None:
    _not_built("M5 Wave engine v2")


@router.get("/plans", tags=["plans"])
def list_plans(_: UserDep) -> None:
    _not_built("M6 Plans and alerts")


@router.post("/plans/{plan_id}/dismiss", tags=["plans"])
def dismiss_plan(_: UserDep, plan_id: str) -> None:
    _not_built("M6 Plans and alerts")


@router.post("/plans/{plan_id}/journal", tags=["plans"])
def journal_plan(_: UserDep, plan_id: str) -> None:
    _not_built("M6 Plans and alerts")


@router.post("/copilot/chat", tags=["copilot"])
def copilot_chat(_: UserDep) -> None:
    _not_built("M8 Copilot")


@router.post("/backtests", tags=["backtests"])
def start_backtest(_: UserDep) -> None:
    _not_built("M7 Backtester")


@router.get("/backtests/{backtest_id}", tags=["backtests"])
def get_backtest(_: UserDep, backtest_id: str) -> None:
    _not_built("M7 Backtester")
