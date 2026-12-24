from pathlib import Path

import pytest

from gcwrapped.dashboard.page_head import rewrite_head

PAGE = "<head>\n    <title>Streamlit</title>\n</head>"


def test_replaces_the_title_and_adds_the_robots_tag() -> None:
    assert rewrite_head(PAGE) == (
        "<head>\n    <title>GC Wrapped</title>\n"
        '    <meta name="robots" content="noindex, nofollow" />\n</head>'
    )


@pytest.mark.parametrize("html", ["<head></head>", PAGE + PAGE])
def test_refuses_unless_the_title_is_there_once(html: str) -> None:
    with pytest.raises(ValueError):
        rewrite_head(html)


@pytest.mark.integration
def test_installed_streamlit_page_can_be_rewritten() -> None:
    streamlit = pytest.importorskip("streamlit")
    index = Path(streamlit.__file__).parent / "static" / "index.html"

    html = rewrite_head(index.read_text(encoding="utf-8"))

    assert html.count("<title>GC Wrapped</title>") == 1
    assert "<title>Streamlit</title>" not in html
