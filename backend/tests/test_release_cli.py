"""`swellchart-data releases`."""

from __future__ import annotations

import io
from pathlib import Path

import httpx
import pytest

from swellchart.data_cli import main
from swellchart.domain import ReleaseEvent
from swellchart.releases.cli import ReleasesCliDeps
from swellchart.releases.fetch import SOURCES
from swellchart.releases.store import MemoryReleaseStore
from tests.test_release_jobs import CPI, FIXTURES, NOW, Clock, Sites


class Cli:
    def __init__(self) -> None:
        self.store = MemoryReleaseStore()
        self.sites = Sites()

        def client() -> httpx.Client:  # each command closes its own
            return httpx.Client(transport=httpx.MockTransport(self.sites.handle))

        self.deps = ReleasesCliDeps(self.store, client, None, Clock())

    def __call__(self, *argv: str) -> int:
        return main(["releases", *argv], releases_deps=lambda: self.deps)


def test_load_a_saved_page(capsys: pytest.CaptureFixture[str]) -> None:
    cli = Cli()
    assert cli("load", "cpi", str(FIXTURES / "cpi.html")) == 0
    out = capsys.readouterr().out
    assert "cpi (CPI): 4 added, 0 changed, 0 removed" in out
    assert out.endswith("loaded\n")
    assert "added 2027-01-13 08:30 New York (2027-01-13 13:30 UTC)" in out
    assert len(cli.store.releases(NOW)) == 4
    assert cli.store.sources()[CPI].read_at == NOW


def test_load_pasted_text_from_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    text = (
        b"Consumer Price Index\nJan. 13, 2027 08:30 AM\nFeb. 10, 2027 08:30 AM\n"
        b"Mar. 10, 2027 08:30 AM\n"
    )
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(text)))
    assert Cli()("load", "cpi", "-") == 0
    assert "3 added" in capsys.readouterr().out


@pytest.mark.parametrize(
    "content", [b"Access Denied", b"x" * 2_000_001, None], ids=["wrong", "large", "missing"]
)
def test_a_file_that_cannot_be_loaded(
    content: bytes | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli = Cli()
    path = tmp_path / "page.html"
    if content is not None:
        path.write_bytes(content)
    assert cli("load", "cpi", str(path)) == 1
    err = capsys.readouterr().err
    if content is None:
        assert err.count("\n") == 1
    else:
        assert err.count("\n") == 2
        assert SOURCES[1].url in err
    assert cli.store.sources() == {}


def page(*days: str) -> str:
    return "Consumer Price Index\n" + "".join(f"{day} 08:30 AM\n" for day in days)


def test_a_cut_page_needs_the_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli = Cli()
    full, cut = tmp_path / "full.txt", tmp_path / "cut.txt"
    full.write_text(
        page("Feb. 10, 2027", "Mar. 10, 2027", "Jun. 10, 2027", "Jul. 9, 2027", "Aug. 10, 2027")
    )
    cut.write_text(page("Feb. 11, 2027", "Mar. 10, 2027", "Jun. 10, 2027"))
    assert cli("load", "cpi", str(full)) == 0
    capsys.readouterr()
    assert cli("load", "cpi", str(cut)) == 1
    err = capsys.readouterr().err
    assert "would remove 3 coming CPI dates and add 1" in err
    assert "2027-07-09 08:30 New York" in err
    assert "--allow-removals. The CPI page: https://www.bls.gov/" in err
    assert len(cli.store.releases(NOW)) == 5
    assert cli("load", "cpi", str(cut), "--allow-removals") == 0
    out = capsys.readouterr().out
    assert "cpi (CPI): 0 added, 1 changed, 2 removed" in out
    assert "changed 2027-02-10 08:30" in out
    assert len(cli.store.releases(NOW)) == 3


def test_an_old_page_is_not_loaded(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cli = Cli()
    old = tmp_path / "old.txt"
    old.write_text(page("Jan. 13, 2025", "Feb. 12, 2025", "Mar. 12, 2025"))
    assert cli("load", "cpi", str(old)) == 1
    err = capsys.readouterr().err
    assert "no date after today" in err
    assert SOURCES[1].url in err
    assert cli.store.sources() == {}


def test_load_says_which_row_and_warns_of_a_date_without_a_time(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli = Cli()
    path = tmp_path / "page.txt"
    good = ("Jan. 13, 2027", "Feb. 10, 2027", "Mar. 10, 2027")
    path.write_text(page(*good) + "Apr. 13 2027 08:30 AM\n")
    assert cli("load", "cpi", str(path)) == 1
    err = capsys.readouterr().err
    assert "Apr. 13 2027 08:30 AM" in err
    assert cli.store.sources() == {}
    assert "Paste the page's heading and its table as text" in err
    path.write_text(page(*good) + "Apr. 13, 2027 TBD\n")
    assert cli("load", "cpi", str(path)) == 0
    assert "a date without a time was not stored" in capsys.readouterr().err


def test_read_and_status(capsys: pytest.CaptureFixture[str]) -> None:
    cli = Cli()
    assert cli("status") == 0
    assert "never tried" in capsys.readouterr().out
    cli.sites.refusing = {SOURCES[1].url}
    assert cli("read") == 1
    assert "cpi could not be read (refused: HTTP 403)" in capsys.readouterr().err
    assert cli("read", ReleaseEvent.FOMC_STATEMENT.value) == 0
    capsys.readouterr()
    assert cli("status") == 0
    out = capsys.readouterr().out
    assert "last try: 2026-12-25 12:00 UTC, refused" in out
    assert "next: 2027-01-27 14:00 New York (2027-01-27 19:00 UTC)" in out
    assert "no coming date is stored" in out
