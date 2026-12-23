"""The end-to-end seed refuses every database but the local one, before it connects."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from swellchart.env import Env, WorkerSecrets, get_env
from tests import e2e_seed
from tests.plan_fakes import btc_draft

LOCAL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
API = "http://127.0.0.1:54321"


def env(database_url: str | None = LOCAL, supabase_url: str | None = API) -> Env:
    return Env.model_validate({"database_url": database_url, "supabase_url": supabase_url})


@pytest.mark.parametrize(
    "database_url",
    [
        LOCAL,
        "postgresql://postgres:postgres@localhost:54322/postgres",
        "host=127.0.0.1 port=54322 dbname=postgres",
    ],
)
def test_the_local_database_passes(database_url: str) -> None:
    e2e_seed.check_local(env(database_url))


@pytest.mark.parametrize(
    ("database_url", "supabase_url"),
    [
        ("postgresql://postgres:pw@db.example.supabase.co:5432/postgres", API),
        ("postgresql://postgres:pw@pooler.example.com:54322/postgres", API),
        ("postgresql://postgres:pw@127.0.0.1:5432/postgres", API),
        (f"{LOCAL}?host=db.example.com", API),
        (f"{LOCAL}?hostaddr=203.0.113.7", API),
        (f"{LOCAL}?service=production", API),
        ("postgresql:///postgres", API),
        ("not a connection string", API),
        (None, API),
        (LOCAL, "https://example.supabase.co"),
        (LOCAL, None),
    ],
)
def test_anything_else_is_refused(database_url: str | None, supabase_url: str | None) -> None:
    with pytest.raises(e2e_seed.NotLocalError):
        e2e_seed.check_local(env(database_url, supabase_url))


@pytest.mark.parametrize("name", ["PGHOSTADDR", "PGSERVICE"])
def test_a_libpq_variable_that_could_redirect_is_refused(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(name, "127.0.0.99")
    with pytest.raises(e2e_seed.NotLocalError, match=name):
        e2e_seed.check_local(env())


@pytest.mark.parametrize("command", [["prepare"], ["cleanup"], ["shared-event"]])
def test_a_command_for_a_hosted_database_never_connects(
    command: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:pw@db.example.com:5432/postgres")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(e2e_seed, "get_pool", lambda: pytest.fail("connected"))
    get_env.cache_clear()
    try:
        assert e2e_seed.main(command) == 2
    finally:
        get_env.cache_clear()
    assert "refused" in capsys.readouterr().err


def test_the_seeded_plan_is_one_the_planner_would_make() -> None:
    now = datetime.now(UTC)
    made = btc_draft(now)
    assert made.as_of == now < made.expires_at
    assert made.invalidation.perp == 90_000
    assert not made.armed_on_creation


def test_the_script_sets_every_setting_so_that_env_files_supply_none() -> None:
    script = (Path(__file__).parents[2] / "web" / "scripts" / "e2e.sh").read_text()
    exported = set(re.findall(r"^export (\w+)=", script, re.MULTILINE))
    settings = [*Env.model_fields, *WorkerSecrets.model_fields]
    assert not {name.upper() for name in settings} - exported
