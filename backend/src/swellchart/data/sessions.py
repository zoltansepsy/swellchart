"""The CME session calendar: dated weekly break windows plus holiday closures (spec: Gap module).

Pure and Postgres-free (`session_store.load_session_calendar` fills it). A `SessionSchedule`
satisfies `data.hours.TradingHours`, so #6's stale check can use it, and the break finder asks it
for the merged closures it looks for the last and first trade around.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from swellchart.data.frame import Instrument
from swellchart.data.hours import TradingHours, trading_hours_for
from swellchart.domain import BreakKind, HolidayVerification

log = logging.getLogger(__name__)

CT = "America/Chicago"
_MARGIN = timedelta(days=8)  # longer than any closure: the weekly ones and the holiday ones merged
_PRIORITY = {
    BreakKind.HOLIDAY: 3,
    BreakKind.WEEKEND: 2,
    BreakKind.SAT_MAINT: 1,
    BreakKind.DAILY_MAINT: 0,
}


@dataclass(frozen=True, slots=True)
class WindowRule:
    """One session_window row."""

    valid_from: date
    valid_to: date | None  # exclusive; compared with the local date the break starts on
    kind: BreakKind  # WEEKEND, DAILY_MAINT or SAT_MAINT
    weekday: int  # ISO 1..7: the local day the break starts
    start: time
    end_weekday: int
    end: time
    timezone: str = CT
    splits_day: bool = True


@dataclass(frozen=True, slots=True)
class HolidayRule:
    """One session_holiday row."""

    close: datetime  # aware UTC
    reopen: datetime
    name: str
    verification: HolidayVerification


@dataclass(frozen=True, slots=True)
class ClosedInterval:
    """A merged closure, UTC, [start, end)."""

    start: datetime  # the scheduled close: first closed instant
    end: datetime  # the scheduled reopen: first open instant
    kind: BreakKind  # HOLIDAY > WEEKEND > SAT_MAINT > DAILY_MAINT
    splits_day: bool  # any part splits the day (holidays always do)
    holidays: tuple[HolidayRule, ...] = ()


def _utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("naive datetime")
    return ts.astimezone(UTC)


class SessionSchedule:
    """One profile's closures. Satisfies `TradingHours`."""

    def __init__(
        self, profile_id: str, windows: Sequence[WindowRule], holidays: Sequence[HolidayRule]
    ) -> None:
        self.profile_id = profile_id
        self._windows = tuple(windows)
        self._holidays = tuple(sorted(holidays, key=lambda h: h.close))

    def closed_between(self, start: datetime, end: datetime) -> list[ClosedInterval]:
        """Merged closures that overlap [start, end), whole, oldest first."""
        start, end = _utc(start), _utc(end)
        lo, hi = start - _MARGIN, end + _MARGIN
        parts: list[ClosedInterval] = []
        day = lo.date()
        while day <= hi.date():
            for rule in self._windows:
                if (
                    day.isoweekday() == rule.weekday
                    and rule.valid_from <= day
                    and (rule.valid_to is None or day < rule.valid_to)
                ):
                    parts.append(_instance(rule, day))
            day += timedelta(days=1)
        for h in self._holidays:
            if h.close < hi and h.reopen > lo:
                parts.append(
                    ClosedInterval(h.close, h.reopen, BreakKind.HOLIDAY, True, holidays=(h,))
                )
        parts.sort(key=lambda p: p.start)
        merged: list[ClosedInterval] = []
        for part in parts:
            if merged and part.start <= merged[-1].end:
                cur = merged[-1]
                kind = max(cur.kind, part.kind, key=_PRIORITY.__getitem__)
                merged[-1] = ClosedInterval(
                    cur.start,
                    max(cur.end, part.end),
                    kind,
                    cur.splits_day or part.splits_day,
                    cur.holidays + part.holidays,
                )
            else:
                merged.append(part)
        return [m for m in merged if m.end > start and m.start < end]

    def is_open(self, ts: datetime) -> bool:
        ts = _utc(ts)
        return not any(c.start <= ts < c.end for c in self.closed_between(ts, ts + timedelta(1)))

    def trading_time_between(self, start: datetime, end: datetime) -> timedelta:
        start, end = _utc(start), _utc(end)
        if end <= start:
            return timedelta(0)
        total = end - start
        for c in self.closed_between(start, end):
            total -= min(end, c.end) - max(start, c.start)
        return total


def _instance(rule: WindowRule, day: date) -> ClosedInterval:
    zone = ZoneInfo(rule.timezone)
    s = datetime.combine(day, rule.start, tzinfo=zone)
    end_date = day + timedelta(days=(rule.end_weekday - rule.weekday) % 7)
    if end_date == day and rule.end <= rule.start:
        end_date += timedelta(days=7)
    e = datetime.combine(end_date, rule.end, tzinfo=zone)
    return ClosedInterval(s.astimezone(UTC), e.astimezone(UTC), rule.kind, rule.splits_day)


class SessionCalendar:
    def __init__(self, schedules: Mapping[str, SessionSchedule]) -> None:
        self._schedules = dict(schedules)
        self._unknown_logged: set[str] = set()

    def schedule(self, profile_id: str) -> SessionSchedule:
        return self._schedules[profile_id]

    def schedule_for(self, instrument: Instrument) -> SessionSchedule | None:
        """By session_profile_id; None without one. An unknown profile id logs an error once
        and gives None."""
        pid = instrument.session_profile_id
        if pid is None:
            return None
        found = self._schedules.get(pid)
        if found is None and pid not in self._unknown_logged:
            self._unknown_logged.add(pid)
            log.error(
                "Instrument %s has session profile %r, which has no windows", instrument.key, pid
            )
        return found

    def hours_for(self, instrument: Instrument) -> TradingHours | None:
        """schedule_for(instrument), else data.hours.trading_hours_for(instrument)."""
        if instrument.session_profile_id is not None:
            return self.schedule_for(instrument)
        return trading_hours_for(instrument)
