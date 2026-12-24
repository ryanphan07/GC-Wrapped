"""`make usage-record`: the wording, the refusals and what git and gh are asked to do. The counts
come from the real `usage.summarize` over planted links and page loads; only the database read is
replaced (test_usage_record_integration.py runs the real one)."""

import importlib.util
import json
from datetime import UTC, datetime, timedelta

import pytest

from gcwrapped import docker
from gcwrapped.serve import commands, usage, usage_record
from usage_record_support import ROOT, Repos, repos

__all__ = ["repos"]  # a fixture, used by name

START = datetime(2026, 12, 1, 11, 6, 6, tzinfo=UTC)
BRANCH = "usage-record-2026-12-01"


def _read(members: int, returning: int = 0, over: bool = True) -> usage.Read:
    """`members` people who loaded a page in days 1-7, `returning` of them again in days 8-14."""
    links = [usage.Link(0, "owner", START)]
    links += [usage.Link(n, f"person {n}", START) for n in range(1, members + 3)]
    events = [usage.Event(0, "wrapped", START)]  # the owner is not counted
    for n in range(1, members + 1):
        events.append(usage.Event(n, "wrapped", START + timedelta(days=1)))
        if n <= returning:
            events.append(usage.Event(n, "activity", START + timedelta(days=8)))
    events.append(usage.Event(None, None, START))
    counted = usage.summarize(START, "owner", links, events)
    return usage.Read(counted, START, START + usage.WINDOW, over)


@pytest.fixture
def counts(repos: Repos, monkeypatch: pytest.MonkeyPatch) -> dict[str, usage.Read]:
    held = {"read": _read(6, 3)}
    monkeypatch.setattr(commands, "_database", lambda synthetic: "postgresql://localhost/gcw_test")
    monkeypatch.setattr(docker, "start_database", lambda: None)
    monkeypatch.setattr(usage, "read", lambda url, owner: held["read"])
    monkeypatch.setenv("GCW_OWNER_MEMBER", "0" * 32)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    return held


def _record(members: int, returning: int = 0, synthetic: bool = False) -> usage_record.Record:
    return usage_record.Record(
        _read(members, returning), START.date() + timedelta(days=20), "abc1234", synthetic
    )


def test_nobody_opened_it_is_said_as_that() -> None:
    record = _record(0)
    assert "| No member loaded a page; links issued: 2. 14 days" in usage_record.readme_row(record)
    assert "nobody but the owner loaded a page; links issued 2" in usage_record.metrics_row(record)
    assert "%" not in usage_record.readme_row(record) + usage_record.metrics_row(record)
    first, second = usage_record.resume_lines(record)
    assert "no member loaded a page" in first
    assert second.endswith("links issued: 2, page loads in 14 days: 0.")


def test_one_member_is_a_count_without_a_percentage() -> None:
    record = _record(1, 1)
    row = usage_record.readme_row(record)
    assert "1 member loaded a page; 1 in days 1-7, 1 in days 8-14; page loads: 2; " in row
    assert "%" not in row + usage_record.metrics_row(record)


def test_percentages_start_at_five_active_members_and_round_down() -> None:
    assert "%" not in usage_record.readme_row(_record(4, 4))
    record = _record(6, 4)  # 66.7%
    assert "4 in days 8-14 (66%)" in usage_record.readme_row(record)
    assert "days 8-14 4 (66%)" in usage_record.metrics_row(record)


def test_synthetic_rows_say_so() -> None:
    record = _record(6, 3, synthetic=True)
    assert usage_record.metrics_row(record).startswith("| SYNTHETIC: ")
    assert "| SYNTHETIC: 6 members" in usage_record.readme_row(record)
    assert all(line.startswith("SYNTHETIC: ") for line in usage_record.resume_lines(record))


def test_an_open_window_refuses_and_touches_nothing(
    repos: Repos, counts: dict[str, usage.Read], capsys: pytest.CaptureFixture[str]
) -> None:
    counts["read"] = _read(6, over=False)
    assert usage_record.run() == 1
    assert f"usage-record: refused: {commands.WINDOW_OPEN}" in capsys.readouterr().out
    assert list(repos.temp.iterdir()) == []
    assert not repos.gh_log.exists()


def test_the_pull_request_appends_the_rows_and_passes_pr_guard(
    repos: Repos, counts: dict[str, usage.Read], capsys: pytest.CaptureFixture[str]
) -> None:
    assert usage_record.run() == 0
    out = capsys.readouterr().out
    assert "pull request: https://github.com/someone/somewhere/pull/7" in out
    assert "resume line 1: " in out and "resume line 2: " in out
    assert repos.branches() == ["main", BRANCH]
    assert list(repos.temp.glob("gcw-usage-record-*")) == []
    args = repos.gh_log.read_text(encoding="utf-8").splitlines()
    assert args[:6] == ["pr", "create", "--base", "main", "--head", BRANCH]

    changed = repos.git("diff", "--numstat", f"main..{BRANCH}", at=repos.origin)
    stats = {name: (added, removed) for added, removed, name in map(str.split, changed.split("\n"))}
    assert stats == {"METRICS.md": ("1", "0"), "README.md": ("1", "0"), "docs/plan.md": ("1", "1")}
    metrics = repos.git("show", f"{BRANCH}:METRICS.md", at=repos.origin)
    assert metrics.splitlines()[-1].startswith("| Real serve-mode usage")
    table = repos.git("show", f"{BRANCH}:README.md", at=repos.origin).split("Results at a glance")[
        1
    ]
    assert "| [Usage](METRICS.md#usage) | 6 members" in table.split("Everything runs")[0]

    spec = importlib.util.spec_from_file_location("guard", ROOT / ".github/scripts/pr_guard.py")
    assert spec is not None and spec.loader is not None
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    config = json.loads((ROOT / guard.CONFIG).read_text(encoding="utf-8"))
    repos.git("fetch", "--quiet", "origin")
    assert (
        guard.check(repos.checkout, "origin/main", f"origin/{BRANCH}", config)["violations"] == []
    )


def test_a_second_run_refuses_while_waiting_and_after_the_merge(
    repos: Repos, counts: dict[str, usage.Read], capsys: pytest.CaptureFixture[str]
) -> None:
    refusal = f"usage-record: refused: {commands.ALREADY_RECORDED}"
    assert usage_record.run() == 0
    assert usage_record.run() == 1
    assert refusal in capsys.readouterr().out
    repos.git("branch", "-f", "main", BRANCH, at=repos.origin)  # merged,
    repos.git("branch", "-D", BRANCH, at=repos.origin)  # and the branch deleted on both sides
    repos.git("branch", "-D", BRANCH)
    assert usage_record.run() == 1
    assert refusal in capsys.readouterr().out


def test_no_keeps_nothing_and_can_be_run_again(
    repos: Repos, counts: dict[str, usage.Read], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert usage_record.run() == 0
    assert repos.branches() == ["main"]
    assert repos.git("branch", "--list", BRANCH) == ""
    assert list(repos.temp.glob("gcw-usage-record-*")) == []
    assert not repos.gh_log.exists()
    assert usage_record.run() == 0


@pytest.mark.parametrize("synthetic", [False, True])
def test_no_pr_and_synthetic_leave_a_committed_worktree_and_push_nothing(
    repos: Repos,
    counts: dict[str, usage.Read],
    capsys: pytest.CaptureFixture[str],
    synthetic: bool,
) -> None:
    assert usage_record.run(synthetic=synthetic, open_pr=synthetic) == 0
    (tree,) = repos.temp.glob("gcw-usage-record-*/tree")
    assert f"worktree: {tree}" in capsys.readouterr().out
    assert repos.git("status", "--porcelain", at=tree) == ""
    assert repos.git("log", "-1", "--format=%s", at=tree) == usage_record.TITLE
    assert repos.branches() == ["main"]
    assert not repos.gh_log.exists()


def test_a_dirty_checkout_on_another_branch_is_left_as_it_was(
    repos: Repos, counts: dict[str, usage.Read]
) -> None:
    repos.git("switch", "--quiet", "-c", "work")
    (repos.checkout / "METRICS.md").write_text("half an edit\n", encoding="utf-8")
    (repos.checkout / "new.txt").write_text("untracked\n", encoding="utf-8")
    before = repos.state()
    assert usage_record.run() == 0
    assert repos.state() == before
    assert (repos.checkout / "METRICS.md").read_text(encoding="utf-8") == "half an edit\n"
    pushed = repos.git("show", f"{BRANCH}:METRICS.md", at=repos.origin)
    assert "half an edit" not in pushed


def test_a_failed_gh_keeps_the_commit_and_says_how_to_finish(
    repos: Repos,
    counts: dict[str, usage.Read],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GH_FAILS", "1")
    assert usage_record.run() == 1
    out = capsys.readouterr().out
    assert "usage-record: failed at pull request (CalledProcessError)" in out
    assert "finish by hand: cd " in out
    (tree,) = repos.temp.glob("gcw-usage-record-*/tree")
    assert repos.git("log", "-1", "--format=%s", at=tree) == usage_record.TITLE


def test_a_document_without_its_section_leaves_no_branch(
    repos: Repos, counts: dict[str, usage.Read], capsys: pytest.CaptureFixture[str]
) -> None:
    (repos.checkout / "README.md").write_text("no table\n", encoding="utf-8")
    repos.git("commit", "--quiet", "-am", "drop the table")
    repos.git("push", "--quiet", "origin", "main")
    assert usage_record.run() == 1
    assert "failed at documents (DocumentChanged)" in capsys.readouterr().out
    assert repos.git("branch", "--list", BRANCH) == ""


def test_the_dev_database_is_not_recorded_as_real(
    repos: Repos,
    counts: dict[str, usage.Read],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(commands, "_database", lambda synthetic: "postgresql://localhost/gcw_dev")
    assert usage_record.run() == 1
    assert commands.SYNTHETIC_DATA in capsys.readouterr().out
    assert not repos.gh_log.exists()
