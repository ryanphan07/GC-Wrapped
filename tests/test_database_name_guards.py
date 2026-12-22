"""Consent commands and the Ask page refuse a database that is not one of this project's, before
anything is started or connected."""

from collections.abc import Callable, Iterator

import pytest

from gcwrapped import ledger
from gcwrapped.config import get_database_settings
from gcwrapped.dashboard import ask
from gcwrapped.metrics import UnexpectedDatabaseError

OTHER = "sentinel_other"


@pytest.fixture
def other_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DATABASE_URL", f"postgresql://u:p@localhost:5432/{OTHER}")
    monkeypatch.setenv("GCW_DB_NAME", OTHER)
    monkeypatch.setenv("POSTGRES_USER", "u")
    monkeypatch.setenv("POSTGRES_PASSWORD", "sentinel-password")
    monkeypatch.setenv("GCW_ASK_PASSWORD", "sentinel-password")
    get_database_settings.cache_clear()
    yield
    get_database_settings.cache_clear()


def _must_not_start() -> None:
    pytest.fail("a service was started for a refused database")


@pytest.mark.parametrize(
    ("command", "run"),
    [
        ("consent-load", lambda: ledger.run_load(_must_not_start)),
        ("consent-template", ledger.run_template),
    ],
)
def test_consent_commands_refuse_an_unknown_database(
    other_database: None,
    capsys: pytest.CaptureFixture[str],
    command: str,
    run: Callable[[], int],
) -> None:
    assert run() == 1
    assert capsys.readouterr().out == f"{command}: failed at database (UnexpectedDatabaseError)\n"


def test_the_ask_page_refuses_an_unknown_database(other_database: None) -> None:
    with pytest.raises(UnexpectedDatabaseError):
        ask.database_url()
