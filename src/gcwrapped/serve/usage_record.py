"""`make usage-record ENV_FILE=<file>` (`gcw usage-record`): the finished usage window's counts as a
pull request against METRICS.md "Usage", README.md "Results at a glance" (D164) and docs/plan.md.

The counts come from `usage.read`, the ones `usage-summary` prints (D155); every sentence is fixed
here and takes only numbers, UTC times and a commit id, so no name, member id, chat name or link
can reach a file, the commit message or the pull request. The files are edited in a new git
worktree of origin/main: the caller's checkout is not touched.

SYNTHETIC=1 means gcw_dev only, rows labelled SYNTHETIC, and never a push or a pull request.
"""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from gcwrapped import docker
from gcwrapped.db import database_name
from gcwrapped.serve import commands, usage

GIT_ROOT = commands.REPO_ROOT
TIMEOUT_SECONDS = 120
MIN_FOR_PERCENT = 5  # active members
TITLE = "Usage: record the finished window's counts"
METRICS, README, PLAN = "METRICS.md", "README.md", "docs/plan.md"
TO_RECORD = "usage rows still to record"  # docs/plan.md, Phase 4
_PR_URL = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/\d+")


class DocumentChanged(Exception):
    """A document no longer has the place its row or line goes."""


@dataclass(frozen=True)
class Record:
    read: usage.Read
    today: date
    commit: str  # of the code that read the counts
    synthetic: bool


def _members(n: int) -> str:
    return f"{n} member" if n == 1 else f"{n} members"


def _window_text(read: usage.Read) -> str:
    """One window's name: what a second run looks for in METRICS.md."""
    return f"window {commands._utc(read.start)} to {commands._utc(read.end)}"


def _share(read: usage.Read) -> str:
    """The share of active members active in days 8-14, rounded down; none for a few members."""
    counted = read.summary
    if counted.active_total < MIN_FOR_PERCENT:
        return ""
    return f" ({counted.active_second_week * 100 // counted.active_total}%)"


def metrics_row(record: Record) -> str:
    c = record.read.summary
    label = "SYNTHETIC: " if record.synthetic else "Real "
    env = "SYNTHETIC=1" if record.synthetic else "ENV_FILE=<real env>"
    nobody = "nobody but the owner loaded a page; " if not c.active_total else ""
    value = (
        f"{nobody}links issued {c.links_issued}; active members {c.active_total}; "
        f"days 1-7 {c.active_first_week}; days 8-14 {c.active_second_week}{_share(record.read)}; "
        f"page loads: activity {c.activity_loads}, wrapped {c.wrapped_loads}; "
        f"refused requests {c.refused}"
    )
    how = (
        f"make usage-record {env}: the D155 counts of serve.usage over the 14-day "
        f"{_window_text(record.read)}, owner not counted, members told apart by display name "
        "(D156), aggregates only"
    )
    return (
        f"| {label}serve-mode usage, one window (D155) | {value} | {record.today.isoformat()} "
        f"| {how} | {record.commit} |"
    )


def readme_row(record: Record) -> str:
    c = record.read.summary
    loads = c.activity_loads + c.wrapped_loads
    if c.active_total:
        result = (
            f"{_members(c.active_total)} loaded a page; {c.active_first_week} in days 1-7, "
            f"{c.active_second_week} in days 8-14{_share(record.read)}; page loads: {loads}; "
            f"links issued: {c.links_issued}"
        )
    else:
        result = f"No member loaded a page; links issued: {c.links_issued}"
    label = "SYNTHETIC: " if record.synthetic else ""
    first, last = (at.astimezone(UTC).date() for at in (record.read.start, record.read.end))
    return (
        f"| [Usage](METRICS.md#usage) | {label}{result}. 14 days, {first} to {last} (UTC), "
        f"owner not counted | {record.today.isoformat()} |"
    )


def resume_lines(record: Record) -> tuple[str, str]:
    c = record.read.summary
    label = "SYNTHETIC: " if record.synthetic else ""
    reached = (
        f"{_members(c.active_total)} loaded a page in 14 days, "
        f"{c.active_second_week} of them in days 8-14"
        if c.active_total
        else "no member loaded a page in 14 days"
    )
    loads = c.activity_loads + c.wrapped_loads
    return (
        f"{label}Served each group-chat member's statistics through a private link; {reached}.",
        f"{label}Built invite links and usage logging for a group-chat analytics app; "
        f"links issued: {c.links_issued}, page loads in 14 days: {loads}.",
    )


def body(record: Record) -> str:
    """The pull request's body and the commit message's."""
    return "\n".join(
        (
            "Made by `make usage-record`: the counts of the finished usage window (D155).",
            "",
            metrics_row(record),
            "",
            readme_row(record),
            "",
            "## How this works",
            "serve.usage rows -> `usage.read` -> fixed sentences -> METRICS.md, README.md, "
            "docs/plan.md.",
            "Only counts, the window's times and a commit id are written.",
        )
    )


def _insert_row(text: str, heading: str, row: str) -> str:
    """`text` with `row` after the last table line of the section under `heading`."""
    lines = text.split("\n")
    if heading not in lines:
        raise DocumentChanged
    last = None
    for index in range(lines.index(heading) + 1, len(lines)):
        if lines[index].startswith("## "):
            break
        if lines[index].startswith("|"):
            last = index
    if last is None:
        raise DocumentChanged
    lines.insert(last + 1, row)
    return "\n".join(lines)


def _plan_line(text: str, record: Record) -> str:
    said = f'usage window recorded {record.today.isoformat()} (METRICS.md "Usage")'
    if record.synthetic:
        said = f"SYNTHETIC: {said}"
    if TO_RECORD in text:
        return text.replace(TO_RECORD, said, 1)
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("- **Phase 4"):
            lines.insert(index + 1, f"  - {said}.")
            return "\n".join(lines)
    raise DocumentChanged


def _edit(path: Path, change: Callable[[str], str]) -> None:
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")


def write_documents(tree: Path, record: Record) -> None:
    _edit(tree / METRICS, lambda text: _insert_row(text, "## Usage", metrics_row(record)))
    _edit(
        tree / README,
        lambda text: _insert_row(text, "## Results at a glance", readme_row(record)),
    )
    _edit(tree / PLAN, lambda text: _plan_line(text, record))


def _run(where: Path, *command: str) -> str:
    done = subprocess.run(
        command,
        cwd=where,
        check=True,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        timeout=TIMEOUT_SECONDS,
    )
    return done.stdout.strip()


def _already(read: usage.Read, branch: str) -> bool:
    """Recorded on origin/main, or waiting on a branch here or on origin."""
    if _window_text(read) in _run(GIT_ROOT, "git", "show", f"origin/main:{METRICS}"):
        return True
    local = _run(GIT_ROOT, "git", "branch", "--list", branch)
    remote = _run(GIT_ROOT, "git", "ls-remote", "--heads", "origin", branch)
    return bool(local or remote)


def _discard(tree: Path, branch: str) -> None:
    _run(GIT_ROOT, "git", "worktree", "remove", "--force", str(tree))
    _run(GIT_ROOT, "git", "branch", "-D", branch)
    shutil.rmtree(tree.parent, ignore_errors=True)


def _confirm() -> bool:
    try:
        return input("Open a pull request with this? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # nobody there to say yes
        print()
        return False


def _finish_line(tree: Path, branch: str) -> str:
    return (
        f"finish by hand: cd {shlex.quote(str(tree))} && git push -u origin {branch} "
        "&& gh pr create --base main --fill"
    )


def _open_pr(run: commands.Run, tree: Path, branch: str, record: Record) -> None:
    try:
        run.step = "push"
        _run(tree, "git", "push", "--quiet", "-u", "origin", branch)
        run.step = "pull request"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md") as file:
            file.write(body(record))
            file.flush()
            out = _run(
                tree,
                *("gh", "pr", "create", "--base", "main", "--head", branch),
                *("--title", TITLE, "--body-file", file.name),
            )
    except Exception:
        print(_finish_line(tree, branch), flush=True)
        raise
    for url in _PR_URL.findall(out):
        print(f"pull request: {url}", flush=True)


def _record(run: commands.Run, synthetic: bool, open_pr: bool) -> None:
    url = commands._database(synthetic)
    if not synthetic and database_name(url) == "gcw_dev":
        raise commands.Refusal(commands.SYNTHETIC_DATA)
    open_pr = open_pr and not synthetic
    owner = commands._owner()
    if open_pr and shutil.which("gh") is None:
        raise commands.Refusal(commands.NO_GH)
    run.step = "docker"
    docker.start_database()
    run.step = "usage"
    try:
        read = usage.read(url, owner)
    except usage.UnknownOwner:
        raise commands.Refusal(commands.UNKNOWN_OWNER) from None
    except usage.NoWindow:
        raise commands.Refusal(commands.NO_WINDOW) from None
    if not read.over:
        commands.emit(*commands._window_lines(usage.Window(read.start, read.end, read.over)))
        raise commands.Refusal(commands.WINDOW_OPEN)

    run.step = "fetch"
    _run(GIT_ROOT, "git", "fetch", "--quiet", "origin", "main")
    branch = f"usage-record-{read.start.astimezone(UTC).date().isoformat()}"
    if _already(read, branch):
        raise commands.Refusal(commands.ALREADY_RECORDED)
    commit = _run(GIT_ROOT, "git", "rev-parse", "--short=7", "HEAD")
    record = Record(read, datetime.now(UTC).date(), commit, synthetic)

    run.step = "worktree"
    tree = Path(tempfile.mkdtemp(prefix="gcw-usage-record-")) / "tree"
    _run(GIT_ROOT, "git", "worktree", "add", "--quiet", "-b", branch, str(tree), "origin/main")
    keep = False
    try:
        run.step = "documents"
        write_documents(tree, record)
        print(f"METRICS.md:\n{metrics_row(record)}\nREADME.md:\n{readme_row(record)}")
        first, second = resume_lines(record)
        print(f"resume line 1: {first}\nresume line 2: {second}", flush=True)
        if open_pr and not _confirm():
            commands.emit("pull request: not opened, nothing kept")
            return
        run.step = "commit"
        _run(tree, "git", "add", METRICS, README, PLAN)
        _run(tree, "git", "commit", "--quiet", "-m", TITLE, "-m", body(record))
        keep = True
        if not open_pr:
            print(f"worktree: {tree}\nbranch: {branch}", flush=True)
            return
        _open_pr(run, tree, branch, record)
        _run(GIT_ROOT, "git", "worktree", "remove", "--force", str(tree))
        shutil.rmtree(tree.parent, ignore_errors=True)
    finally:
        if not keep:
            _discard(tree, branch)


def run(synthetic: bool = False, open_pr: bool = True) -> int:
    return commands._execute("usage-record", lambda state: _record(state, synthetic, open_pr))
