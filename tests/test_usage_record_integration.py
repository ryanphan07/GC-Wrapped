"""`make usage-record` with the real `usage.read` against gcw_test: the planted names, member ids,
chat names and links reach neither the branch, the commit message nor the pull request."""

import pytest

from gcwrapped import docker
from gcwrapped.serve import links, usage_record
from serve_support import (
    ANA,
    OWNER,
    SENDERS,
    SENTINEL,
    T1,
    TITLES,
    Warehouse,
    member_key,
    served,
)
from usage_record_support import Repos, repos

__all__ = ["repos", "served"]  # fixtures, used by name

pytestmark = pytest.mark.integration


def test_only_counts_leave_the_machine(
    served: Warehouse,
    repos: Repos,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(docker, "start_database", lambda: None)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    monkeypatch.setenv("GCW_OWNER_MEMBER", member_key(T1, OWNER))
    invite_file = tmp_path_factory.mktemp("invites") / "invite-links.csv"
    links.invite(served.url, "http://127.0.0.1:8601", invite_file)
    served.execute("INSERT INTO serve.go_live (started_at) VALUES (now() - interval '20 days')")
    served.execute(
        "INSERT INTO serve.usage (link_id, page, outcome, at) "
        "SELECT link_id, 'wrapped', 'ok', now() - interval '19 days' FROM serve.links"
    )

    assert usage_record.run() == 0

    (branch,) = [name for name in repos.branches() if name != "main"]
    leaving = "\n".join(
        (
            branch,
            repos.git("log", "-p", f"main..{branch}", at=repos.origin).split("diff --git")[0],
            *(
                line
                for line in repos.git("diff", f"main..{branch}", at=repos.origin).splitlines()
                if line.startswith("+")
            ),
            repos.gh_log.read_text(encoding="utf-8"),
            repos.gh_log.with_suffix(".log.body").read_text(encoding="utf-8"),
            capsys.readouterr().out,
        )
    )
    assert "active members 3;" in leaving  # Ana, Bo and Cy, by display name; not the owner
    private = [SENTINEL, ANA, *TITLES.values(), *TITLES]
    private += [member_key(thread, name) for thread, name, *_ in SENDERS]
    private += [str(row[0]) for row in served.execute("SELECT token_sha256 FROM serve.links")]
    rows = invite_file.read_text(encoding="utf-8")
    private += [word for word in rows.replace(",", "\n").split() if word.startswith("http")]
    assert len(private) > 20
    for value in private:
        if value.isdigit():  # a thread id: as a word of its own
            assert f" {value} " not in leaving, value
        else:
            assert value.lower() not in leaving.lower(), value
