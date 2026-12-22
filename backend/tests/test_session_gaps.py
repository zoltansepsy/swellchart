from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.domain import BreakKind, Direction, GapKind, GapTier
from swellchart.gaps.breaks import FoundBreak
from swellchart.gaps.reconcile import (
    Desired,
    StoredBreak,
    StoredGap,
    diff_scope,
    gap_event_payload,
)
from swellchart.gaps.session_gaps import (
    basis_at,
    rule_for,
    session_gap,
    spot_key_for,
)
from swellchart.settings import AnalysisSettings, GapSettings
from tests.data_fakes import CME_BTC, CME_ES, minute_bars

G = GapSettings()
CLOSE = datetime(2026, 12, 11, 22, tzinfo=UTC)
REOPEN = datetime(2026, 12, 13, 23, tzinfo=UTC)


def brk(kind: BreakKind, before: float | None, after: float | None, **kw: object) -> FoundBreak:
    return FoundBreak(
        kind,
        CLOSE,
        REOPEN,
        "ESH7",
        before,
        after,
        CLOSE - timedelta(minutes=1),
        REOPEN,
        **kw,  # type: ignore[arg-type]
    )


def test_rule_for() -> None:
    assert rule_for(BreakKind.WEEKEND, G) is not None
    for kind in (BreakKind.WEEKEND, BreakKind.HOLIDAY):
        r = rule_for(kind, G)
        assert r is not None
        assert (r.kind, r.tier, r.min_pct) == (GapKind.CME_SESSION, GapTier.PRIMARY, 0.002)
    r = rule_for(BreakKind.SAT_MAINT, G)
    assert r is not None
    assert (r.kind, r.tier, r.min_pct) == (GapKind.MAINTENANCE, GapTier.PRIMARY, 0.0015)
    r = rule_for(BreakKind.DAILY_MAINT, G)
    assert r is not None
    assert (r.kind, r.tier) == (GapKind.MAINTENANCE, GapTier.MINOR)
    assert rule_for(BreakKind.UNSCHEDULED, G) is None


def test_thresholds() -> None:
    assert session_gap(brk(BreakKind.WEEKEND, 100, 100.19), G, None) is None
    assert session_gap(brk(BreakKind.WEEKEND, 100, 100.2), G, None) is not None
    minor = session_gap(brk(BreakKind.DAILY_MAINT, 100, 100.15), G, None)
    assert minor is not None
    assert minor.tier is GapTier.MINOR
    sat = session_gap(brk(BreakKind.SAT_MAINT, 100, 100.15), G, None)
    assert sat is not None
    assert sat.tier is GapTier.PRIMARY
    assert session_gap(brk(BreakKind.WEEKEND, 100, 100), G, None) is None
    assert session_gap(brk(BreakKind.WEEKEND, None, 100), G, None) is None
    assert session_gap(brk(BreakKind.WEEKEND, 100, None), G, None) is None
    assert session_gap(brk(BreakKind.UNSCHEDULED, 100, 110), G, None) is None


def test_a_down_gap() -> None:
    b = brk(BreakKind.WEEKEND, 100, 98)
    g = session_gap(b, G, 1.5)
    assert g is not None
    assert g.direction is Direction.DOWN
    assert (g.zone_low, g.zone_high, g.fill_target) == (98, 100, 100)
    assert g.formed_at == REOPEN + timedelta(minutes=1)
    assert (g.contract_symbol, g.basis_at_formation) == ("ESH7", 1.5)


def spot() -> pl.DataFrame:
    return minute_bars(
        datetime(2026, 12, 13, 22, 56, tzinfo=UTC),
        [(10, 11, 9, 10.5), (20, 21, 19, 20.5), (30, 31, 29, 30.5), (40, 41, 39, 40.5)],
        spikes=[2],
    )


def test_basis_at() -> None:
    m = datetime(2026, 12, 13, 22, 56, tzinfo=UTC)
    assert basis_at(100, m, spot()) == 90  # the open of the bar at that minute
    assert (
        basis_at(100, m + timedelta(minutes=2), spot()) == 100 - 20.5
    )  # spike skipped, prior close
    assert basis_at(100, m + timedelta(minutes=3), spot()) == 100 - 40  # same-minute open
    assert basis_at(100, m + timedelta(minutes=9), spot()) is None  # newest bar too old
    assert basis_at(100, m, pl.DataFrame(schema=spot().schema)) is None
    assert basis_at(100, m - timedelta(minutes=1), spot()) is None


def test_spot_key_for() -> None:
    s = AnalysisSettings()
    assert spot_key_for(CME_BTC, s) == s.data.wave_series_btc
    assert spot_key_for(CME_ES, s) is None


def stored(b: FoundBreak, bid: int = 1, gid: int | None = 10, gap=None):  # type: ignore[no-untyped-def]
    sb = StoredBreak(bid, b)
    return sb, ([StoredGap(gid, bid, gap)] if gap is not None and gid is not None else [])


def test_diff_scope() -> None:
    b = brk(BreakKind.WEEKEND, 100, 101)
    gap = session_gap(b, G, 1.0)
    assert gap is not None
    sb, sg = stored(b, gap=gap)
    assert not diff_scope([sb], sg, [Desired(b, gap)])
    # first_price_after changed: revised gap and an updated break
    b2 = brk(BreakKind.WEEKEND, 100, 102)
    gap2 = session_gap(b2, G, 1.0)
    assert gap2 is not None
    ch = diff_scope([sb], sg, [Desired(b2, gap2)])
    assert [bid for bid, _ in ch.update_breaks] == [1]
    assert [(g.id, n) for g, n in ch.revise_gaps] == [(10, gap2)]
    assert not ch.rebase_gaps
    # only the basis changed
    ch = diff_scope([sb], sg, [Desired(b, replace(gap, basis_at_formation=2.0))])
    assert ch.rebase_gaps == ((10, 2.0),)
    assert not ch.revise_gaps
    assert not ch.update_breaks
    # a contract change is a new key
    b3 = replace(b, contract_symbol="ESM7")
    ch = diff_scope([sb], sg, [Desired(b3, replace(gap, contract_symbol="ESM7"))])
    assert len(ch.delete_breaks) == 1
    assert len(ch.delete_gaps) == 1
    assert len(ch.insert) == 1
    # a raised threshold: no desired gap, the break stays
    ch = diff_scope([sb], sg, [Desired(b, None)])
    assert len(ch.delete_gaps) == 1
    assert not ch.delete_breaks
    # a gap appears on a kept break
    sb0, _ = stored(b)
    ch = diff_scope([sb0], [], [Desired(b, gap)])
    assert ch.insert_gaps == ((1, gap),)
    # float noise is not a change
    noisy = replace(b, first_price_after=101 * (1 + 1e-13))
    noisy_gap = replace(gap, zone_high=101 * (1 + 1e-13))
    assert not diff_scope([sb], sg, [Desired(noisy, noisy_gap)])
    # vanished
    ch = diff_scope([sb], sg, [])
    assert len(ch.delete_breaks) == 1
    assert len(ch.delete_gaps) == 1


def test_gap_event_payload() -> None:
    gap = session_gap(brk(BreakKind.WEEKEND, 97450, 98660.4), G, 12.5)
    assert gap is not None
    p = gap_event_payload("formed", "BTC@cme-continuous", BreakKind.WEEKEND, gap)
    assert p["summary"] == "BTC@cme-continuous: weekend gap up 1.24%, fill target 97,450.00 (ESH7)"
    assert set(p) == {
        "action", "instrument", "break_kind", "kind", "tier", "direction", "zone_low", "zone_high",
        "fill_target", "formed_at", "contract_symbol", "basis_at_formation", "summary",
    }  # fmt: skip
    assert p["formed_at"] == gap.formed_at.isoformat()
    removed = gap_event_payload("removed", "BTC@cme-continuous", BreakKind.WEEKEND, gap)
    assert removed["summary"].endswith("gap of 2026-12-13 removed")
    revised = gap_event_payload("revised", "BTC@cme-continuous", BreakKind.WEEKEND, gap)
    assert "revised" in revised["summary"]


@pytest.mark.parametrize("pct", [0.002])
def test_exact_minimum_counts(pct: float) -> None:
    assert session_gap(brk(BreakKind.HOLIDAY, 100, 100 * (1 + pct)), G, None) is not None
