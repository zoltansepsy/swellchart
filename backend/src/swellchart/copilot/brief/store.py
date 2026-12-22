"""The shared sections of the daily brief (`brief_section`): one instrument's facts and opening
per bar close. Never holds anything about a user."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import ValidationError

from swellchart.copilot.brief.facts import CountFacts, Lead, Section
from swellchart.db import exact_connection, get_pool
from swellchart.domain import BriefLeadStatus

log = logging.getLogger(__name__)

_COLUMNS = "facts, lead_status, lead_text, model, input_tokens, output_tokens"


class SectionStore(Protocol):
    def get(self, instrument_id: int, bar_close: datetime) -> Section | None:
        """The stored section; None also when its facts no longer validate."""
        ...

    def save(self, section: Section) -> Section:
        """Stores it unless one is stored already, and returns the stored one, so overlapping
        workers use the same text."""
        ...

    def prune(self, before: datetime) -> int: ...


class PostgresSectionStore:
    """The pool is looked up lazily, so tests can pass their own. One connection per method, none
    held while a model is called."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def get(self, instrument_id: int, bar_close: datetime) -> Section | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                f"select {_COLUMNS} from brief_section "  # noqa: S608 - constants only
                "where instrument_id = %s and bar_close = %s",
                [instrument_id, bar_close],
            ).fetchone()
        return None if row is None else _section(row)

    def save(self, section: Section) -> Section:
        facts, lead = section.facts, section.lead
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into brief_section (instrument_id, bar_close, facts, lead_status, "
                "lead_text, model, input_tokens, output_tokens) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict do nothing",
                [
                    facts.instrument_id,
                    facts.bar_close,
                    Jsonb(facts.model_dump(mode="json")),
                    lead.status.value,
                    lead.text,
                    lead.model,
                    lead.input_tokens,
                    lead.output_tokens,
                ],
            )
        return self.get(facts.instrument_id, facts.bar_close) or section

    def prune(self, before: datetime) -> int:
        with exact_connection(self._pool()) as conn:
            return conn.execute("delete from brief_section where bar_close < %s", [before]).rowcount


def _section(row: tuple[Any, ...]) -> Section | None:
    facts, status, text, model, input_tokens, output_tokens = row
    try:
        parsed = CountFacts.model_validate(facts)
    except ValidationError:
        log.warning("A stored brief section no longer validates")
        return None
    lead = Lead(BriefLeadStatus(status), text, model, input_tokens, output_tokens)
    return Section(parsed, lead)


class MemorySectionStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[int, datetime], Section] = {}

    def get(self, instrument_id: int, bar_close: datetime) -> Section | None:
        return self.rows.get((instrument_id, bar_close))

    def save(self, section: Section) -> Section:
        key = (section.facts.instrument_id, section.facts.bar_close)
        return self.rows.setdefault(key, section)

    def prune(self, before: datetime) -> int:
        old = [k for k in self.rows if k[1] < before]
        for k in old:
            del self.rows[k]
        return len(old)
