"""The go-live make targets (D154, D155, D158). Every output line is a fixed label with numbers, a
UTC time or one of a few fixed words, shape-checked before printing: never a name, a member id, a
link, a token, a host or a path. A refusal prints `<command>: refused: <fixed reason>`, a failure
`<command>: failed at <step> (<exception type>)`.

Without --synthetic the target database may be any allowed one; with it, only gcw_dev, and the
invite file goes to a temporary directory.
"""

import os
import re
import subprocess
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from gcwrapped import docker
from gcwrapped.config import GoLiveSettings, env_file_path
from gcwrapped.db import database_name, database_url
from gcwrapped.ledger import REAL_DATABASE
from gcwrapped.metrics import ALLOWED_DATABASES
from gcwrapped.migrate import migrate
from gcwrapped.serve import links, role, tunnel, usage
from gcwrapped.tagging.commands import synthetic_dir

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE = "serve"
DEFAULT_PORT = 8601  # the dev stack's: docker-compose.yml and GoLiveSettings
INVITE_NAME = "invite-links.csv"
MEMBER_ID = re.compile(r"[0-9a-f]{32}")
# A link is only ever built on Tailscale's domain or this machine.
_PUBLIC_URL = re.compile(
    r"(https://[a-z0-9-]+(\.[a-z0-9-]+)*\.ts\.net|http://(127\.0\.0\.1|localhost):\d{1,5})/?"
)

# Every reason a target refuses for, besides tunnel's: the only words a refusal can print.
SYNTHETIC_DEV_ONLY = "SYNTHETIC=1 runs on gcw_dev only"
UNEXPECTED_DATABASE = "unexpected target database"
BAD_PORT = "GCW_SERVE_PORT must be a port from 1024 to 65535"
NO_INVITE_FILE = "GCW_INVITE_FILE is not set"
INVITE_FILE_IN_REPO = "GCW_INVITE_FILE is inside the repo"
INVITE_FILE_PLACE = "GCW_INVITE_FILE must name a file in an existing directory"
BAD_PUBLIC_URL = "GCW_PUBLIC_URL must be an https ts.net or a local http address"
NOT_SERVING = "the serve container is not running (make serve-up)"
PAGES_NOT_OK = "the page check did not pass: the pages may not load or be counted (make dbt-build)"
TUNNEL_OFF_NEEDS_SYNTHETIC = "TUNNEL=0 needs SYNTHETIC=1"
BAD_MEMBER = "MEMBER must be a member id from the invite file"
NO_ACTIVE_LINK = "that member has no active link"
NO_OWNER = "GCW_OWNER_MEMBER is not set"
UNKNOWN_OWNER = "GCW_OWNER_MEMBER matches no member"
NO_WINDOW = "no go-live has started the usage window"
SHARED_PORT = "real data needs its own GCW_SERVE_PORT, not the dev default"
MEMBERS_USED = "a member has already used a link, so the window stays"
WINDOW_OPEN = "the usage window is still open"
ALREADY_RECORDED = (
    "this window is already in METRICS.md, or on its usage-record branch "
    "(merge that pull request, or delete the branch and its worktree)"
)
SYNTHETIC_DATA = "gcw_dev holds synthetic data: use SYNTHETIC=1"
NO_GH = "the gh CLI is not found (PR=0 writes the rows without it)"
# Not a refusal: go-live says it and still succeeds, as a redeploy after the window is legitimate.
NOT_COUNTED = (
    "page loads are not counted: the window is over "
    "(make reset-window, then make go-live, if no link has been used)"
)
REASONS = (
    MEMBERS_USED,
    SHARED_PORT,
    SYNTHETIC_DEV_ONLY,
    UNEXPECTED_DATABASE,
    BAD_PORT,
    NO_INVITE_FILE,
    INVITE_FILE_IN_REPO,
    INVITE_FILE_PLACE,
    BAD_PUBLIC_URL,
    NOT_SERVING,
    PAGES_NOT_OK,
    TUNNEL_OFF_NEEDS_SYNTHETIC,
    BAD_MEMBER,
    NO_ACTIVE_LINK,
    NO_OWNER,
    UNKNOWN_OWNER,
    NO_WINDOW,
    WINDOW_OPEN,
    ALREADY_RECORDED,
    SYNTHETIC_DATA,
    NO_GH,
    tunnel.TunnelError.reason,
    *(error.reason for error in tunnel.TunnelError.__subclasses__()),
)

_COMMAND = (
    r"(serve-up|serve-down|serve-status|invite-links|revoke-link|revoke-all|tunnel-up"
    r"|tunnel-down|tunnel-status|go-live|go-dark|usage-summary|reset-window|usage-record)"
)
SHAPES = (
    rf"{_COMMAND}: ok",
    r"go-dark: failed",
    rf"{_COMMAND}: failed at [a-z ]+ \([A-Za-z_][A-Za-z0-9_]*\)",
    rf"{_COMMAND}: refused: ({'|'.join(map(re.escape, REASONS))})",
    r"serve: (up|down)",
    r"tunnel: (up|down|unknown|tailscale CLI not found)",
    r"tunnel: skipped \((TUNNEL=0|another port)\)",
    r"pages: (ok|failed|unknown|down)",
    r"links active: (\d+|unknown)",
    r"last usage event: (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z|none|unknown)",
    r"(eligible members|active links before|links issued|links in the invite file"
    r"|active links missing from the invite file|links revoked): \d+",
    r"(active members, total|active members, days 1-7|active members, days 8-14"
    r"|page loads, activity|page loads, wrapped|refused requests): \d+",
    r"usage rows of members: \d+",
    r"pull request: not opened, nothing kept",
    r"window: (reset|not started|open|over|unknown)",
    r"window (start|end): \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",
    re.escape(NOT_COUNTED),
)


class Refusal(Exception):
    """A precondition is not met. The message is one of REASONS."""


class ShapeError(Exception):
    """A line did not match any allowed shape."""


def emit(*lines: str) -> None:
    for line in lines:
        if not any(re.fullmatch(shape, line) for shape in SHAPES):
            raise ShapeError
    print(*lines, sep="\n", flush=True)


@dataclass
class Run:
    """One command's run: where it is, for the failure line."""

    step: str = "database"


def _execute(command: str, body: Callable[[Run], None]) -> int:
    run = Run()
    try:
        body(run)
        emit(f"{command}: ok")
    except (Refusal, tunnel.TunnelError) as exc:
        reason = exc.reason if isinstance(exc, tunnel.TunnelError) else str(exc)
        emit(f"{command}: refused: {reason}")
        return 1
    except Exception as exc:  # type name only: driver and OS messages can echo values
        line = f"{command}: failed at {run.step} ({type(exc).__name__})"
        if not any(re.fullmatch(shape, line) for shape in SHAPES):
            line = f"{command}: failed at {run.step} (Exception)"
        emit(line)
        return 1
    return 0


def _database(synthetic: bool) -> str:
    url = database_url()
    if database_name(url) not in ({"gcw_dev"} if synthetic else ALLOWED_DATABASES):
        raise Refusal(SYNTHETIC_DEV_ONLY if synthetic else UNEXPECTED_DATABASE)
    return url


def _port() -> int:
    raw = GoLiveSettings().gcw_serve_port.strip()
    if re.fullmatch(r"[0-9]{1,5}", raw) is None or not 1024 <= int(raw) <= 65535:
        raise Refusal(BAD_PORT)
    return int(raw)


def _require_own_port(url: str) -> None:
    """A real-data serve on the dev stack's port would be what a dev run's requests reach."""
    if database_name(url) == REAL_DATABASE and _port() == DEFAULT_PORT:
        raise Refusal(SHARED_PORT)


def _invite_path(synthetic: bool) -> Path:
    if synthetic:
        return synthetic_dir() / INVITE_NAME
    raw = GoLiveSettings().gcw_invite_file.strip()
    if not raw:
        raise Refusal(NO_INVITE_FILE)
    path = Path(os.path.realpath(os.path.expanduser(raw)))
    if REPO_ROOT in path.parents or path == REPO_ROOT:
        raise Refusal(INVITE_FILE_IN_REPO)
    if not path.parent.is_dir() or path.is_dir():
        raise Refusal(INVITE_FILE_PLACE)
    return path


def _base_url(local: bool) -> str:
    """GCW_PUBLIC_URL if set; else this machine (no tunnel), else the Tailscale name."""
    raw = GoLiveSettings().gcw_public_url.strip()
    if raw:
        if _PUBLIC_URL.fullmatch(raw) is None:
            raise Refusal(BAD_PUBLIC_URL)
        return raw.rstrip("/")
    if local:
        return f"http://127.0.0.1:{_port()}"
    return f"https://{tunnel.host()}"


def _compose(*arguments: str, env: dict[str, str] | None = None) -> str:
    """docker compose for ENV_FILE's project with the serve profile. Output is captured."""
    docker.require_docker()
    done = subprocess.run(
        ["docker", "compose", "--env-file", env_file_path(), "--profile", SERVICE, *arguments],
        check=True,
        capture_output=True,
        text=True,
        env=env,
        timeout=docker.COMPOSE_TIMEOUT_SECONDS,
    )
    return done.stdout


def serving() -> bool:
    return SERVICE in _compose("ps", "--status", "running", "--services").split()


def _require_serving() -> None:
    """A tunnel publishes a port, whatever listens on it: only the port this project's running
    serve container actually holds may be published."""
    if not serving() or _compose("port", SERVICE, "8501").strip() != f"127.0.0.1:{_port()}":
        raise Refusal(NOT_SERVING)


def _pages() -> str:
    """What the running serve container says of its own pages (`serve.check`): ok, failed, or
    unknown when it gave no such word, as a container built before the check does not."""
    command = ("uv", "run", "--no-sync", "python", "-m", "gcwrapped.serve.check")
    try:
        word = _compose("exec", "-T", SERVICE, *command).strip()
    except Exception:  # compose's message can echo values
        return "unknown"
    return word if word in ("ok", "failed") else "unknown"


# --- steps, shared by the single targets and go-live / go-dark ----------------------------------


def _serve_up(run: Run, url: str) -> None:
    _port()
    _require_own_port(url)
    # Built before the password changes: the running container keeps the old one and connects anew
    # for every page load, so from `ensure` until `up` replaces it every page fails.
    run.step = "build"
    _compose("build", SERVICE)
    run.step = "docker"
    docker.start_database()
    run.step = "migrate"
    migrate(url)
    run.step = "serve role"  # fails on a warehouse that is not built (make dbt-build)
    password = role.new_password()
    role.ensure(url, password)
    run.step = "docker"
    # The password reaches the container through compose's environment and is stored in no file.
    # No second build here: it could fail on the network after the password has changed.
    _compose(
        "up", "-d", "--no-build", "--wait", SERVICE,
        env={**os.environ, "GCW_SERVE_PASSWORD": password},
    )  # fmt: skip
    # The container's health check never touches the database.
    run.step = "page check"
    if _pages() != "ok":
        raise Refusal(PAGES_NOT_OK)


def _invite(run: Run, url: str, path: Path, base_url: str) -> None:
    run.step = "invite links"
    result = links.invite(url, base_url, path)
    emit(
        f"eligible members: {result.eligible}",
        f"active links before: {result.active_before}",
        f"links issued: {result.issued}",
        f"active links missing from the invite file: {result.without_token}",
        f"links in the invite file: {result.in_file}",
    )


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _window_lines(window: usage.Window | None) -> tuple[str, ...]:
    if window is None:
        return ("window: not started",)
    return (
        f"window start: {_utc(window.start)}",
        f"window end: {_utc(window.end)}",
        f"window: {'over' if window.over else 'open'}",
    )


def _status(run: Run, url: str) -> bool:
    """Prints the status lines; True if they say the usage window is over."""
    run.step = "docker"
    up = serving()
    run.step = "tunnel"
    try:
        tunnelled = "up" if tunnel.is_up(_port()) else "down"
    except tunnel.CliMissing:
        tunnelled = tunnel.CliMissing.reason
    except tunnel.TunnelError:
        tunnelled = "unknown"
    active, last = "unknown", "unknown"
    with suppress(Exception):  # a stopped database must not hide whether the tunnel is up
        count, at = links.status(url)
        active = str(count)
        last = "none" if at is None else _utc(at)
    window_lines: tuple[str, ...] = ("window: unknown",)
    with suppress(Exception):  # its own block: a failure here keeps the link count, and the reverse
        window_lines = _window_lines(usage.window(url))
    run.step = "page check"
    pages = _pages() if up else "down"
    emit(
        f"serve: {'up' if up else 'down'}",
        f"tunnel: {tunnelled}",
        f"links active: {active}",
        f"last usage event: {last}",
        *window_lines,
        f"pages: {pages}",
    )
    return "window: over" in window_lines


def _revoke(run: Run, url: str, member: str | None = None) -> int:
    run.step = "docker"
    docker.start_database()
    run.step = "migrate"
    migrate(url)
    run.step = "revoke"
    revoked = links.revoke(url, member)
    emit(f"links revoked: {revoked}")
    return revoked


def _tunnel_up(run: Run) -> None:
    run.step = "tunnel"
    tunnel.require_cli()
    run.step = "docker"
    _require_serving()
    run.step = "tunnel"
    tunnel.up(_port())


def _tunnel_down(run: Run) -> None:
    """Only a Funnel that is off or this env's port's is touched (D160)."""
    run.step = "tunnel"
    if not tunnel.down(_port()):
        emit("tunnel: skipped (another port)")


def _serve_down(run: Run) -> None:
    run.step = "docker"
    _compose("rm", "--stop", "--force", SERVICE)


# --- the make targets ----------------------------------------------------------------------------


def run_serve_up(synthetic: bool = False) -> int:
    return _execute("serve-up", lambda run: _serve_up(run, _database(synthetic)))


def run_serve_down() -> int:
    return _execute("serve-down", _serve_down)


def run_serve_status(synthetic: bool = False) -> int:
    def body(run: Run) -> None:
        _status(run, _database(synthetic))

    return _execute("serve-status", body)


def run_invite_links(synthetic: bool = False) -> int:
    def body(run: Run) -> None:
        url = _database(synthetic)
        run.step = "invite file"
        path = _invite_path(synthetic)
        run.step = "public url"
        base_url = _base_url(local=False)
        run.step = "docker"
        docker.start_database()
        _invite(run, url, path, base_url)

    return _execute("invite-links", body)


def run_revoke_link(member: str, synthetic: bool = False) -> int:
    def body(run: Run) -> None:
        url = _database(synthetic)
        if MEMBER_ID.fullmatch(member) is None:
            raise Refusal(BAD_MEMBER)
        if not _revoke(run, url, member):
            raise Refusal(NO_ACTIVE_LINK)

    return _execute("revoke-link", body)


def run_revoke_all(synthetic: bool = False) -> int:
    def body(run: Run) -> None:
        _revoke(run, _database(synthetic))

    return _execute("revoke-all", body)


def run_tunnel_up() -> int:
    return _execute("tunnel-up", _tunnel_up)


def run_tunnel_down() -> int:
    return _execute("tunnel-down", _tunnel_down)


def run_tunnel_status() -> int:
    def body(run: Run) -> None:
        run.step = "tunnel"
        emit(f"tunnel: {'up' if tunnel.is_up(_port()) else 'down'}")

    return _execute("tunnel-status", body)


def run_go_live(synthetic: bool = False, use_tunnel: bool = True) -> int:
    """serve-up, invite-links, tunnel-up, serve-status. Everything that can be refused is checked
    before anything starts. Success starts the usage window (D155)."""

    def body(run: Run) -> None:
        url = _database(synthetic)
        if not use_tunnel and not synthetic:
            raise Refusal(TUNNEL_OFF_NEEDS_SYNTHETIC)
        run.step = "invite file"
        path = _invite_path(synthetic)
        run.step = "public url"
        _require_own_port(url)
        base_url = _base_url(local=not use_tunnel)
        if use_tunnel:
            run.step = "tunnel"
            tunnel.host()  # refuses a missing or logged-out CLI before anything starts
            tunnel.require_off_or_own(_port())  # and a Funnel that is another port's (D160)
        _serve_up(run, url)
        emit("serve-up: ok")
        _invite(run, url, path, base_url)
        emit("invite-links: ok")
        if use_tunnel:
            _tunnel_up(run)
            emit("tunnel-up: ok")
        else:
            emit("tunnel: skipped (TUNNEL=0)")
        run.step = "usage window"
        links.start_window(url)
        if _status(run, url):
            emit(NOT_COUNTED)

    return _execute("go-live", body)


def run_go_dark(synthetic: bool = False) -> int:
    """revoke-all, tunnel-down, serve-down. Every step is tried even if an earlier one failed."""
    try:
        url = _database(synthetic)
    except Exception:
        url = ""

    def revoke(run: Run) -> None:
        _revoke(run, url or _database(synthetic))

    def turn_off(run: Run) -> None:
        try:
            _tunnel_down(run)
        except tunnel.CliMissing:  # nothing on this machine could have started one
            emit(f"tunnel: {tunnel.CliMissing.reason}")

    steps: Sequence[tuple[str, Callable[[Run], None]]] = (
        ("revoke-all", revoke),
        ("tunnel-down", turn_off),
        ("serve-down", _serve_down),
    )
    failed = [_execute(name, body) for name, body in steps]
    if any(failed):
        emit("go-dark: failed")
        return 1
    emit("go-dark: ok")
    return 0


def _owner() -> str:
    owner = GoLiveSettings().gcw_owner_member.strip()
    if not owner:
        raise Refusal(NO_OWNER)
    return owner


def run_reset_window(synthetic: bool = False) -> int:
    def body(run: Run) -> None:
        url = _database(synthetic)
        owner = _owner()
        run.step = "docker"
        docker.start_database()
        run.step = "usage"
        try:
            result = usage.reset_window(url, owner)
        except usage.UnknownOwner:
            raise Refusal(UNKNOWN_OWNER) from None
        emit(f"usage rows of members: {result.member_rows}")
        if result.member_rows:
            raise Refusal(MEMBERS_USED)
        emit(f"window: {'reset' if result.reset else 'not started'}")

    return _execute("reset-window", body)


def run_usage_summary(synthetic: bool = False) -> int:
    def body(run: Run) -> None:
        url = _database(synthetic)
        owner = _owner()
        run.step = "docker"
        docker.start_database()
        run.step = "usage"
        try:
            read = usage.read(url, owner)
        except usage.UnknownOwner:
            raise Refusal(UNKNOWN_OWNER) from None
        except usage.NoWindow:
            raise Refusal(NO_WINDOW) from None
        counted = read.summary
        emit(
            *_window_lines(usage.Window(read.start, read.end, read.over)),
            f"links issued: {counted.links_issued}",
            f"active members, total: {counted.active_total}",
            f"active members, days 1-7: {counted.active_first_week}",
            f"active members, days 8-14: {counted.active_second_week}",
            f"page loads, activity: {counted.activity_loads}",
            f"page loads, wrapped: {counted.wrapped_loads}",
            f"refused requests: {counted.refused}",
        )

    return _execute("usage-summary", body)
