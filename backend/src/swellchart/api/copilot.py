"""POST /copilot/chat and the caller's conversations (spec: AI copilot; API).

Conversations are personal: every store call passes the caller's user id, and another user's
conversation answers 404 exactly as an unknown id does. A reply is one JSON body, sent once the
number check has run: nothing unchecked is ever streamed.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from swellchart.api.analysis import (
    AnalysisStoreDep,
    GapReaderDep,
    MarketReaderDep,
    NestReaderDep,
    ScenarioStoreDep,
)
from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep, StatsCacheDep
from swellchart.api.plans import PlanStoreDep, UserStoreDep
from swellchart.api.sizing import PerpReaderDep, get_perp_facts
from swellchart.copilot.agent import HISTORY_TURNS, Copilot, TurnInput, TurnResult
from swellchart.copilot.model import (
    AnthropicChatModel,
    ChatModel,
    ModelUnavailableError,
    Usage,
)
from swellchart.copilot.prompt import Topic, TurnContext
from swellchart.copilot.store import (
    Conversation,
    ConversationGoneError,
    ConversationStore,
    NewTurn,
    StoredMessage,
    get_conversation_store,
)
from swellchart.copilot.tools import CopilotData, ToolBox, ToolContext
from swellchart.domain import Timeframe
from swellchart.env import Env, get_env
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP
from swellchart.settings import AnalysisSettings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/copilot", tags=["copilot"])

TITLE_CHARS = 80
MAX_ID = 2**63 - 1  # a Postgres bigint
CITATION = re.compile(r"\[(scenario|gap|plan) ([A-Za-z0-9@._:-]{1,100})\]")

ConversationStoreDep = Annotated[ConversationStore, Depends(get_conversation_store)]
EnvDep = Annotated[Env, Depends(get_env)]


@lru_cache(maxsize=1)
def _anthropic_model(key: SecretStr) -> AnthropicChatModel:  # one client per process
    return AnthropicChatModel(key)


def get_chat_model(env: EnvDep) -> ChatModel:
    key = env.anthropic_api_key
    if key is None or not key.get_secret_value().strip():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The copilot is not configured on this server."
        )
    return _anthropic_model(key)


ChatModelDep = Annotated[ChatModel, Depends(get_chat_model)]


def get_copilot_data(
    market: MarketReaderDep,
    scenarios: ScenarioStoreDep,
    nest: NestReaderDep,
    gaps: GapReaderDep,
    analysis: AnalysisStoreDep,
    users: UserStoreDep,
    plans: PlanStoreDep,
    perp: PerpReaderDep,
    stats: StatsCacheDep,
    now: NowDep,
) -> CopilotData:
    return CopilotData(
        market,
        scenarios,
        nest,
        gaps,
        analysis,
        users,
        plans,
        lambda: get_perp_facts(perp),
        stats,
        now,
    )


CopilotDataDep = Annotated[CopilotData, Depends(get_copilot_data)]


# Models -------------------------------------------------------------------------------------------


class TopicIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["scenario", "gap", "plan"]
    id: str = Field(pattern=r"^[A-Za-z0-9@._:-]{1,100}$")


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    conversation_id: int | None = Field(default=None, ge=1, le=MAX_ID)
    message: str = Field(min_length=1, max_length=4000)
    topic: TopicIn | None = None
    instrument: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,32}@[a-z0-9-]{1,32}$")
    timeframe: Timeframe | None = None

    @field_validator("message")
    @classmethod
    def _no_nul(cls, value: str) -> str:
        if "\x00" in value:  # Postgres cannot store it
            raise ValueError("must not contain a NUL character")
        return value


class NumberCheckOut(BaseModel):
    status: Literal["passed", "regenerated", "stripped", "skipped"]
    removed: list[str]
    note: str | None


class ToolCallOut(BaseModel):
    name: str
    input: dict[str, Any]
    ok: bool


class CitationOut(BaseModel):
    kind: Literal["scenario", "gap", "plan"]
    id: str


class MessageOut(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    status: Literal["answered", "refused", "incomplete"] | None = None
    number_check: NumberCheckOut | None = None
    topic: TopicIn | None = None
    tool_calls: list[ToolCallOut] = []
    citations: list[CitationOut] = []  # the [scenario X], [gap N], [plan N] of `content`


class UsageOut(BaseModel):
    used: int
    limit: int
    remaining: int
    resets_at: datetime  # the next 00:00 UTC


class ConversationOut(BaseModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class ChatOut(BaseModel):
    conversation: ConversationOut
    user_message: MessageOut
    reply: MessageOut
    usage: UsageOut


class ConversationListOut(BaseModel):
    conversations: list[ConversationOut]


class ConversationDetailOut(BaseModel):
    conversation: ConversationOut
    messages: list[MessageOut]  # oldest first
    has_more: bool


def _conversation_out(c: Conversation) -> ConversationOut:
    return ConversationOut(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at)


def _message_out(m: StoredMessage) -> MessageOut:
    cited = dict.fromkeys(CITATION.findall(m.content)) if m.role == "assistant" else {}
    return MessageOut.model_validate(
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "created_at": m.created_at,
            "status": m.status,
            "number_check": m.number_check,
            "topic": m.topic,
            "tool_calls": m.tool_calls,
            "citations": [{"kind": kind, "id": id_} for kind, id_ in cited],
        }
    )


def _next_reset(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(UTC).date() + timedelta(days=1), clock_time(0), UTC)


def _usage(used: int, limit: int, now: datetime) -> UsageOut:
    return UsageOut(
        used=used, limit=limit, remaining=max(limit - used, 0), resets_at=_next_reset(now)
    )


def _cap_reached(limit: int, now: datetime) -> HTTPException:
    reset = _next_reset(now)
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        {
            "code": "daily_cap",
            "message": f"You have used today's {limit} copilot messages. The count resets at "
            "00:00 UTC.",
            "limit": limit,
            "resets_at": reset.isoformat().replace("+00:00", "Z"),
        },
        headers={"Retry-After": str(math.ceil((reset - now).total_seconds()))},
    )


def _settings(analysis: AnalysisStoreDep) -> AnalysisSettings:
    return AnalysisSettings.from_overrides(analysis.load_overrides())


def _title(message: str) -> str:
    text = " ".join(message.split())
    if len(text) <= TITLE_CHARS:
        return text
    cut = text[:TITLE_CHARS]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut) + "…"


def _tool_calls(result: TurnResult) -> list[dict[str, Any]]:
    """What is stored: the model's arguments, unless they are not an object Postgres can hold."""
    out: list[dict[str, Any]] = []
    for call in result.tool_calls:
        args = call.input if isinstance(call.input, dict) else {}
        if "\\u0000" in json.dumps(args):
            args = {}
        out.append({"name": call.name, "input": args, "ok": call.ok})
    return out


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")


def _log(user_id: UUID, conversation_id: int, result: TurnResult, started: float) -> None:
    """Names and counts only: never the question, the answer or what the tools returned."""
    u = result.usage
    logger.info(
        "copilot turn user=%s conversation=%s model=%s status=%s check=%s calls=%d tools=%s "
        "input=%d output=%d cache_read=%d cache_write=%d ms=%d",
        user_id,
        conversation_id,
        result.model,
        result.status,
        result.number_check.status,
        result.calls,
        ",".join(c.name for c in result.tool_calls),
        u.input_tokens,
        u.output_tokens,
        u.cache_read_tokens,
        u.cache_write_tokens,
        (time.monotonic() - started) * 1000,
    )


# Routes -------------------------------------------------------------------------------------------


@router.post("/chat")
def chat(
    member: UserDep,
    body: ChatIn,
    store: ConversationStoreDep,
    analysis: AnalysisStoreDep,
    model: ChatModelDep,
    data: CopilotDataDep,
    now: NowDep,
) -> ChatOut:
    """Ask the copilot. It answers from the app's own analysis in the caller's scope; every
    price, ratio and percentage is checked against what its tools returned. Each accepted message
    counts against the caller's daily cap (429 `daily_cap` when used up). A turn can take a few
    minutes."""
    started = time.monotonic()
    user_id = member.user_id
    settings = _settings(analysis)
    history: list[StoredMessage] = []
    if body.conversation_id is not None:
        if store.get_conversation(user_id, body.conversation_id) is None:
            raise _not_found()
        history, _ = store.messages(user_id, body.conversation_id, HISTORY_TURNS * 2)
    day = now.astimezone(UTC).date()
    limit = settings.copilot.max_messages_per_user_per_day
    used = store.reserve(user_id, day, limit)
    if used is None:
        raise _cap_reached(limit, now)
    topic = Topic(body.topic.kind, body.topic.id) if body.topic else None
    try:
        context = TurnContext(
            now,
            settings.waves.instruments,
            [i.key for i in data.market.instruments() if i.watched],
            BYBIT_BTCUSDT_PERP.key,
            body.instrument,
            body.timeframe,
            topic,
        )
        toolbox = ToolBox(ToolContext(member, data, settings))
        result = Copilot(model, toolbox, settings.copilot).run_turn(
            TurnInput(body.message, [(m.role, m.content) for m in history], context)
        )
    except ModelUnavailableError as exc:
        store.release(user_id, day, exc.usage)
        logger.warning("copilot turn failed user=%s status=%d", user_id, exc.status_code)
        raise HTTPException(exc.status_code, exc.message) from exc
    except Exception:
        store.release(user_id, day, Usage())
        raise
    try:
        saved = store.save_turn(
            user_id,
            NewTurn(
                conversation_id=body.conversation_id,
                title=_title(body.message),
                question=body.message,
                topic=body.topic.model_dump() if body.topic else None,
                reply=result.text,
                status=result.status,
                number_check={
                    "status": result.number_check.status,
                    "removed": list(result.number_check.removed),
                    "note": result.number_check.note,
                },
                tool_calls=_tool_calls(result),
                model=result.model,
                usage=result.usage,
                day=day,
            ),
        )
    except ConversationGoneError as exc:
        raise _not_found() from exc  # the model was used, so the message still counts
    _log(user_id, saved.conversation.id, result, started)
    return ChatOut(
        conversation=_conversation_out(saved.conversation),
        user_message=_message_out(saved.user_message),
        reply=_message_out(saved.reply),
        usage=_usage(used, limit, now),
    )


ConversationId = Annotated[int, Path(ge=1, le=MAX_ID)]


@router.get("/conversations")
def list_conversations(
    member: UserDep,
    store: ConversationStoreDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ConversationListOut:
    """The caller's conversations, most recently updated first."""
    found = store.list_conversations(member.user_id, limit)
    return ConversationListOut(conversations=[_conversation_out(c) for c in found])


@router.get("/conversations/{conversation_id}")
def get_conversation(
    member: UserDep,
    store: ConversationStoreDep,
    conversation_id: ConversationId,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> ConversationDetailOut:
    """One conversation with its newest `limit` messages, oldest first."""
    found = store.get_conversation(member.user_id, conversation_id)
    if found is None:
        raise _not_found()
    messages, more = store.messages(member.user_id, conversation_id, limit)
    return ConversationDetailOut(
        conversation=_conversation_out(found),
        messages=[_message_out(m) for m in messages],
        has_more=more,
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    member: UserDep, store: ConversationStoreDep, conversation_id: ConversationId
) -> None:
    """Delete a conversation. The day's message count stays."""
    if not store.delete_conversation(member.user_id, conversation_id):
        raise _not_found()


@router.get("/usage")
def usage(
    member: UserDep, store: ConversationStoreDep, analysis: AnalysisStoreDep, now: NowDep
) -> UsageOut:
    """The caller's copilot messages today (UTC) and the daily cap."""
    limit = _settings(analysis).copilot.max_messages_per_user_per_day
    used = store.used(member.user_id, now.astimezone(UTC).date())
    return _usage(used, limit, now)
