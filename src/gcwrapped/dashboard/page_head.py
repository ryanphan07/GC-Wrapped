"""The head of the HTML the dashboard sends before its JavaScript runs.

`st.set_page_config` changes the title only in a browser that runs the app. A program that reads
just the HTML sees Streamlit's own `static/index.html`, so the image build rewrites that file
(dashboard/Dockerfile). The text is fixed: nothing about a link, a chat or a member."""

from pathlib import Path

ORIGINAL_TITLE = "<title>Streamlit</title>"
HEAD = '<title>GC Wrapped</title>\n    <meta name="robots" content="noindex, nofollow" />'


def rewrite_head(html: str) -> str:
    """`html` with our title and a robots tag; ValueError unless Streamlit's title is there once."""
    if html.count(ORIGINAL_TITLE) != 1:
        raise ValueError(f"expected exactly one {ORIGINAL_TITLE} in index.html")
    return html.replace(ORIGINAL_TITLE, HEAD)


def main() -> None:
    import streamlit

    index = Path(streamlit.__file__).parent / "static" / "index.html"
    index.write_text(rewrite_head(index.read_text(encoding="utf-8")), encoding="utf-8")
    print("page head: rewritten")


if __name__ == "__main__":
    main()
