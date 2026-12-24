"""purge-member without a database: argument guards, fixed output and the member key. The delete,
the rollback and the re-ingest are in test_purge_member_integration.py."""

import re

import pytest

from gcwrapped import purge_member
from gcwrapped.cli import build_parser
from gcwrapped.load import LoadResult
from serve_support import member_key as dbt_member_key

KEY = "0123456789abcdef0123456789abcdef"


def _must_not_start() -> None:
    pytest.fail("the database was started")


def _result(confirmed: bool) -> purge_member.PurgeMemberResult:
    return purge_member.PurgeMemberResult(KEY, 3, 2, 4, 5, confirmed)


def test_confirm_is_opt_in() -> None:
    parser = build_parser()
    assert parser.parse_args(["purge-member", "--member", KEY]).confirm is False
    assert parser.parse_args(["purge-member", "--member", KEY, "--confirm"]).confirm is True


@pytest.mark.parametrize("value", ["", "SENTINELNAME", KEY.upper(), KEY + "0", KEY + "\n"])
def test_a_bad_member_is_refused_before_anything_starts_and_never_echoed(
    value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert purge_member.run(value, confirm=True, start_db=_must_not_start) == 1
    out = capsys.readouterr().out
    assert out == "purge-member: refused: MEMBER must be a member id from the invite file\n"


def test_synthetic_refuses_every_other_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(purge_member, "database_url", lambda: "postgresql://u@h/gcw_ci")
    assert purge_member.run(KEY, confirm=True, synthetic=True, start_db=_must_not_start) == 1
    assert capsys.readouterr().out == "purge-member: refused: SYNTHETIC=1 runs on gcw_dev only\n"


def test_an_unknown_database_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(purge_member, "database_url", lambda: "postgresql://u@h/SENTINELDB")
    assert purge_member.run(KEY, start_db=_must_not_start) == 1
    out = capsys.readouterr().out
    assert out == "purge-member: failed at database (UnexpectedDatabaseError)\n"


@pytest.mark.parametrize("confirmed", [False, True])
def test_every_line_has_its_fixed_shape(confirmed: bool) -> None:
    lines = purge_member.render("gcw_dev", _result(confirmed))
    for line, shape in zip(lines, purge_member.SHAPES, strict=True):
        assert re.fullmatch(shape, line)
    assert f"mode: {'confirmed' if confirmed else 'dry run'}" in lines
    assert purge_member.LEDGER_LINE in lines


def test_a_line_that_breaks_its_shape_is_not_printed() -> None:
    with pytest.raises(purge_member.ShapeError):
        purge_member.render("SENTINELDB", _result(False))


def test_the_member_key_is_the_one_the_warehouse_uses() -> None:
    assert purge_member.member_key("111", "Ana") == dbt_member_key("111", "Ana")


def test_purged_rows_are_not_counted_as_duplicates() -> None:
    result = LoadResult(load_id=1, rows_parsed=10, rows_inserted=4, rows_purged=2)
    assert result.duplicates_skipped == 4
