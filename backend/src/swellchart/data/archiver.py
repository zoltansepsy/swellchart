"""Archive complete months of 1m bars, verify them, then delete them from Postgres (spec: Data
layer › Storage).

A run takes one instrument and one month at a time:

1. read the month's 1m rows from Postgres;
2. when the month is complete and settled, upload it (as a new, content-addressed object when the
   rows changed), download it again and check it, and only then record it in `candle_archive`;
3. delete the month's 1m rows older than the retention cutoff, in one locked transaction that
   compares them with the file just downloaded;
4. rewrite (VACUUM FULL) the partitions that lie wholly before the cutoff and lost rows.

Nothing is deleted from a month whose archive is not verified in the same run.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum

import polars as pl

from swellchart.data.archive import (
    ArchiveCorrupt,
    ArchivedMonth,
    content_digest,
    decode_parquet,
    encode_parquet,
    merge_month,
    month_start,
    next_month,
    object_path,
    retention_cutoff,
    settled_before,
    sha256_hex,
)
from swellchart.data.archive_store import ArchiveStore
from swellchart.data.frame import Instrument
from swellchart.data.storage import (
    PARQUET_CONTENT_TYPE,
    ObjectExists,
    ObjectNotFound,
    ObjectStorage,
)
from swellchart.data.store import MarketReader
from swellchart.settings import DataSettings

log = logging.getLogger("swellchart.archive")

BUSY_NOTE = "another archive run changed this month's archive"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class MonthAction(StrEnum):  # Python only, not stored
    ARCHIVED = "archived"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class MonthReport:
    instrument: str
    month: date | None
    action: MonthAction
    rows: int = 0  # rows in the archive version
    deleted: int = 0  # 1m rows deleted from Postgres
    note: str = ""


@dataclass(frozen=True, slots=True)
class ArchiveRun:
    months: tuple[MonthReport, ...]
    compacted: tuple[date, ...] = ()
    compaction_busy: tuple[date, ...] = ()
    skipped: str | None = None  # "another archive run is in progress"


class OneMinuteArchiver:
    def __init__(
        self,
        store: ArchiveStore,
        storage: ObjectStorage,
        candles: MarketReader,
        *,
        settings: Callable[[], DataSettings],
        clock: Callable[[], datetime] = _utcnow,
        compaction_lock_timeout_s: float = 1.0,
    ) -> None:
        self._store = store
        self._storage = storage
        self._candles = candles
        self._settings = settings
        self._clock = clock
        self._lock_timeout = compaction_lock_timeout_s

    # Verification ---------------------------------------------------------------------------

    def verify(self, row: ArchivedMonth) -> pl.DataFrame:
        """Download the month's file and check it against its record; ObjectNotFound passes."""
        data = self._storage.get(row.object_path)
        if sha256_hex(data) != row.file_sha256:
            raise ArchiveCorrupt(f"{row.object_path}: stored bytes do not match their checksum")
        frame = decode_parquet(data, row.month)
        if frame.height != row.row_count or content_digest(frame) != row.content_sha256:
            raise ArchiveCorrupt(f"{row.object_path}: rows do not match their checksum")
        return frame

    # Run -------------------------------------------------------------------------------------

    def run(
        self,
        now: datetime | None = None,
        *,
        keys: Collection[str] | None = None,
        delete: bool = True,
        compact: bool = True,
        replace_corrupt: bool = False,
        quiet_minutes: int | None = None,
    ) -> ArchiveRun:
        """`quiet_minutes` replaces `data.archive_backfill_quiet_minutes` for this run; the
        backfill locks still keep it from deleting under a backfill that is running."""
        now = now or self._clock()
        s = self._settings()
        if quiet_minutes is not None:
            s = s.model_copy(update={"archive_backfill_quiet_minutes": quiet_minutes})
        cutoff = retention_cutoff(now, s.one_minute_days_in_postgres)
        limit = settled_before(now, s.archive_after_days)
        with self._store.run_lock() as held:
            if not held:
                return ArchiveRun((), skipped="another archive run is in progress")
            self._storage.check_bucket()
            instruments = self._candles.instruments()
            ids = {i.key: i.id for i in instruments}
            continuous = self._store.continuous_ids()
            reports: list[MonthReport] = []
            for inst in instruments:
                if keys is not None and inst.key not in keys:
                    continue
                guard = {inst.id} | {ids[k] for k in s.spike_peers.get(inst.key, []) if k in ids}
                if inst.id in continuous:
                    # A CME backfill step locks the continuous series and every contract; a
                    # contract first created during a step is only reached through the series.
                    guard.add(continuous[inst.id])
                reports.extend(
                    self._instrument(inst, limit, cutoff, guard, delete, replace_corrupt, s)
                )
            compacted: list[date] = []
            busy: list[date] = []
            if delete and compact:
                for month in self._store.months_to_compact(cutoff):
                    if not self._store.compact_month(month, lock_timeout_s=self._lock_timeout):
                        # A busy partition holds up every query that is not pruned away from it
                        # for the whole timeout: try no other tonight.
                        busy.append(month)
                        break
                    compacted.append(month)
        return ArchiveRun(tuple(reports), tuple(compacted), tuple(busy))

    def finish_compaction(
        self,
        *,
        tries: int = 40,
        wait_s: float = 15.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> tuple[tuple[date, ...], tuple[date, ...]]:
        """Compact what a run left because a partition was busy: (compacted, still left). Takes
        the run lock for each try; a try ends at the first busy partition, as `run` does. Gives
        up after `tries`: about 10 minutes of waiting, plus one lock wait per try."""
        cutoff = retention_cutoff(self._clock(), self._settings().one_minute_days_in_postgres)
        compacted: list[date] = []
        left = self._store.months_to_compact(cutoff)
        for attempt in range(tries):
            if not left:
                break
            if attempt:
                sleep(wait_s)
            with self._store.run_lock() as held:
                if not held:
                    continue
                for month in left:
                    if not self._store.compact_month(month, lock_timeout_s=self._lock_timeout):
                        break  # as in `run`: queuing for more locks holds up more queries
                    compacted.append(month)
            left = self._store.months_to_compact(cutoff)
        return tuple(compacted), tuple(left)

    def _instrument(
        self,
        inst: Instrument,
        limit: datetime,
        cutoff: datetime,
        guard: set[int],
        delete: bool,
        replace_corrupt: bool,
        s: DataSettings,
    ) -> list[MonthReport]:
        first = self._store.first_minute(inst.id)
        if first is None:
            return []
        reports: list[MonthReport] = []
        m = month_start(first)
        deleting = delete
        while m < limit:
            try:
                report = self._month(inst, m, cutoff, guard, deleting, replace_corrupt, s)
            except Exception as exc:
                log.exception("archiving %s %s failed", inst.key, m.date())
                report = MonthReport(
                    inst.key, m.date(), MonthAction.FAILED, note=f"{type(exc).__name__}: {exc}"
                )
            if report is not None:
                reports.append(report)
            if deleting and m < cutoff and self._rows_left(inst, m, cutoff):
                # Rows older than the cutoff are still here (a failed upload, a corrupt archive, a
                # skipped delete): deleting later months now would leave a week partly deleted
                # around the gap, which a rebuild of it would then cut. Archive, but delete
                # nothing more of this instrument tonight.
                log.warning(
                    "%s %s: rows older than the cutoff remain, no later month is deleted tonight",
                    inst.key,
                    m.date(),
                )
                deleting = False
            m = next_month(m)
        return reports

    def _rows_left(self, inst: Instrument, m: datetime, cutoff: datetime) -> bool:
        return self._store.count_minutes(inst.id, m, min(next_month(m), cutoff)) > 0

    def _month(
        self,
        inst: Instrument,
        m: datetime,
        cutoff: datetime,
        guard: set[int],
        delete: bool,
        replace_corrupt: bool,
        s: DataSettings,
    ) -> MonthReport | None:
        day = m.date()
        live = self._store.read_minutes(inst.id, m, next_month(m))
        if live.is_empty():
            return None
        row = self._store.archived_month(inst.id, day)  # after `live`, as the reader does
        must_delete = delete and m < cutoff

        def report(action: MonthAction, rows: int, deleted: int = 0, note: str = "") -> MonthReport:
            return MonthReport(inst.key, day, action, rows, deleted, note)

        if (
            row is not None
            and row.deleted_before is None
            and not must_delete
            and content_digest(live) == row.content_sha256
        ):
            return report(MonthAction.UNCHANGED, row.row_count)

        archived: pl.DataFrame | None = None
        unusable = False
        if row is not None:
            try:
                archived = self.verify(row)
            except (ArchiveCorrupt, ObjectNotFound) as exc:
                if row.deleted_before is not None and not replace_corrupt:
                    log.error("%s %s: archive unusable: %s", inst.key, day, exc)
                    return report(
                        MonthAction.FAILED,
                        row.row_count,
                        note=(
                            "archive corrupt or missing and part of the month exists only in it: "
                            "re-backfill the month, then run "
                            f"swellchart-archive run {inst.key} --replace-corrupt"
                        ),
                    )
                log.warning("%s %s: archive unusable, rewriting it: %s", inst.key, day, exc)
                unusable = True

        merged = merge_month(archived, live)
        if unusable and row is not None and not _covers_old_row(merged, row):
            log.error("%s %s: rebuilt month is smaller than the damaged archive", inst.key, day)
            return report(
                MonthAction.FAILED,
                row.row_count,
                note=(
                    f"the month in Postgres ({merged.height} rows from "
                    f"{merged.item(0, 'ts_open'):%Y-%m-%d %H:%M}) does not cover the damaged "
                    f"archive ({row.row_count} rows from {row.first_ts:%Y-%m-%d %H:%M}): "
                    "re-backfill the month first; the damaged file is kept"
                ),
            )
        digest = content_digest(merged)
        if row is not None and archived is not None and digest == row.content_sha256:
            content, current, action = archived, row, MonthAction.UNCHANGED
        else:
            written = self._write(inst, m, merged, digest, row, old_unusable=unusable)
            if isinstance(written, MonthReport):
                return written
            action = MonthAction.ARCHIVED if row is None else MonthAction.UPDATED
            content, current = written
        if not must_delete:
            return report(action, current.row_count)
        outcome = self._store.delete_archived(
            inst.id,
            day,
            content_sha256=current.content_sha256,
            content=content,
            before=min(next_month(m), cutoff),
            guard_ids=sorted(guard),
            quiet_minutes=s.archive_backfill_quiet_minutes,
        )
        if outcome.skipped:
            log.info("%s %s: delete skipped: %s", inst.key, day, outcome.skipped)
            if action is MonthAction.UNCHANGED:
                action = MonthAction.SKIPPED
        return report(action, current.row_count, outcome.deleted, outcome.skipped or "")

    def _write(
        self,
        inst: Instrument,
        m: datetime,
        merged: pl.DataFrame,
        digest: str,
        row: ArchivedMonth | None,
        *,
        old_unusable: bool = False,
    ) -> tuple[pl.DataFrame, ArchivedMonth] | MonthReport:
        """Upload a new version, download and check it, record it. A report when it did not work."""
        day = m.date()
        path = object_path(inst.key, day, digest)
        data = encode_parquet(merged)
        created = True
        try:
            self._storage.put(path, data, content_type=PARQUET_CONTENT_TYPE)
        except ObjectExists:
            created = False  # a retry or a crash left it: check it below
        try:
            content, downloaded = self._fetch_verified(path, digest, merged.height, m)
            if created and sha256_hex(downloaded) != sha256_hex(data):
                raise ArchiveCorrupt(f"{path}: downloaded bytes differ from the uploaded ones")
        except (ArchiveCorrupt, ObjectNotFound) as exc:
            if created:
                self._storage.delete([path])  # ours
                log.error("%s %s: upload did not verify: %s", inst.key, day, exc)
                return MonthReport(
                    inst.key, day, MonthAction.FAILED, note=f"upload did not verify: {exc}"
                )
            self._quarantine(path)  # a bad leftover: keep it for inspection
            log.warning("%s %s: leftover object was bad, uploading again: %s", inst.key, day, exc)
            self._storage.put(path, data, content_type=PARQUET_CONTENT_TYPE)
            created = True
            try:
                content, downloaded = self._fetch_verified(path, digest, merged.height, m)
            except (ArchiveCorrupt, ObjectNotFound) as again:
                self._storage.delete([path])
                return MonthReport(
                    inst.key, day, MonthAction.FAILED, note=f"upload did not verify: {again}"
                )
        ts = merged["ts_open"]
        new = ArchivedMonth(
            instrument_id=inst.id,
            month=day,
            object_path=path,
            row_count=merged.height,
            first_ts=ts.min(),  # type: ignore[arg-type]
            last_ts=ts.max(),  # type: ignore[arg-type]
            byte_size=len(downloaded),
            file_sha256=sha256_hex(downloaded),
            content_sha256=digest,
            verified_at=self._clock(),
            deleted_before=row.deleted_before if row else None,
        )
        if not self._store.save_archive(new, replaces=row.content_sha256 if row else None):
            current = self._store.archived_month(inst.id, day)
            if created and (current is None or current.object_path != path):
                self._storage.delete([path])
            return MonthReport(inst.key, day, MonthAction.SKIPPED, note=BUSY_NOTE)
        if row is not None and row.object_path != path:
            try:
                if old_unusable:
                    self._quarantine(row.object_path)
                else:
                    self._storage.delete([row.object_path])
            except Exception:
                log.warning("could not remove the old object %s", row.object_path, exc_info=True)
        return content, new

    def _quarantine(self, path: str) -> None:
        """Move a damaged object to `corrupt/` (never delete the only copy of anything)."""
        try:
            data = self._storage.get(path)
        except ObjectNotFound:
            self._storage.delete([path])
            return
        with contextlib.suppress(ObjectExists):
            self._storage.put(
                f"corrupt/{path}.{sha256_hex(data)[:8]}", data, content_type=PARQUET_CONTENT_TYPE
            )
        self._storage.delete([path])

    def _fetch_verified(
        self, path: str, digest: str, height: int, m: datetime
    ) -> tuple[pl.DataFrame, bytes]:
        data = self._storage.get(path)
        frame = decode_parquet(data, m.date())
        if frame.height != height or content_digest(frame) != digest:
            raise ArchiveCorrupt(f"{path}: downloaded rows do not match what was uploaded")
        return frame, data


def _covers_old_row(merged: pl.DataFrame, row: ArchivedMonth) -> bool:
    """A rewrite of a damaged archive must not hold fewer rows or start later than the record."""
    return merged.height >= row.row_count and bool(merged.item(0, "ts_open") <= row.first_ts)
