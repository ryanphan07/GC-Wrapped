"""A throwaway origin and checkout holding copies of the documents `make usage-record` edits, and a
stand-in `gh` that only writes down what it was given. Nothing here can reach the real origin."""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from gcwrapped.serve import usage_record

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = ("METRICS.md", "README.md", "docs/plan.md", ".github/pr-guard.json")
GH = """#!/bin/sh
printf '%s\\n' "$@" > "$GH_LOG"
while [ $# -gt 0 ]; do
    if [ "$1" = --body-file ]; then cp "$2" "$GH_LOG.body"; fi
    shift
done
[ -z "$GH_FAILS" ] || exit 1
echo https://github.com/someone/somewhere/pull/7
"""


@dataclass
class Repos:
    origin: Path
    checkout: Path
    gh_log: Path
    temp: Path  # where the command puts its worktrees

    def git(self, *arguments: str, at: Path | None = None) -> str:
        done = subprocess.run(
            ["git", "-C", str(at or self.checkout), *arguments],
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip()

    def branches(self) -> list[str]:
        return self.git("branch", "--format=%(refname:short)", at=self.origin).splitlines()

    def state(self) -> tuple[str, str, str]:
        return (
            self.git("symbolic-ref", "--short", "HEAD"),
            self.git("rev-parse", "HEAD"),
            self.git("status", "--porcelain"),
        )


@pytest.fixture
def repos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repos:
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Synthetic")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "synthetic@example.invalid")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    seed = tmp_path / "seed"
    for name in DOCUMENTS:
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, seed / name)
    origin, checkout, temp = tmp_path / "origin.git", tmp_path / "checkout", tmp_path / "temp"
    temp.mkdir()
    for command in (
        ["git", "init", "--quiet", "-b", "main", str(seed)],
        ["git", "-C", str(seed), "add", "."],
        ["git", "-C", str(seed), "commit", "--quiet", "-m", "seed"],
        ["git", "clone", "--quiet", "--bare", str(seed), str(origin)],
        ["git", "clone", "--quiet", str(origin), str(checkout)],
    ):
        subprocess.run(command, check=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(GH, encoding="utf-8")
    (bin_dir / "gh").chmod(0o755)
    gh_log = tmp_path / "gh.log"
    monkeypatch.setenv("PATH", str(bin_dir), prepend=":")
    monkeypatch.setenv("GH_LOG", str(gh_log))
    monkeypatch.setenv("GH_FAILS", "")
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    monkeypatch.setattr(usage_record, "GIT_ROOT", checkout)
    return Repos(origin, checkout, gh_log, temp)
