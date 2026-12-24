"""Every relative link, heading anchor and path the README names exists in the repo.

External addresses are not fetched. Nothing under data/ is looked at.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

_FENCE = re.compile(r"^```.*?^```$", re.MULTILINE | re.DOTALL)
_LINK = re.compile(r"\]\(([^)\s]+)\)|<(?:img|a)\s[^>]*?(?:src|href)=\"([^\"]+)\"")
_CODE = re.compile(r"`([^`\n]+)`")
_PATH = re.compile(r"\.?[\w-]+(?:\.[\w-]+)*(?:/[\w.-]*)+")


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces as hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(markdown: str) -> set[str]:
    headings = re.findall(r"^#{1,6} (.+)$", _FENCE.sub("", markdown), re.MULTILINE)
    return {slug(heading) for heading in headings}


def links(markdown: str) -> list[str]:
    return [first or second for first, second in _LINK.findall(_FENCE.sub("", markdown))]


def paths(markdown: str) -> list[str]:
    """Inline code that reads as a repo path. data/ is left out: it is not in the repo."""
    spans = _CODE.findall(_FENCE.sub("", markdown))
    return [s for s in spans if _PATH.fullmatch(s) and not s.startswith("data/")]


def broken(root: Path, markdown: str) -> list[str]:
    bad = [path for path in paths(markdown) if not (root / path).exists()]
    for link in links(markdown):
        if re.match(r"[a-z]+:", link):
            continue
        name, _, anchor = link.partition("#")
        target = root / (name or "README.md")
        if not target.exists():
            bad.append(link)
        elif anchor:
            text = target.read_text(encoding="utf-8") if name else markdown
            if anchor not in anchors(text):
                bad.append(link)
    return bad


def test_every_link_and_path_in_the_readme_exists() -> None:
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert links(readme) and paths(readme)
    assert broken(REPO, readme) == []


@pytest.mark.parametrize(
    "markdown",
    [
        "[a](docs/none.md)",
        "![a](docs/none.png)",
        '<img src="docs/none.png">',
        "[a](#none)",
        "[a](other.md#none)",
        "see `tests/none.py`",
    ],
)
def test_a_missing_target_is_reported(tmp_path: Path, markdown: str) -> None:
    (tmp_path / "README.md").write_text(markdown, encoding="utf-8")
    (tmp_path / "other.md").write_text("# Other\n", encoding="utf-8")
    assert len(broken(tmp_path, markdown)) == 1


def test_the_anchor_of_a_dated_heading() -> None:
    assert slug("D1 — 2026-01-02 — A (b): c") == "d1--2026-01-02--a-b-c"
