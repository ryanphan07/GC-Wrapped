"""`make redeploy ENV_FILE=<file>`: the live site's redeploy as one command.

Checks everything first, then runs, in order, the commands the owner ran by hand: consent-coverage,
real-ingest, reset-window, go-live, and a last check of the result. Each runs through its own
function, so its refusals hold here too and this module adds no way around one.

Output follows `real_ingest`: a line is printed only if the whole of it matches a fixed pattern of
fixed words and numbers. The one other line is the command to continue with, which repeats the
ENV_FILE the caller typed.

SYNTHETIC=1 means gcw_dev only and the generated synthetic exports (`make e2e` in place of
real-ingest, which refuses the dev env file), with no check of the git checkout.
"""

import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, redirect_stdout, suppress
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from gcwrapped import consent_coverage, docker, real_ingest
from gcwrapped.config import DEFAULT_ENV_FILE, GoLiveSettings, LabelSettings, env_file_path
from gcwrapped.labeling.commands import LABEL_DIR_MESSAGE, LabelDirError, resolve_label_dir
from gcwrapped.serve import commands, links, tunnel, usage
from gcwrapped.tagging.commands import synthetic_dir

# The commands' own private checks are used on purpose: a second copy of one could drift from it.
STEPS = ("consent-coverage", "ingest", "reset-window", "go-live", "check")
GIT_ROOT = commands.REPO_ROOT
GIT_TIMEOUT_SECONDS = 60
MIN_FREE_GIB = 5  # about what the database, airflow and dashboard images take from nothing
DB_IMAGE = "pgvector/pgvector:pg17"  # docker-compose.yml's, so it is already on the machine

# --- what a preflight can find --------------------------------------------------------------------

BAD_FROM = f"FROM must be one of: {', '.join(STEPS)}"
NOT_MAIN = "the checkout is not on main (git switch main)"
DIRTY = "the checkout has changes or untracked files (commit, stash or remove them)"
BEHIND = "the checkout is behind origin/main (git pull)"
AHEAD = "the checkout has commits that origin/main lacks (they belong in a pull request)"
NO_ORIGIN = "origin could not be reached: main was compared with what was last fetched"
NO_DOCKER = "Docker is not running (start Docker Desktop)"
OTHER_PORT_HINT = (
    "if GCW_SERVE_PORT changed while the Funnel was up: tailscale funnel reset, "
    "which also removes other projects' settings"
)
BAD_INVITE_FILES = (
    "GCW_INVITE_FILE or its messages file cannot be read or is not one invite-links wrote"
)
INVITE_NOT_WRITABLE = "the directory of GCW_INVITE_FILE cannot be written"
NO_OWNER = "GCW_OWNER_MEMBER is not set (your member id, from the invite file)"
NO_DISK = f"less than {MIN_FREE_GIB} GiB of disk is free for the images (free some space)"
_PROBLEMS = (
    BAD_FROM,
    NOT_MAIN,
    DIRTY,
    BEHIND,
    AHEAD,
    NO_DOCKER,
    OTHER_PORT_HINT,
    BAD_INVITE_FILES,
    INVITE_NOT_WRITABLE,
    NO_OWNER,
    NO_DISK,
    LABEL_DIR_MESSAGE.removeprefix("error: "),
    *commands.REASONS,
)

# `real_ingest.GuardError`'s sentences, which name a variable and never a value.
_PORT_VAR = r"(POSTGRES_HOST_PORT|DASHBOARD_PORT)"
_GUARDS = tuple(
    [
        re.escape(sentence)
        for sentence in (
            "ENV_FILE is not set (make real-ingest ENV_FILE=<path to your env file>)",
            "ENV_FILE is a dev env file (.env / .env.example); use a real env file",
            "ENV_FILE does not exist or is not a file",
            "COMPOSE_PROJECT_NAME is not set in the env file",
            "COMPOSE_PROJECT_NAME in the env file is the dev project name",
            "GCW_DB_NAME is not set in the env file",
            "GCW_DB_NAME in the env file is the dev database",
            "GCW_THREAD_ALLOWLIST is not set or is empty in the env file",
            "GCW_LOG_DIR is not set in the env file",
            "GCW_LOG_DIR does not exist or is not a directory",
            "GCW_LOG_DIR is inside the repo; the full log must live outside it",
        )
    ]
    + [
        rf"{_PORT_VAR} is not set in the env file",
        rf"{_PORT_VAR} in the env file is not a number",
        rf"{_PORT_VAR} in the env file equals the dev stack's port",
        r"GCW_THREAD_ALLOWLIST entry \d+ of \d+ is not numeric",
    ]
)

# --- what may be printed --------------------------------------------------------------------------

_STEP = rf"step [1-5] of 5: ({'|'.join(STEPS)})"
_TIME = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"
_ERROR = r"\([A-Za-z_][A-Za-z0-9_]*\)"
SHAPES = (
    r"redeploy: checks before the first step",
    r"checkout: not checked \(SYNTHETIC=1\)",
    re.escape(NO_ORIGIN),
    rf"preflight: ({'|'.join([*map(re.escape, _PROBLEMS), *_GUARDS])})",
    rf"preflight: the [a-z ]+ check failed {_ERROR}",
    r"redeploy: refused: nothing was started or changed",
    r"redeploy: stopped before the first step \(answered no\)",
    _STEP,
    r"consent: answered local \d+, no answer \d+; the pages name none of them, "
    r"and count nothing of those with no answer",
    r"window: a member has already used a link, so it cannot restart",
    rf"window: the old one is still open until {_TIME}",
    rf"window: the old one ended {_TIME}; page loads are no longer counted",
    r"check: window (open|over|not started)",
    r"check: links working \d+",
    r"check: pages (ok|failed|unknown|down)",
    r"check: tunnel (up|down|skipped \(TUNNEL=0\))",
    rf"redeploy: (failed|stopped|interrupted) at {_STEP}( \(answered no\)| {_ERROR})?",
    r"public: (old pages|new pages|nothing|unknown)",
    r"public: the old pages already read the new data",
    r"public: the old pages may already read some of the new data",
    r"public: those pages do not load right now",
    r"summary:",
    r"rows inserted: \d+",
    r"links working: \d+",
    rf"window: (new|open), ends {_TIME}",
    rf"window: the old one runs on, ends {_TIME}",
    rf"window: the old one is over since {_TIME}; page loads are not counted",
    r"pages: ok",
    r"public: nothing \(TUNNEL=0\)",
    r"redeploy seconds: \d+\.\d{2}",
    r"redeploy: ok",
)
_COVERAGE_SHAPES = (
    *consent_coverage.LINE_SHAPES,
    consent_coverage._FAILED_AT,
    re.escape(LABEL_DIR_MESSAGE),
)
_INGEST_SHAPES = (
    *(pattern.pattern for pattern in real_ingest.ALLOWED_LINE_PATTERNS),
    r"== step: (check-landing|e2e) ==",
    r"real-ingest: ok",
    rf"real-ingest: refused: ({'|'.join(_GUARDS)})",
    rf"real-ingest: failed at docker {_ERROR}",
    rf"real-ingest: failed at log setup {_ERROR}; nothing was run",
    r"real-ingest: failed at (check-landing|e2e); full log in GCW_LOG_DIR",
)


def _allowed(line: str, shapes: Sequence[str]) -> bool:
    return any(re.fullmatch(shape, line) for shape in shapes)


def _show(line: str) -> None:
    """Print the line if the whole of it matches a pattern of SHAPES; otherwise nothing."""
    if _allowed(line, SHAPES):
        print(line, flush=True)


class _Lines(io.StringIO):
    """Hands each finished line written to it to `handle`, as it is written."""

    def __init__(self, handle: Callable[[str], None]) -> None:
        super().__init__()
        self._handle = handle
        self._pending = ""

    def write(self, text: str) -> int:
        *finished, self._pending = (self._pending + text).split("\n")
        for line in finished:
            self._handle(line)
        return len(text)


def _filtered(shapes: Sequence[str], command: Callable[[], int]) -> tuple[int, list[str]]:
    """Run a command, printing only its lines that match. Returns its status and those lines."""
    terminal = sys.stdout
    seen: list[str] = []

    def handle(line: str) -> None:
        if _allowed(line, shapes):
            print(line, file=terminal, flush=True)
            seen.append(line)

    with redirect_stdout(_Lines(handle)):
        status = command()
    return status, seen


# --- the run --------------------------------------------------------------------------------------


@dataclass
class Run:
    env_file: str
    synthetic: bool
    use_tunnel: bool
    start: int = 0  # index in STEPS
    step: int = 0
    url: str = ""
    container: str = ""  # the serve container before the first step, to tell old pages from new
    rows_inserted: str = ""
    kept_window: bool = False  # reset-window refused and the owner chose to go on
    reset_ran: bool = False
    summary: list[str] = field(default_factory=list)


class Stop(Exception):
    """A step did not succeed. `resume` is where to continue, when not at this step."""

    def __init__(self, *, answered_no: bool = False, resume: str = "") -> None:
        super().__init__()
        self.answered_no = answered_no
        self.resume = resume


def _confirm() -> bool:
    try:
        return input("Continue? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # nobody there to say yes
        print()
        return False


@contextmanager
def _environment(name: str, value: str) -> Iterator[None]:
    before = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if before is None:
            del os.environ[name]
        else:
            os.environ[name] = before


# --- preflight ------------------------------------------------------------------------------------


def _git(*arguments: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        ["git", "-C", str(GIT_ROOT), *arguments],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        timeout=GIT_TIMEOUT_SECONDS,
    )


def _check_checkout() -> tuple[list[str], bool]:
    """(problems, whether origin could be reached). The images are built from this checkout."""
    try:
        reached = _git("fetch", "--quiet", "origin", "main").returncode == 0
    except subprocess.TimeoutExpired:
        reached = False
    problems = []
    if _git("symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip() != "main":
        problems.append(NOT_MAIN)
    status = _git("status", "--porcelain")
    status.check_returncode()
    if status.stdout.strip():
        problems.append(DIRTY)
    counts = _git("rev-list", "--left-right", "--count", "HEAD...origin/main")
    counts.check_returncode()
    ahead, behind = (int(n) for n in counts.stdout.split())
    if behind:
        problems.append(BEHIND)
    if ahead:
        problems.append(AHEAD)
    return problems, reached


def _docker_free_bytes() -> int | None:
    """Free space where Docker keeps images, which under Docker Desktop is not this filesystem."""
    command = ["docker", "run", "--rm", "--pull", "never", "--network", "none"]
    try:
        done = subprocess.run(
            [*command, "--entrypoint", "df", DB_IMAGE, "-Pk", "/"],
            check=True,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=docker.PREFLIGHT_TIMEOUT_SECONDS,
        )
        return int(done.stdout.splitlines()[-1].split()[3]) * 1024
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None  # no such image yet: only this filesystem is checked


def _check_disk() -> list[str]:
    free = [shutil.disk_usage(commands.REPO_ROOT).free]
    if (images := _docker_free_bytes()) is not None:
        free.append(images)
    return [NO_DISK] if min(free) < MIN_FREE_GIB * 1024**3 else []


def _check_docker() -> list[str]:
    try:
        docker.require_docker()
    except docker.DockerUnavailableError:
        return [NO_DOCKER]
    return []


def _check_port(run: Run) -> list[str]:
    run.url = commands._database(run.synthetic)
    commands._require_own_port(run.url)
    commands._port()
    return []


def _check_tunnel(run: Run) -> list[str]:
    if not run.use_tunnel:
        return [] if run.synthetic else [commands.TUNNEL_OFF_NEEDS_SYNTHETIC]
    try:
        tunnel.host()
        tunnel.require_off_or_own(commands._port())
    except tunnel.OtherPort as exc:
        return [exc.reason, OTHER_PORT_HINT]
    return []


def _check_invite_files(run: Run) -> list[str]:
    path = commands._invite_path(run.synthetic)
    problems = []
    try:
        links._tokens_by_member(path)
        links._blocks(links._messages_path(path))
    except links.InviteFileError:
        problems.append(BAD_INVITE_FILES)
    try:
        with tempfile.TemporaryFile(dir=path.parent):
            pass
    except OSError:
        problems.append(INVITE_NOT_WRITABLE)
    with suppress(tunnel.TunnelError):  # the tunnel check says so
        commands._base_url(local=not run.use_tunnel)
    return problems


def _check_settings(run: Run) -> list[str]:
    """What consent-coverage and reset-window would refuse for, known before anything runs."""
    if run.synthetic:  # both have a stand-in
        return []
    problems = []
    if not GoLiveSettings().gcw_owner_member.strip():
        problems.append(NO_OWNER)
    try:
        resolve_label_dir(LabelSettings().gcw_label_dir)
    except LabelDirError:
        problems.append(LABEL_DIR_MESSAGE.removeprefix("error: "))
    return problems


def _problems_of(name: str, check: Callable[[], list[str]]) -> list[str]:
    try:
        return check()
    except commands.Refusal as exc:
        return [str(exc)]
    except tunnel.TunnelError as exc:
        return [exc.reason]
    except Exception as exc:  # type name only: driver and OS messages can echo values
        return [f"the {name} check failed ({type(exc).__name__})"]


def preflight(run: Run, start: str) -> bool:
    """Every check at once, so that all can be fixed in one go. Changes nothing but git's record of
    origin/main; the one thing it starts is a throwaway container that reads the free disk."""
    _show("redeploy: checks before the first step")
    problems: list[str] = []
    reached = True
    if start not in STEPS:
        problems.append(BAD_FROM)
    else:
        run.start = STEPS.index(start)
    usable = True
    if not run.synthetic:
        try:
            real_ingest.check_guards(run.env_file)
        except real_ingest.GuardError as exc:
            problems.append(str(exc))
            path = Path(run.env_file)
            # With no env file of its own, every other check would read the wrong settings.
            usable = path.is_file() and path.name not in real_ingest.DEV_ENV_FILE_NAMES

    def checkout() -> list[str]:
        nonlocal reached
        found, reached = _check_checkout()
        return found

    checks: list[tuple[str, Callable[[], list[str]]]] = []
    if run.synthetic:
        _show("checkout: not checked (SYNTHETIC=1)")
    else:
        checks.append(("checkout", checkout))
    checks += [("docker", _check_docker), ("disk", _check_disk)]
    if usable:
        checks += [
            ("port", lambda: _check_port(run)),
            ("tunnel", lambda: _check_tunnel(run)),
            ("invite file", lambda: _check_invite_files(run)),
            ("settings", lambda: _check_settings(run)),
        ]
    for name, check in checks:
        problems += _problems_of(name, check)
    for problem in dict.fromkeys(problems):
        _show(f"preflight: {problem}")
    if problems:
        _show("redeploy: refused: nothing was started or changed")
        return False
    if not reached:
        _show(NO_ORIGIN)
        if not _confirm():
            _show("redeploy: stopped before the first step (answered no)")
            return False
    return True


# --- the steps ------------------------------------------------------------------------------------


def _number(lines: Sequence[str], label: str) -> str:
    """The last number printed under `label`, or ""."""
    found = [line.removeprefix(f"{label}: ") for line in lines if line.startswith(f"{label}: ")]
    return found[-1] if found else ""


def _consent_coverage(run: Run) -> None:
    # A synthetic run's private list, synthetic names, never goes to a real label directory.
    directory = str(synthetic_dir()) if run.synthetic else LabelSettings().gcw_label_dir
    with _environment("GCW_LABEL_DIR", directory):
        status, lines = _filtered(_COVERAGE_SHAPES, consent_coverage.run)
    if status:
        raise Stop
    local = int(_number(lines, "consent local"))
    silent = int(_number(lines, "consent blank")) + int(
        _number(lines, "senders in the warehouse missing from the ledger")
    )
    if local or silent:
        _show(
            f"consent: answered local {local}, no answer {silent}; "
            "the pages name none of them, and count nothing of those with no answer"
        )
        if not _confirm():
            raise Stop(answered_no=True)


def _synthetic_ingest(show: Callable[[str], None]) -> int:
    """What real-ingest runs, for the dev env file it refuses. The full output goes to the
    synthetic runs' temporary directory."""
    with (
        (synthetic_dir() / "redeploy-e2e.log").open("w", encoding="utf-8") as log,
        subprocess.Popen(
            ["make", "e2e", f"ENV_FILE={env_file_path()}"],
            stdin=subprocess.DEVNULL,  # compose would read the answers to later questions
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            cwd=commands.REPO_ROOT,
        ) as process,
    ):
        assert process.stdout is not None
        for line in process.stdout:
            log.write(line)
            if (shown := real_ingest.summarize_line(line)) is not None:
                show(shown)
        return process.wait()


def _ingest(run: Run) -> None:
    lines: list[str] = []

    def show(line: str) -> None:
        if _allowed(line, _INGEST_SHAPES):
            print(line, flush=True)
            lines.append(line)

    status = _synthetic_ingest(show) if run.synthetic else real_ingest.run(run.env_file, show=show)
    run.rows_inserted = _number(lines, "rows inserted")
    if status:
        raise Stop


@contextmanager
def _owner(run: Run) -> Iterator[None]:
    """The dev env file names no owner: a synthetic run stands in with one synthetic member."""
    if not run.synthetic or GoLiveSettings().gcw_owner_member.strip():
        yield
        return
    docker.start_database()
    with psycopg.connect(run.url) as conn:
        row = conn.execute("SELECT min(member_key) FROM analytics.dim_members").fetchone()
    with _environment("GCW_OWNER_MEMBER", str(row[0] if row else "")):
        yield


def _reset_window(run: Run) -> None:
    with _owner(run):
        status, lines = _filtered(
            commands.SHAPES, lambda: commands.run_reset_window(synthetic=run.synthetic)
        )
    if status:
        if f"reset-window: refused: {commands.MEMBERS_USED}" not in lines:
            raise Stop
        _show("window: a member has already used a link, so it cannot restart")
        if (window := usage.window(run.url)) is not None:
            end = commands._utc(window.end)
            _show(
                f"window: the old one ended {end}; page loads are no longer counted"
                if window.over
                else f"window: the old one is still open until {end}"
            )
        if not _confirm():
            raise Stop(answered_no=True)
        run.kept_window = True
    run.reset_ran = True


def _go_live(run: Run) -> None:
    status, _ = _filtered(
        commands.SHAPES,
        lambda: commands.run_go_live(synthetic=run.synthetic, use_tunnel=run.use_tunnel),
    )
    if status:
        raise Stop


def _check(run: Run) -> None:
    window = usage.window(run.url)
    working = links.status(run.url)[0]
    pages = commands._pages() if commands.serving() else "down"
    published = not run.use_tunnel or tunnel.is_up(commands._port())
    state = "not started" if window is None else "over" if window.over else "open"
    _show(f"check: window {state}")
    _show(f"check: links working {working}")
    _show(f"check: pages {pages}")
    if run.use_tunnel:
        _show(f"check: tunnel {'up' if published else 'down'}")
    else:
        _show("check: tunnel skipped (TUNNEL=0)")
    if window is None or not working or pages != "ok" or not published:
        raise Stop(resume="go-live")
    if window.over and not run.kept_window:
        raise Stop(resume="reset-window")  # which restarts it, or asks about keeping it
    end = commands._utc(window.end)
    if not run.kept_window:
        line = f"window: {'new' if run.reset_ran else 'open'}, ends {end}"
    elif window.over:
        line = f"window: the old one is over since {end}; page loads are not counted"
    else:
        line = f"window: the old one runs on, ends {end}"
    run.summary = [f"links working: {working}", line, "pages: ok"]


_RUNNERS: dict[str, Callable[[Run], None]] = {
    "consent-coverage": _consent_coverage,
    "ingest": _ingest,
    "reset-window": _reset_window,
    "go-live": _go_live,
    "check": _check,
}


# --- what is public -------------------------------------------------------------------------------


def _container() -> str:
    """The running serve container's id, or "" if none or unknown."""
    try:
        return commands._compose("ps", "-q", commands.SERVICE).strip()
    except Exception:  # compose's message can echo values
        return ""


def _public(run: Run) -> list[str]:
    """What the public address shows now, asked of Tailscale and Docker rather than inferred
    from how far the run got."""
    if not run.use_tunnel:
        return ["public: nothing"]
    try:
        if not tunnel.is_up(commands._port()) or not commands.serving():
            return ["public: nothing"]
    except tunnel.CliMissing:
        return ["public: nothing"]
    except Exception:
        return ["public: unknown"]
    # A run from `check` follows a go-live, so what is up is that go-live's.
    new = run.start > STEPS.index("go-live") or _container() != run.container
    lines = [f"public: {'new' if new else 'old'} pages"]
    if not new and run.step > STEPS.index("ingest"):
        lines.append("public: the old pages already read the new data")
    elif not new and run.step == STEPS.index("ingest"):  # it loads and builds as it goes
        lines.append("public: the old pages may already read some of the new data")
    if commands._pages() == "failed":
        lines.append("public: those pages do not load right now")
    return lines


def _continue_line(run: Run, step: str) -> str:
    words = ["make", "redeploy", f"ENV_FILE={shlex.quote(run.env_file)}"]
    if run.synthetic:
        words.append("SYNTHETIC=1")
    if not run.use_tunnel:
        words.append("TUNNEL=0")
    return " ".join(["continue:", *words, f"FROM={step}"])


def _report_stop(run: Run, verb: str, detail: str = "", resume: str = "") -> None:
    name = STEPS[run.step]
    _show(f"redeploy: {verb} at step {run.step + 1} of 5: {name}{detail}")
    for line in _public(run):
        _show(line)
    # Not through _show: it repeats the caller's own ENV_FILE, which no fixed pattern can.
    print(_continue_line(run, resume or name), flush=True)


def run(synthetic: bool = False, use_tunnel: bool = True, start: str = STEPS[0]) -> int:
    """The preflight, then each step from `start`. 0 only if every one succeeded."""
    started = time.perf_counter()
    # Read raw: `env_file_path` raises for a missing file, which the preflight reports itself.
    state = Run(os.environ.get("ENV_FILE") or DEFAULT_ENV_FILE, synthetic, use_tunnel)
    if not preflight(state, start):
        return 1
    state.container = _container()
    try:
        for index in range(state.start, len(STEPS)):
            state.step, name = index, STEPS[index]
            _show(f"step {state.step + 1} of 5: {name}")
            _RUNNERS[name](state)
    except Stop as stop:
        verb, detail = ("stopped", " (answered no)") if stop.answered_no else ("failed", "")
        _report_stop(state, verb, detail, stop.resume)
        return 1
    except KeyboardInterrupt:
        print()
        _report_stop(state, "interrupted")
        return 130
    except Exception as exc:  # type name only: driver and OS messages can echo values
        _report_stop(state, "failed", f" ({type(exc).__name__})")
        return 1
    _show("summary:")
    if state.rows_inserted:
        _show(f"rows inserted: {state.rows_inserted}")
    for line in state.summary:
        _show(line)
    _show("public: new pages" if use_tunnel else "public: nothing (TUNNEL=0)")
    _show(f"redeploy seconds: {time.perf_counter() - started:.2f}")
    _show("redeploy: ok")
    return 0
