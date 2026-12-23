"""`tailscale` on PATH, faked: it is an external binary, and Funnel is state of the whole machine,
so no test may run the real one.

The two fixtures are the suite-wide guard (conftest imports them): a `tailscale` ahead of any real
one on PATH, which fails the test that runs it. A test that wants an answer from the CLI puts a
FakeTailscale on PATH instead.
"""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

HOST = "sentinelhost.tail1234.ts.net"
RAN = "a test ran `tailscale` without installing its own stub"


class Guard:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._ran = directory / "ran"
        script = directory / "tailscale"
        # Non-zero, so the code under test sees a CLI that does not answer.
        script.write_text(f"#!/bin/sh\n: > '{self._ran}'\nexit 97\n", encoding="utf-8")
        script.chmod(0o755)

    def check(self) -> None:
        """Fail if the guard's `tailscale` ran since the last check. A marker file, not the exit
        status: the code under test turns a failed command into an ordinary refusal."""
        if self._ran.exists():
            self._ran.unlink()
            pytest.fail(RAN, pytrace=False)


@pytest.fixture(scope="session", autouse=True)
def tailscale_guard(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Guard]:
    guard = Guard(tmp_path_factory.mktemp("no-tailscale"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PATH", f"{guard.directory}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
        yield guard


@pytest.fixture(autouse=True)
def _no_test_runs_tailscale(tailscale_guard: Guard) -> Iterator[None]:
    yield
    tailscale_guard.check()


class FakeTailscale:
    """A `tailscale` that prints what the test set for each subcommand and records calls. It uses
    shell builtins only, so it works where PATH holds nothing else."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.state("Running", HOST + ".")
        self.published(None)
        self.exit("up", 0)
        self.exit("off", 0)
        script = directory / "tailscale"
        script.write_text(
            f"""#!/bin/sh
cd '{directory}'
printf '%s\\n' "$*" >> calls
show() {{ while IFS= read -r line || [ -n "$line" ]; do printf '%s\\n' "$line"; done < "$1"; }}
case "$*" in
  "status --json") show status.json ;;
  "funnel status --json") show funnel.json ;;
  "funnel --bg"*)
    read -r code < up.exit
    [ "$code" = 0 ] && [ -f after.json ] && show after.json > funnel.json
    exit "$code" ;;
  "funnel --https=443 off")
    read -r code < off.exit
    [ "$code" = 0 ] && printf '{{}}' > funnel.json
    exit "$code" ;;
esac
""",
            encoding="utf-8",
        )
        script.chmod(0o755)

    def state(self, backend: str, name: str) -> None:
        (self.directory / "status.json").write_text(
            json.dumps({"BackendState": backend, "Self": {"DNSName": name}}), encoding="utf-8"
        )

    @staticmethod
    def funnel(port: int, funnel: bool = True) -> dict[str, object]:
        address = f"{HOST}:443"
        return {
            "TCP": {"443": {"HTTPS": True}},
            "Web": {address: {"Handlers": {"/": {"Proxy": f"http://127.0.0.1:{port}"}}}},
            "AllowFunnel": {address: funnel},
        }

    @staticmethod
    def foreground(config: dict[str, object]) -> dict[str, object]:
        """`config` as served by a `tailscale funnel` or `serve` left running in a terminal."""
        return {"Foreground": {"sentinel-session": config}}

    @staticmethod
    def tcp_forward(port: int, funnel: bool = False) -> dict[str, object]:
        """Port 443 passed through as raw TCP to a local port: no `Web` entry."""
        return {
            "TCP": {"443": {"TCPForward": f"127.0.0.1:{port}"}},
            "AllowFunnel": {f"{HOST}:443": funnel},
        }

    def published(self, config: dict[str, object] | None) -> None:
        (self.directory / "funnel.json").write_text(json.dumps(config or {}), encoding="utf-8")

    def unreadable(self) -> None:
        (self.directory / "funnel.json").write_text("sentinel, not JSON", encoding="utf-8")

    def after_up(self, config: dict[str, object]) -> None:
        (self.directory / "after.json").write_text(json.dumps(config), encoding="utf-8")

    def exit(self, which: str, code: int) -> None:
        (self.directory / f"{which}.exit").write_text(f"{code}\n", encoding="utf-8")

    def calls(self) -> list[str]:
        log = self.directory / "calls"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def changes(self) -> list[str]:
        """The calls that would change this machine's Funnel."""
        return [c for c in self.calls() if c.startswith("funnel") and c != "funnel status --json"]
