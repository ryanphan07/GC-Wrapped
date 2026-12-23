"""No tracked source file holds an invisible control character.

A literal backspace byte once stood where a regex word boundary was meant; editors and diffs do not
show it. Failures report path and line number only.
"""

import subprocess
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SUFFIXES = (".py", ".sql", ".yml", ".toml")


def test_no_tracked_source_file_has_a_control_character() -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.split("\0")
    paths = [p for p in listed if p.endswith(SUFFIXES) and not p.startswith("data/")]
    assert paths

    found = [
        f"{path}:{number}"
        for path in paths
        # Split the bytes on "\n" only: str.splitlines() would swallow some control characters.
        for number, line in enumerate((REPO / path).read_bytes().split(b"\n"), start=1)
        if any(c != "\t" and unicodedata.category(c) == "Cc" for c in line.decode("utf-8"))
    ]

    assert found == []
