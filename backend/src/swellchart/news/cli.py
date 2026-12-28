"""`swellchart-data news`: look at the feeds, how reading them goes, and export the headlines.

    uv run swellchart-data news check --titles         # ask each source once, no database
    uv run swellchart-data news status
    uv run swellchart-data news relabel --dry-run     # after the rules changed
    uv run swellchart-data news export --out news.parquet --start 2026-12-01

`relabel` recomputes what each stored headline is about and its topic, and nothing else; with
`--dry-run` it shows the first 50 changes and writes nothing. `export`
is read-only and holds every version of the feeds' headlines, relevant or not, with both times;
`tree` items are left out. The range is on
`received_at`, start included, end not. A CSV puts an apostrophe before a text that a spreadsheet
would run as a formula; Parquet keeps the exact text. Exit codes: 0 done, 1 a run failed, 2 usage.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
import polars as pl

from swellchart.domain import NewsSource
from swellchart.news.fetch import SourceProblem, read_feed
from swellchart.news.job import usable_items
from swellchart.news.model import Labels, Row, SourceState
from swellchart.news.sources import FEEDS, SOURCES, SourceSpec, spec_of, trouble
from swellchart.news.store import NewsStore, PostgresNewsStore
from swellchart.news.topics import label
from swellchart.news.tree.state import tree_state

_TIME = pl.Datetime("us", "UTC")
_SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "id": pl.Int64,
    "source": pl.String,
    "item_key": pl.String,
    "version": pl.Int16,
    "title": pl.String,
    "summary": pl.String,
    "link": pl.String,
    "published_at": _TIME,
    "received_at": _TIME,
    "seen_after": _TIME,
    "live": pl.Boolean,
    "listed_at": _TIME,
    "about": pl.String,
    "topic": pl.String,
}
_SHOWN = 50  # changed rows a dry run of `relabel` prints


@dataclass
class NewsCliDeps:
    store: Callable[[], NewsStore]
    transport: Callable[[], httpx.AsyncBaseTransport | None]
    clock: Callable[[], datetime]


def default_news_deps() -> NewsCliDeps:
    from swellchart.data.backfill import utcnow

    return NewsCliDeps(PostgresNewsStore, lambda: None, utcnow)


def add_news_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    when: Callable[[str], datetime],
) -> None:
    news = commands.add_parser(
        "news",
        help="news headlines: check the feeds, status, export",
        description="News headlines. Exit codes: 0 done, 1 a run failed, 2 usage.",
    )
    sub = news.add_subparsers(dest="news_command", required=True)
    check = sub.add_parser("check", help="ask each source once (no database)")
    check.add_argument("keys", nargs="*", metavar="KEY")
    check.add_argument("--titles", action="store_true", help="print each title with its labels")
    tree = sub.add_parser(
        "tree-check", help="listen to Tree News and say what arrives (no database)"
    )
    tree.add_argument("--minutes", type=float, default=10.0)
    tree.add_argument("--sample", type=Path, help="also write some raw messages to this file")
    forget = sub.add_parser("tree-forget", help="delete everything stored from Tree News")
    forget.add_argument("--yes", action="store_true", help="really delete")
    sub.add_parser("status", help="last read, newest headline and trouble per source")
    relabel = sub.add_parser("relabel", help="apply today's rules to the stored labels")
    relabel.add_argument("--dry-run", action="store_true", help="show the changes, write nothing")
    export = sub.add_parser(
        "export",
        help="write the stored headlines to a file (read-only)",
        description="Parquet keeps the exact text. A CSV puts an apostrophe before a text that "
        "starts with =, +, -, @, a tab or a carriage return, so no spreadsheet runs it.",
    )
    export.add_argument("--out", required=True, type=Path, help=".parquet or .csv")
    export.add_argument("--start", type=when, help="received at or after")
    export.add_argument("--end", type=when, help="received before")


def _usage(message: str) -> int:
    print(f"swellchart-data: {message}", file=sys.stderr)
    return 2


def run_news(args: argparse.Namespace, deps: NewsCliDeps) -> int:
    if args.news_command == "check":
        return _check(deps, args)
    if args.news_command == "status":
        return _status(deps)
    if args.news_command == "tree-check":
        return _tree_check(args)
    if args.news_command == "tree-forget":
        return _tree_forget(deps, args.yes)
    if args.news_command == "relabel":
        return _relabel(deps, args.dry_run)
    return _export(deps, args)


def _check(deps: NewsCliDeps, args: argparse.Namespace) -> int:
    specs: list[SourceSpec] = []
    for key in args.keys:
        spec = next((s for s in SOURCES if s.key.value == key), None)
        if spec is None:
            return _usage(f"no news source {key}")
        specs.append(spec)
    failed = False
    for spec in specs or SOURCES:
        try:
            fetched = read_feed(spec, transport=deps.transport())
            assert fetched is not None  # noqa: S101 - no condition was sent
            usable = usable_items(fetched.body, spec)
        except SourceProblem as problem:
            failed = True
            print(f"{spec.key.value}: FAILED: {problem.error.value}: {problem.note}")
            continue
        times = [i.published_at for i in usable.items if i.published_at is not None]
        newest = f"{max(times):%Y-%m-%d %H:%M}Z" if times else "no time given"
        left = f", {usable.left_out} left out" if usable.left_out else ""
        print(f"{spec.key.value}: {len(usable.items)} items{left}, newest {newest}")
        if args.titles:
            for item in usable.items:
                labels = label(spec.key, item.title)
                print(f"  {_named(labels)} {item.title}")
    return 1 if failed else 0


def _tree_check(args: argparse.Namespace) -> int:
    from swellchart.env import WorkerSecrets
    from swellchart.news.tree.check import run_check  # websockets: only when asked

    if not 0 < args.minutes <= 60:
        return _usage("--minutes must be above 0 and at most 60")
    sample: Path | None = None if args.sample is None else args.sample.expanduser()
    if sample is not None and (sample.exists() or not sample.parent.is_dir()):
        return _usage(f"{sample} exists already or has no directory")
    secret = WorkerSecrets().tree_news_api_key
    key = None if secret is None else secret.get_secret_value().strip() or None
    return run_check(args.minutes, key=key, sample=sample)


def _at(ts: datetime | None) -> str:
    return "never" if ts is None else f"{ts:%Y-%m-%d %H:%M}Z"


def _status(deps: NewsCliDeps) -> int:
    store, now = deps.store(), deps.clock()
    states, newest = store.states(), store.newest()
    for key in FEEDS:
        state, spec = states.get(key), spec_of(key)
        parts = [
            f"{key.value}: last read {_at(state.read_at if state else None)}",
            f"newest headline {_at(newest.get(key))}",
        ]
        if spec is None:
            parts.append("not read any more")
        else:
            found = trouble(spec, state, newest.get(key), now)
            parts.append("ok" if found is None else found.value)
        if state is not None and state.error is not None:
            parts.append(f"{state.error.value}: {state.error_note} ({state.failures} in a row)")
        if state is not None and spec is not None:
            parts.append(f"next try {_at(state.next_try_at)}")
        print("; ".join(parts))
    _tree_status(states, store.newest([NewsSource.TREE]).get(NewsSource.TREE), now)
    return 0


def _tree_status(
    states: Mapping[NewsSource, SourceState], newest: datetime | None, now: datetime
) -> None:
    """Nothing while the connection never ran."""
    if (state := states.get(NewsSource.TREE)) is None:
        return
    if state.switched_off:
        print(f"tree: switched off; newest item {_at(newest)}")
        return
    found, since = tree_state(state, newest, now)
    parts = [f"tree: {found.value}" + ("" if since is None else f" since {_at(since)}")]
    parts += [f"last heard {_at(state.read_at)}", f"newest item {_at(newest)}"]
    if state.error is not None:
        parts.append(f"{state.error_note} ({state.failures} in a row)")
        parts.append(f"next try {_at(state.next_try_at)}")
    print("; ".join(parts))


def _tree_forget(deps: NewsCliDeps, yes: bool) -> int:
    if not yes:
        return _usage("tree-forget deletes every Tree News item for good: add --yes")
    print(f"{deps.store().forget()} Tree News rows deleted, and its connection state")
    print("Their text in stored alerts is removed too; messages already in Telegram chats stay.")
    print("While TREE_NEWS_ENABLED is on, the worker goes on storing new items.")
    return 0


def _labels_now(source: NewsSource, title: str) -> Labels | None:
    # A source that was taken out keeps its labels: its own rules went with it. So does `tree`,
    # which has no feed rules here: its labels go with `held_back`, which these rules do not know.
    return None if spec_of(source) is None else label(source, title)


def _named(row: Row | Labels) -> str:
    return f"[{','.join(a.value for a in row.about) or '-'} | {row.topic.value}]"


def _relabel(deps: NewsCliDeps, dry_run: bool) -> int:
    changes = deps.store().relabel(_labels_now, dry_run=dry_run)
    if dry_run:
        for old, new in changes[:_SHOWN]:
            print(f"  {_named(old)} -> {_named(new)} {old.title}")
        if len(changes) > _SHOWN:
            print(f"  and {len(changes) - _SHOWN} more")
    print(f"{'dry run: ' if dry_run else ''}{len(changes)} headline versions with new labels")
    return 0


# What a spreadsheet would read as the start of a formula.
_FORMULA = r"^([=+\-@\t\r])"


def _record(row: Row) -> dict[str, object]:
    return {
        "id": row.id,
        "source": row.source.value,
        "item_key": row.key,
        "version": row.version,
        "title": row.title,
        "summary": row.summary,
        "link": row.link,
        "published_at": row.published_at,
        "received_at": row.received_at,
        "seen_after": row.seen_after,
        "live": row.live,
        "listed_at": row.listed_at,
        "about": "|".join(a.value for a in row.about),
        "topic": row.topic.value,
    }


def _export(deps: NewsCliDeps, args: argparse.Namespace) -> int:
    out: Path = args.out.expanduser()
    if out.suffix not in (".parquet", ".csv"):
        return _usage("--out must end in .parquet or .csv")
    if out.exists():
        return _usage(f"{out} exists already")
    rows = deps.store().rows(args.start, args.end)
    frame = pl.DataFrame([_record(r) for r in rows], schema=_SCHEMA)
    try:
        if out.suffix == ".parquet":
            frame.write_parquet(out)
        else:
            frame.with_columns(pl.col(pl.String).str.replace(_FORMULA, "'${1}")).write_csv(out)
    except OSError as exc:
        print(f"swellchart-data: {out}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    print(f"{len(rows)} headline versions written to {out}")
    return 0
