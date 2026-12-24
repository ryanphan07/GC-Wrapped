"""`make redeploy` with the real consent-coverage, reset-window, go-live and last check against
gcw_test. Docker, Tailscale and the ingest (an external `make`) are the stand-ins.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from gcwrapped import consent_coverage, real_ingest
from gcwrapped.serve import commands, redeploy
from serve_support import ANA, T1, Warehouse, member_key, served
from test_serve_integration import Fakes, _usage, fakes, host

__all__ = ["fakes", "host", "served"]  # fixtures, used by name

pytestmark = pytest.mark.integration


@pytest.fixture
def redeploying(
    served: Warehouse, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Fakes:
    """A redeploy whose preflight has nothing real to look at but the settings."""
    # what consent-coverage reads besides the serve fixture's tables
    served.execute(
        "CREATE TABLE analytics.dim_members AS "
        "SELECT thread_id, sender_name AS member_name, count(*) AS message_count "
        "FROM analytics.fct_messages GROUP BY thread_id, sender_name"
    )

    def ingest(env_file: str, *, show: Callable[[str], None]) -> int:
        show("rows inserted: 0")
        return 0

    # its default database start is bound when the module loads, so the `host` stub misses it
    coverage = consent_coverage.run
    monkeypatch.setattr(consent_coverage, "run", lambda: coverage(start_db=lambda: None))
    monkeypatch.setattr(real_ingest, "run", ingest)
    monkeypatch.setattr(real_ingest, "check_guards", lambda env_file: None)
    monkeypatch.setattr(redeploy, "_check_checkout", lambda: ([], True))
    monkeypatch.setattr(redeploy, "_check_disk", lambda: [])
    monkeypatch.setattr(redeploy, "_check_docker", lambda: [])
    monkeypatch.setenv("GCW_LABEL_DIR", str(tmp_path))
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    return fakes


def test_a_redeploy_opens_a_window_and_a_second_keeps_it_once_a_friend_has_looked(
    served: Warehouse, redeploying: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    assert redeploy.run() == 0
    first = capsys.readouterr().out.splitlines()
    for line in (
        "consent-coverage: ok",
        "window: not started",
        "links issued: 6",
        "go-live: ok",
        "check: window open",
        "check: links working 6",
        "check: pages ok",
        "check: tunnel up",
        "redeploy: ok",
    ):
        assert line in first
    # the synthetic warehouse has a sender who answered local and one who has not answered
    assert any(line.startswith("consent: answered local ") for line in first)
    (started,) = served.execute("SELECT started_at FROM serve.go_live")

    _usage(served, member_key(T1, ANA))
    assert redeploy.run() == 0
    second = capsys.readouterr().out.splitlines()
    assert f"reset-window: refused: {commands.MEMBERS_USED}" in second
    assert any(line.startswith("window: the old one runs on, ends ") for line in second)
    assert served.execute("SELECT started_at FROM serve.go_live") == [started]
    printed = "\n".join(first + second)
    assert "sentinel" not in printed.lower()


def test_a_page_check_that_fails_stops_go_live_and_says_the_pages_do_not_load(
    served: Warehouse,
    redeploying: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(commands, "_pages", lambda: "failed")
    redeploying.serving = redeploying.tunnel = True
    assert redeploy.run() == 1
    lines = capsys.readouterr().out.splitlines()
    assert f"go-live: refused: {commands.PAGES_NOT_OK}" in lines
    assert "redeploy: failed at step 4 of 5: go-live" in lines
    assert "public: those pages do not load right now" in lines
