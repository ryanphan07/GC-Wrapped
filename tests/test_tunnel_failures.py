"""A `tailscale` that hangs, will not run or answers nonsense must never read as "Funnel is off"."""

from pathlib import Path

import pytest

from gcwrapped.serve import tunnel
from tailscale_stub import FakeTailscale

PORT = 8601


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeTailscale:
    monkeypatch.setenv("PATH", str(tmp_path))
    return FakeTailscale(tmp_path)


def _replace_cli(directory: Path, script: str) -> None:
    path = directory / "tailscale"
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def _status_breaks_on_off(fake: FakeTailscale, code: int) -> None:
    """`funnel ... off` exits `code` and leaves a status that cannot be read; all else as before."""
    (fake.directory / "tailscale").rename(fake.directory / "inner")
    _replace_cli(
        fake.directory,
        f"""#!/bin/sh
case "$*" in
  "funnel --https=443 off")
    printf 'sentinel, not JSON' > '{fake.directory}/funnel.json'
    exit {code} ;;
esac
exec '{fake.directory}/inner' "$@"
""",
    )


def test_a_failed_off_with_an_unreadable_status_is_not_reported_as_off(
    fake: FakeTailscale,
) -> None:
    fake.published(fake.funnel(PORT))
    _status_breaks_on_off(fake, 1)

    with pytest.raises(tunnel.FunnelStillUp):
        tunnel.down(PORT)


def test_a_successful_off_is_accepted_when_the_status_cannot_be_read(fake: FakeTailscale) -> None:
    fake.published(fake.funnel(PORT))
    _status_breaks_on_off(fake, 0)

    assert tunnel.down(PORT)


def test_a_cli_that_cannot_be_run_is_an_error_not_an_off_funnel(fake: FakeTailscale) -> None:
    _replace_cli(fake.directory, "#!/nonexistent/interpreter\n")

    with pytest.raises(tunnel.TunnelError):
        tunnel.is_up(PORT)
    with pytest.raises(tunnel.StatusUnreadable):
        tunnel.down(PORT)


def test_a_hanging_cli_is_given_up_on(fake: FakeTailscale, monkeypatch: pytest.MonkeyPatch) -> None:
    _replace_cli(fake.directory, "#!/bin/sh\nexec /bin/sleep 30\n")
    monkeypatch.setattr(tunnel, "TIMEOUT_SECONDS", 0.2)

    with pytest.raises(tunnel.TunnelError):
        tunnel.is_up(PORT)


@pytest.mark.parametrize(
    "script",
    ["#!/bin/sh\nprintf '{}'\nexit 1\n", "#!/bin/sh\nprintf '[]'\n"],
    ids=["non-zero exit", "not an object"],
)
def test_an_answer_that_cannot_be_trusted_is_an_error(fake: FakeTailscale, script: str) -> None:
    _replace_cli(fake.directory, script)

    with pytest.raises(tunnel.TunnelError):
        tunnel.is_up(PORT)
