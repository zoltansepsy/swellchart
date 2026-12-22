"""The scoring data of a replay: for every set of competing counts that a shown count or a plan
came from, each count's guideline scores, penalties and relative likelihood, so tuning can score
them again with other weights (`rescore`) without replaying.

One Parquet file per replayed year in a private bucket, never in Postgres, and only for runs an
admin started. The recorder is pure; `FeatureFiles` moves files and their rows.
"""

from __future__ import annotations

import hashlib
import io
import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

import polars as pl

from swellchart.backtest.model import ChunkJob
from swellchart.calibration.model import FeatureRow
from swellchart.data.storage import PARQUET_CONTENT_TYPE, ObjectExists, ObjectStorage
from swellchart.domain import Guideline, Timeframe
from swellchart.planner.lifecycle import StoredPlan
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import WaveResult

log = logging.getLogger(__name__)

FEATURES_BUCKET = "backtest-features"
KEEP_RUNS = 3  # runs per user whose scoring data is kept
_GUIDELINES = {g.value for g in Guideline}


class FeatureError(RuntimeError):
    """The scoring data is missing or is not what was written."""


def feature_schema() -> dict[str, pl.DataType]:
    """One row per count of a set. A column per guideline, null where the count has no score."""
    schema: dict[str, pl.DataType] = {
        "set_id": pl.Int32(),
        "tf": pl.String(),
        "scenario_id": pl.String(),
        "as_of": pl.Datetime("us", "UTC"),
        "confidence": pl.Float64(),
        # This set is where the count was first shown, with a target ahead of it.
        "first_shown": pl.Boolean(),
        # The recorded plans made from this count while the set stood.
        "plan_ids": pl.List(pl.Int64()),
        "penalty": pl.Float32(),  # penalties and the soft invalidation, >= 0
    }
    return schema | {g.value: pl.Float32() for g in Guideline}


@dataclass
class _OpenSet:
    """The counts of a timeframe's last search, until the next one replaces them."""

    as_of: datetime
    counts: tuple[Snapshot, ...]
    shown: set[str] = field(default_factory=set)
    plans: dict[str, list[int]] = field(default_factory=dict)


class FeatureRecorder:
    def __init__(self) -> None:
        self._open: dict[Timeframe, _OpenSet] = {}
        self._rows: list[dict[str, Any]] = []
        self._frames: list[pl.DataFrame] = []
        self._month: tuple[int, int] | None = None
        self.sets = 0
        self.rows = 0

    def observe(
        self, waves: WaveResult, first_shown: Collection[str], plans: Sequence[StoredPlan]
    ) -> None:
        """Call for every bar whose waves step did not skip, after the tracker saw it."""
        month = (waves.as_of.year, waves.as_of.month)
        if month != self._month:
            self._flush()
            self._month = month
        # Only a search builds a set: on a tracked bar the store returns older snapshots, whose
        # likelihoods need not add up to one softmax.
        if waves.ran == "searched":
            self._close(waves.timeframe)
            self._open[waves.timeframe] = _OpenSet(waves.as_of, waves.scenarios)
        current = self._open.get(waves.timeframe)
        if current is not None:
            current.shown.update(first_shown)
        for plan in plans:
            ref = plan.draft.scenario
            mine = self._open.get(ref.timeframe)
            if mine is not None:
                mine.plans.setdefault(ref.id, []).append(plan.id)

    def _close(self, tf: Timeframe) -> None:
        done = self._open.pop(tf, None)
        if done is None:
            return
        ids = {s.id for s in done.counts}
        if not (done.shown & ids or done.plans.keys() & ids):
            return
        for s in done.counts:
            row: dict[str, Any] = {
                "set_id": self.sets,
                "tf": tf.value,
                "scenario_id": s.id,
                "as_of": done.as_of,
                "confidence": s.relative_confidence,
                "first_shown": s.id in done.shown,
                "plan_ids": done.plans.get(s.id, []),
                "penalty": -sum(v for k, v in s.breakdown.items() if k not in _GUIDELINES),
            }
            row |= {g.value: s.breakdown.get(g.value) for g in Guideline}
            self._rows.append(row)
        self.sets += 1
        self.rows += len(done.counts)

    def _flush(self) -> None:
        if self._rows:
            self._frames.append(pl.DataFrame(self._rows, schema=feature_schema()))
            self._rows = []

    def finish(self) -> pl.DataFrame:
        """Closes the sets still open and returns everything recorded."""
        for tf in list(self._open):
            self._close(tf)
        self._flush()
        if not self._frames:
            return pl.DataFrame(schema=feature_schema())
        return pl.concat(self._frames)


def encode(frame: pl.DataFrame) -> bytes:
    out = io.BytesIO()
    frame.write_parquet(out, compression="zstd")
    return out.getvalue()


def decode(data: bytes) -> pl.DataFrame:
    frame = pl.read_parquet(io.BytesIO(data))
    if dict(frame.schema) != feature_schema():
        raise FeatureError("the scoring data has other columns than this version writes")
    return frame


class FeatureRows(Protocol):
    """The `backtest_features` rows, part of the backtest store."""

    def save_features(self, user_id: UUID, run_id: int, attempt: int, row: FeatureRow) -> list[str]:
        """Records a year's file. Returns the objects no row names any more: the file it
        replaces, or the new one when the run is no longer this runner's."""
        ...

    def feature_rows(self, user_id: UUID, run_id: int) -> list[FeatureRow]: ...

    def features_beyond(self, user_id: UUID, keep: int) -> list[FeatureRow]:
        """The rows of the user's failed and cancelled runs, and of their succeeded runs older
        than the newest `keep` with scoring data."""
        ...

    def delete_features(self, user_id: UUID, run_id: int) -> None: ...


class FeatureFiles:
    def __init__(self, storage: ObjectStorage, rows: FeatureRows) -> None:
        self._storage = storage
        self._rows = rows

    def save(self, job: ChunkJob, frame: pl.DataFrame) -> None:
        data = encode(frame)
        sha = hashlib.sha256(data).hexdigest()
        year = job.chunk.year
        path = f"runs/{job.run_id}/{year}.{sha[:16]}.parquet"
        self._storage.check_bucket()
        try:
            self._storage.put(path, data, content_type=PARQUET_CONTENT_TYPE)
        except ObjectExists:  # the same bytes, by their name
            log.info("%s is stored already", path)
        sets = frame["set_id"].n_unique()
        row = FeatureRow(job.run_id, year, path, sha, len(data), sets, frame.height)
        self._storage.delete(self._rows.save_features(job.user_id, job.run_id, job.attempt, row))

    def delete(self, paths: Sequence[str]) -> None:
        self._storage.delete(paths)

    def load(self, user_id: UUID, run_id: int, years: Sequence[int]) -> pl.DataFrame:
        """The years' rows, each with its `year`, and set ids unique across them."""
        rows = {r.year: r for r in self._rows.feature_rows(user_id, run_id)}
        if missing := sorted(set(years) - set(rows)):
            raise FeatureError(
                "no scoring data for " + ", ".join(str(y) for y in missing) + " of this run"
            )
        frames = []
        offset = 0
        for year in sorted(years):
            data = self._storage.get(rows[year].object_path)
            if hashlib.sha256(data).hexdigest() != rows[year].sha256:
                raise FeatureError(f"the scoring data of {year} is not what was written")
            frame = decode(data)
            frames.append(
                frame.with_columns(pl.col("set_id") + offset, year=pl.lit(year, dtype=pl.Int16))
            )
            if frame.height:
                offset += int(frame["set_id"].max()) + 1  # type: ignore[arg-type]
        if not frames:
            return pl.DataFrame(schema=feature_schema() | {"year": pl.Int16()})
        return pl.concat(frames)

    def prune(self, user_id: UUID, keep: int = KEEP_RUNS) -> None:
        """Keeps the scoring data of the user's newest `keep` succeeded runs; a failed or
        cancelled run's goes."""
        old = self._rows.features_beyond(user_id, keep)
        for run_id in sorted({r.run_id for r in old}):
            # The objects first: a row left behind is deleted next time, an object without one
            # would stay for good.
            self._storage.delete([r.object_path for r in old if r.run_id == run_id])
            self._rows.delete_features(user_id, run_id)
