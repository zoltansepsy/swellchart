"""/copilot/chat, the conversation endpoints and the daily cap."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr

from swellchart.api import copilot as copilot_api
from swellchart.api.copilot import ChatSlots, get_chat_model, get_chat_slots, get_copilot_data
from swellchart.api.gaps import get_now
from swellchart.copilot.model import ModelUnavailableError, Usage
from swellchart.copilot.store import (
    MemoryConversationStore,
    NewTurn,
    get_conversation_store,
)
from swellchart.domain import TurnStatus
from swellchart.env import Env
from tests.conftest import ADMIN_ID, TRADER_ID, Headers, MemoryAnalysisSettingsStore
from tests.copilot_fakes import NOW, FakeModel, Reply, copilot_world, text_reply, tool_reply

ANSWER = (
    "The leading count [scenario btc-1d-000001] and the alternative "
    "[scenario btc-1d-000002] [scenario btc-1d-000001], near [gap 4512] and [plan 1]."
)


class Ticking:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def store(client: TestClient) -> MemoryConversationStore:
    store = MemoryConversationStore(Ticking())
    app = cast(FastAPI, client.app)
    world = copilot_world()
    app.dependency_overrides[get_conversation_store] = lambda: store
    app.dependency_overrides[get_copilot_data] = lambda: world.data
    app.dependency_overrides[get_now] = lambda: NOW
    return store


def model(client: TestClient, replies: Sequence[Reply]) -> FakeModel:
    fake = FakeModel(replies)
    cast(FastAPI, client.app).dependency_overrides[get_chat_model] = lambda: fake
    return fake


def ask(client: TestClient, headers: Headers, message: str = "Why?", **body: Any) -> Any:
    return client.post("/copilot/chat", json={"message": message, **body}, headers=headers)


def test_every_route_needs_sign_in(client: TestClient, store: MemoryConversationStore) -> None:
    assert client.post("/copilot/chat", json={"message": "q"}).status_code == 401
    assert client.get("/copilot/conversations").status_code == 401
    assert client.get("/copilot/conversations/1").status_code == 401
    assert client.delete("/copilot/conversations/1").status_code == 401
    assert client.get("/copilot/usage").status_code == 401


@pytest.mark.parametrize("key", [None, "   "])
def test_without_a_key_nothing_is_counted(
    client: TestClient, store: MemoryConversationStore, trader: Headers, env: Env, key: str | None
) -> None:
    env.anthropic_api_key = None if key is None else SecretStr(key)
    response = ask(client, trader)
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]
    assert store.used(TRADER_ID, NOW.date()) == 0
    assert client.get("/health").status_code == 200
    assert client.get("/copilot/usage", headers=trader).status_code == 200


def test_a_conversation_from_start_to_delete(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [text_reply(ANSWER)])
    response = ask(client, trader, "  Why is the\n daily count first?  ")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation"]["title"] == "Why is the daily count first?"
    reply = body["reply"]
    assert reply["status"] == "answered"
    assert reply["number_check"] == {"status": "passed", "removed": [], "note": None}
    assert reply["citations"] == [
        {"kind": "scenario", "id": "btc-1d-000001"},
        {"kind": "scenario", "id": "btc-1d-000002"},
        {"kind": "gap", "id": "4512"},
        {"kind": "plan", "id": "1"},
    ]
    assert body["usage"] == {
        "used": 1,
        "limit": 100,
        "remaining": 99,
        "resets_at": (NOW + timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z"),
    }
    id_ = body["conversation"]["id"]
    listed = client.get("/copilot/conversations", headers=trader).json()["conversations"]
    assert [c["id"] for c in listed] == [id_]
    detail = client.get(f"/copilot/conversations/{id_}", headers=trader).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["has_more"] is False
    assert client.delete(f"/copilot/conversations/{id_}", headers=trader).status_code == 204
    assert client.get(f"/copilot/conversations/{id_}", headers=trader).status_code == 404
    assert client.delete(f"/copilot/conversations/{id_}", headers=trader).status_code == 404
    assert client.get("/copilot/usage", headers=trader).json()["used"] == 1


def test_continuing_replays_the_text(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [text_reply("First answer.")])
    first = ask(client, trader, "First?").json()
    fake = model(client, [text_reply("Second answer.")])
    second = ask(client, trader, "And?", conversation_id=first["conversation"]["id"]).json()
    assert second["conversation"]["id"] == first["conversation"]["id"]
    assert second["conversation"]["updated_at"] > first["conversation"]["updated_at"]
    messages = fake.requests[0].messages
    assert [m["content"][0]["text"] for m in messages[:2]] == ["First?", "First answer."]
    assert second["usage"]["used"] == 2


def test_the_tools_calls_are_stored(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    call: tuple[str, dict[str, Any]] = ("list_plans", {})
    model(client, [tool_reply(call), text_reply("Two plans.")])
    reply = ask(client, trader).json()["reply"]
    assert reply["tool_calls"] == [{"name": "list_plans", "input": {}, "ok": True}]
    assert store.usage[(TRADER_ID, NOW.date())][1] == Usage(20, 10)


def test_another_users_conversation_is_not_there(
    client: TestClient, store: MemoryConversationStore, trader: Headers, admin: Headers
) -> None:
    model(client, [text_reply("Mine.")])
    id_ = ask(client, trader).json()["conversation"]["id"]
    model(client, [])
    assert ask(client, admin, conversation_id=id_).status_code == 404
    assert store.used(ADMIN_ID, NOW.date()) == 0
    assert client.get(f"/copilot/conversations/{id_}", headers=admin).status_code == 404
    assert client.delete(f"/copilot/conversations/{id_}", headers=admin).status_code == 404
    assert client.get("/copilot/conversations", headers=admin).json() == {"conversations": []}
    assert client.get(f"/copilot/conversations/{id_}", headers=trader).status_code == 200


def test_the_daily_cap_is_per_user(
    client: TestClient,
    store: MemoryConversationStore,
    analysis_store: MemoryAnalysisSettingsStore,
    trader: Headers,
    admin: Headers,
) -> None:
    analysis_store.overrides = {"copilot": {"max_messages_per_user_per_day": 2}}
    model(client, [text_reply("a") for _ in range(4)])
    assert [ask(client, trader).status_code for _ in range(2)] == [200, 200]
    refused = ask(client, trader)
    assert refused.status_code == 429
    detail = refused.json()["detail"]
    assert detail["code"] == "daily_cap"
    assert detail["limit"] == 2
    assert detail["resets_at"].endswith("T00:00:00Z")
    assert 0 < int(refused.headers["Retry-After"]) <= 86_400
    assert ask(client, admin).status_code == 200
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_now] = lambda: NOW + timedelta(days=1)
    assert ask(client, trader).status_code == 200


def test_a_cap_of_zero_turns_the_copilot_off(
    client: TestClient,
    store: MemoryConversationStore,
    analysis_store: MemoryAnalysisSettingsStore,
    trader: Headers,
) -> None:
    analysis_store.overrides = {"copilot": {"max_messages_per_user_per_day": 0}}
    model(client, [])
    assert ask(client, trader).status_code == 429


def today(store: MemoryConversationStore) -> tuple[int, Usage]:
    return store.usage[(TRADER_ID, NOW.date())]


def test_a_failure_before_any_tokens_is_not_counted(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [ModelUnavailableError(503, "Model down.")])
    response = ask(client, trader)
    assert (response.status_code, response.json()["detail"]) == (503, "Model down.")
    assert today(store) == (0, Usage())
    assert store.list_conversations(TRADER_ID, 10) == []


@pytest.mark.parametrize(
    ("replies", "spent"),
    [
        ([tool_reply(("list_plans", {})), ModelUnavailableError(503, "down")], Usage(10, 5)),
        ([ModelUnavailableError(503, "down", Usage(7, 1))], Usage(7, 1)),
    ],
)
def test_a_failure_after_tokens_were_spent_counts(
    client: TestClient,
    store: MemoryConversationStore,
    trader: Headers,
    replies: list[Reply],
    spent: Usage,
) -> None:
    model(client, replies)
    assert ask(client, trader).status_code == 503
    assert today(store) == (1, spent)
    assert store.list_conversations(TRADER_ID, 10) == []


def test_an_unexpected_failure_before_any_tokens_is_not_counted(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [RuntimeError("boom")])
    with pytest.raises(RuntimeError):
        ask(client, trader)
    assert today(store) == (0, Usage())


def test_an_unexpected_failure_after_tokens_counts(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [tool_reply(("list_plans", {})), RuntimeError("boom")])
    with pytest.raises(RuntimeError):
        ask(client, trader)
    assert today(store) == (1, Usage(10, 5))


def test_a_turn_that_cannot_be_saved_records_its_tokens(
    client: TestClient,
    store: MemoryConversationStore,
    trader: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(store, "save_turn", fail)
    model(client, [text_reply("a")])
    with pytest.raises(RuntimeError):
        ask(client, trader)
    assert today(store) == (1, Usage(10, 5))


def test_a_conversation_deleted_during_the_turn(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [text_reply("a")])
    id_ = ask(client, trader).json()["conversation"]["id"]

    def delete_then_answer(_: object) -> Any:
        store.delete_conversation(TRADER_ID, id_)
        return text_reply("b")

    model(client, [delete_then_answer])
    assert ask(client, trader, conversation_id=id_).status_code == 404
    assert today(store) == (2, Usage(20, 10))


@pytest.mark.parametrize("message", ["\x1c", " \x1c\x1f ", "\u200b\u200b", "\x07"])
def test_a_message_without_text_is_refused(
    client: TestClient, store: MemoryConversationStore, trader: Headers, message: str
) -> None:
    fake = model(client, [])
    assert ask(client, trader, message).status_code == 422
    assert fake.requests == []
    assert store.used(TRADER_ID, NOW.date()) == 0


def test_older_messages_are_paged_with_before(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [text_reply("a"), text_reply("b"), text_reply("c")])
    id_ = ask(client, trader, "one").json()["conversation"]["id"]
    ask(client, trader, "two", conversation_id=id_)
    ask(client, trader, "three", conversation_id=id_)
    url = f"/copilot/conversations/{id_}"
    newest = client.get(url, params={"limit": 4}, headers=trader).json()
    assert [m["content"] for m in newest["messages"]] == ["two", "b", "three", "c"]
    assert newest["has_more"]
    before = newest["messages"][0]["id"]
    older = client.get(url, params={"limit": 4, "before": before}, headers=trader).json()
    assert [m["content"] for m in older["messages"]] == ["one", "a"]
    assert not older["has_more"]
    assert client.get(url, params={"before": 0}, headers=trader).status_code == 422


def test_two_chats_at_once_and_the_other_routes_still_answer(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    release = threading.Event()
    running = threading.Semaphore(0)

    def slow(_: object) -> Any:
        running.release()
        assert release.wait(10)
        return text_reply("done")

    model(client, [slow, slow, text_reply("after")])
    with ThreadPoolExecutor(2) as threads:
        held = [threads.submit(ask, client, trader) for _ in range(2)]
        try:
            assert running.acquire(timeout=10)
            assert running.acquire(timeout=10)
            third = ask(client, trader)
            assert third.status_code == 429
            assert third.json()["detail"]["code"] == "chat_in_progress"
            assert client.get("/health").status_code == 200
            assert client.get("/copilot/usage", headers=trader).json()["used"] == 2
        finally:
            release.set()
        assert [f.result().status_code for f in held] == [200, 200]
    assert ask(client, trader).status_code == 200


@pytest.mark.parametrize("failure", [ModelUnavailableError(503, "down"), RuntimeError("boom")])
def test_a_failed_chat_frees_its_slot(
    client: TestClient, store: MemoryConversationStore, trader: Headers, failure: Exception
) -> None:
    slots = ChatSlots(per_user=1)
    cast(FastAPI, client.app).dependency_overrides[get_chat_slots] = lambda: slots
    model(client, [failure])
    if isinstance(failure, ModelUnavailableError):
        assert ask(client, trader).status_code == 503
    else:
        with pytest.raises(RuntimeError):
            ask(client, trader)
    assert slots.running(TRADER_ID) == 0
    model(client, [text_reply("ok")])
    assert ask(client, trader).status_code == 200


def test_a_cancelled_chat_holds_its_slot_until_its_thread_ends() -> None:
    """A request can be cancelled while its turn runs; the turn goes on, and so does the count."""
    release = threading.Event()
    started = threading.Event()

    def turn() -> None:
        started.set()
        assert release.wait(10)

    async def scenario() -> None:
        slots = ChatSlots(per_user=1, threads=1)
        first = asyncio.create_task(slots.run(TRADER_ID, turn))
        while not started.is_set():
            await asyncio.sleep(0.01)
        # Another user waits for the one chat thread, and gives up: that slot is freed.
        waiting = asyncio.create_task(slots.run(ADMIN_ID, turn))
        await asyncio.sleep(0.01)
        waiting.cancel()
        first.cancel()
        await asyncio.sleep(0.01)
        assert slots.running(ADMIN_ID) == 0
        assert slots.running(TRADER_ID) == 1
        with pytest.raises(HTTPException) as refused:
            await slots.run(TRADER_ID, turn)
        assert refused.value.status_code == 429
        with pytest.raises(asyncio.CancelledError):
            await first
        release.set()
        async with asyncio.timeout(10):
            while slots.running(TRADER_ID):
                await asyncio.sleep(0.01)

    asyncio.run(scenario())


def test_a_refused_turn_counts(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [replace(text_reply(""), stop_reason="refusal")])
    response = ask(client, trader)
    assert response.status_code == 200
    assert response.json()["reply"]["status"] == "refused"
    assert response.json()["usage"]["used"] == 1


@pytest.mark.parametrize(
    "body",
    [
        {"message": ""},
        {"message": "   "},
        {"message": "x" * 4001},
        {"message": "a\x00b"},
        {"message": "q", "topic": {"kind": "scenario", "id": "a b"}},
        {"message": "q", "topic": {"kind": "account", "id": "1"}},
        {"message": "q", "user_id": str(ADMIN_ID)},
        {"message": "q", "instrument": "BTC USDT"},
        {"message": "q", "conversation_id": 0},
        {"message": "q", "conversation_id": 2**63},
    ],
)
def test_invalid_requests(
    client: TestClient, store: MemoryConversationStore, trader: Headers, body: dict[str, Any]
) -> None:
    model(client, [])
    assert client.post("/copilot/chat", json=body, headers=trader).status_code == 422
    assert store.used(TRADER_ID, NOW.date()) == 0


def test_the_topic_and_screen_reach_the_model(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    fake = model(client, [text_reply("a")])
    topic = {"kind": "scenario", "id": "btc-1d-000001"}
    response = ask(client, trader, topic=topic, instrument="BTCUSDT@binance-spot", timeframe="4h")
    assert response.json()["user_message"]["topic"] == topic
    block = fake.requests[0].messages[0]["content"][0]["text"]
    assert "scenario btc-1d-000001" in block
    assert "On screen: BTCUSDT@binance-spot 4h" in block
    assert "BTC@cme-continuous" in block


def test_a_long_first_message_makes_a_short_title(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [text_reply("a")])
    title = ask(client, trader, "word " * 100).json()["conversation"]["title"]
    assert title.endswith("word…")
    assert len(title) <= 81


def test_one_client_per_key() -> None:
    env = Env(_env_file=None, anthropic_api_key=SecretStr("sk-ant-test-000"))
    first = get_chat_model(env)
    assert get_chat_model(env) is first
    assert "sk-ant" not in repr(first)


# Question keys ------------------------------------------------------------------------------------

KEY = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def looked_up(client: TestClient, headers: Headers, key: str = KEY) -> Any:
    response = client.get(f"/copilot/questions/{key}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def slots_of(client: TestClient, per_user: int = 2) -> ChatSlots:
    slots = ChatSlots(per_user=per_user)
    cast(FastAPI, client.app).dependency_overrides[get_chat_slots] = lambda: slots
    return slots


def held_model(client: TestClient) -> tuple[FakeModel, threading.Event, threading.Event]:
    """A model whose answer waits for `release`."""
    started, release = threading.Event(), threading.Event()

    def answer(_: object) -> Any:
        started.set()
        assert release.wait(10)
        return text_reply("Held.")

    return model(client, [answer]), started, release


def test_a_question_posted_again_returns_the_saved_answer(
    client: TestClient,
    store: MemoryConversationStore,
    analysis_store: MemoryAnalysisSettingsStore,
    trader: Headers,
) -> None:
    analysis_store.overrides = {"copilot": {"max_messages_per_user_per_day": 1}}
    slots = slots_of(client, per_user=0)
    slots.per_user = 1
    fake = model(client, [text_reply("Once.")])
    first = ask(client, trader, key=KEY).json()
    # At the cap and with no slot free: the saved answer is still there, and costs nothing.
    slots.per_user = 0
    again = ask(client, trader, key=KEY, conversation_id=first["conversation"]["id"] + 7)
    assert again.status_code == 200, again.text
    assert again.json() == first
    assert len(fake.requests) == 1
    assert today(store) == (1, Usage(10, 5))


def test_a_question_being_answered_is_not_started_twice(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    slots = slots_of(client)
    fake, started, release = held_model(client)
    with ThreadPoolExecutor(1) as threads:
        first = threads.submit(ask, client, trader, key=KEY)
        try:
            assert started.wait(10)
            second = ask(client, trader, key=KEY)
            assert second.status_code == 409
            assert second.json()["detail"]["code"] == "answer_in_progress"
            assert looked_up(client, trader) == {"state": "running"}
            assert today(store)[0] == 1
            assert slots.running(TRADER_ID) == 1
        finally:
            release.set()
        answer = first.result().json()
    assert len(fake.requests) == 1
    assert looked_up(client, trader) == {"state": "answered", "answer": answer}
    assert not slots.answering(TRADER_ID, UUID(KEY))


def test_two_simultaneous_posts_start_one_turn() -> None:
    release = threading.Event()
    turns: list[int] = []

    def turn() -> None:
        turns.append(1)
        assert release.wait(10)

    async def scenario() -> None:
        slots = ChatSlots()
        both = [asyncio.create_task(slots.run(TRADER_ID, turn, UUID(KEY))) for _ in range(2)]
        done, _ = await asyncio.wait(both, timeout=10, return_when=asyncio.FIRST_COMPLETED)
        refused = done.pop().exception()
        assert isinstance(refused, HTTPException)
        assert refused.status_code == 409
        release.set()
        await asyncio.gather(*both, return_exceptions=True)
        assert turns == [1]
        assert not slots.answering(TRADER_ID, UUID(KEY))
        assert slots.running(TRADER_ID) == 0

    asyncio.run(scenario())


def test_a_cancelled_question_keeps_its_key_until_its_thread_ends() -> None:
    release, started = threading.Event(), threading.Event()
    key = UUID(KEY)

    def turn() -> None:
        started.set()
        assert release.wait(10)

    async def scenario() -> None:
        slots = ChatSlots(threads=1)
        first = asyncio.create_task(slots.run(TRADER_ID, turn, key))
        while not started.is_set():
            await asyncio.sleep(0.01)
        # One that never got a thread gives its key back.
        other = UUID(int=1)
        waiting = asyncio.create_task(slots.run(TRADER_ID, turn, other))
        await asyncio.sleep(0.01)
        waiting.cancel()
        first.cancel()
        await asyncio.sleep(0.01)
        assert not slots.answering(TRADER_ID, other)
        assert slots.answering(TRADER_ID, key)
        release.set()
        async with asyncio.timeout(10):
            while slots.answering(TRADER_ID, key):
                await asyncio.sleep(0.01)

    asyncio.run(scenario())


def test_a_failed_question_is_unknown_and_can_be_asked_again(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    slots = slots_of(client)
    model(client, [ModelUnavailableError(503, "Model down.")])
    assert ask(client, trader, key=KEY).status_code == 503
    assert not slots.answering(TRADER_ID, UUID(KEY))
    assert looked_up(client, trader) == {"state": "unknown"}
    model(client, [text_reply("ok")])
    assert ask(client, trader, key=KEY).status_code == 200
    assert looked_up(client, trader)["state"] == "answered"


def test_another_members_key_is_unknown(
    client: TestClient, store: MemoryConversationStore, trader: Headers, admin: Headers
) -> None:
    model(client, [text_reply("Mine."), text_reply("Theirs.")])
    mine = ask(client, trader, key=KEY).json()
    assert looked_up(client, admin) == {"state": "unknown"}
    assert looked_up(client, admin) == looked_up(client, admin, str(UUID(int=2)))
    theirs = ask(client, admin, key=KEY).json()
    assert theirs["reply"]["content"] == "Theirs."
    assert looked_up(client, trader)["answer"]["reply"] == mine["reply"]
    assert client.get(f"/copilot/questions/{KEY}").status_code == 401
    assert client.get("/copilot/questions/nonsense", headers=trader).status_code == 422
    assert ask(client, trader, key="nonsense").status_code == 422


def test_a_deleted_answer_is_unknown(
    client: TestClient, store: MemoryConversationStore, trader: Headers
) -> None:
    model(client, [text_reply("a")])
    id_ = ask(client, trader, key=KEY).json()["conversation"]["id"]
    client.delete(f"/copilot/conversations/{id_}", headers=trader)
    assert looked_up(client, trader) == {"state": "unknown"}


def test_a_question_finishing_during_a_lookup_is_never_unknown(
    client: TestClient,
    store: MemoryConversationStore,
    trader: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The turn ends between the route's two looks, whichever it takes first: it saves and then
    stops running. Looking at what is running first is the order that cannot miss it."""
    slots = slots_of(client)
    key = UUID(KEY)
    slots._keys.add((TRADER_ID, key))
    looks: list[str] = []
    answering, saved_turn = slots.answering, store.saved_turn
    turn = NewTurn(
        None,
        "t",
        "q",
        None,
        "a",
        TurnStatus.ANSWERED,
        {"status": "passed", "removed": [], "note": None},
        [],
        "m",
        Usage(),
        NOW.date(),
        key,
    )

    def look[T](name: str, read: Callable[[], T]) -> T:
        found = read()
        looks.append(name)
        if len(looks) == 1:  # the turn finishes right after the first look
            store.save_turn(TRADER_ID, turn)
            slots._keys.discard((TRADER_ID, key))
        return found

    monkeypatch.setattr(slots, "answering", lambda u, k: look("running", lambda: answering(u, k)))
    monkeypatch.setattr(store, "saved_turn", lambda u, k: look("saved", lambda: saved_turn(u, k)))
    assert looked_up(client, trader)["state"] == "answered"
    assert looks[:2] == ["running", "saved"]


def test_a_question_saved_by_another_process_meanwhile_is_the_one_returned(
    client: TestClient,
    store: MemoryConversationStore,
    trader: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model(client, [text_reply("First.")])
    first = ask(client, trader, key=KEY).json()
    replay = copilot_api._replay
    looks: list[None] = []

    def late(*args: Any) -> Any:  # the route's look and the turn's look come too early
        looks.append(None)
        return None if len(looks) <= 2 else replay(*args)

    monkeypatch.setattr(copilot_api, "_replay", late)
    model(client, [text_reply("Second.")])
    second = ask(client, trader, key=KEY)
    assert second.status_code == 200, second.text
    assert second.json()["reply"] == first["reply"]
    # Its model call was made: recorded, and the message stays counted.
    assert today(store) == (2, Usage(20, 10))
    listed = client.get("/copilot/conversations", headers=trader).json()["conversations"]
    assert len(listed) == 1
