"""Retake the README's pictures (docs/img) from the synthetic dev stack. One command, from the repo:

    uv run --no-project --with playwright==1.66.1 python scripts/readme_screenshots.py

Playwright and its Chromium come from a throwaway environment, not the project's dependencies.
Needs a built, embedded and tagged gcw_dev (README quickstart). Every make call names ENV_FILE=.env
and the dev ports, so a real stack is never touched. It starts the dashboard and serve mode, issues
synthetic invite links, takes the pictures, then revokes the links and stops serve; `make down`
stops the rest. Look at each picture before committing it.

If Chromium cannot start for a missing system library, install them once:
`sudo uvx --from playwright==1.66.1 playwright install-deps chromium`.
"""

import csv
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Browser, Page, sync_playwright  # type: ignore[import-not-found]

REPO = Path(__file__).resolve().parents[1]
IMAGES = REPO / "docs" / "img"
DASHBOARD = "http://localhost:8501"
INVITES = Path(tempfile.gettempdir()) / f"gcw-synthetic-eval-{os.getuid()}" / "invite-links.csv"
QUESTION = "what time are we meeting at the train station"
MEMBER = "Ana Ruiz"
SERVE = "http://127.0.0.1:8601"
# GCW_PUBLIC_URL is pinned: without it the links name this machine's Tailscale host, which is the
# public address of whatever Funnel publishes, not the dev serve container.
SETTINGS = (
    "ENV_FILE=.env",
    "DASHBOARD_PORT=8501",
    "GCW_SERVE_PORT=8601",
    f"GCW_PUBLIC_URL={SERVE}",
)


def make(*args: str) -> None:
    # Without the throwaway VIRTUAL_ENV, so the project's own uv environment is used quietly.
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    subprocess.run(["make", *args, *SETTINGS], cwd=REPO, check=True, env=env)


def open_page(browser: Browser, url: str, ready: str, *, phone: bool = False) -> Page:
    page = browser.new_page(
        viewport={"width": 390 if phone else 1280, "height": 844 if phone else 880},
        device_scale_factor=2 if phone else 1,
        is_mobile=phone,
        has_touch=phone,
    )
    page.goto(url)
    page.get_by_text(ready).first.wait_for(timeout=60_000)
    page.wait_for_timeout(4_000)  # charts draw after their headings
    return page


def fit_height(page: Page) -> None:
    """Streamlit scrolls inside its own container, so a full-page shot needs a taller window."""
    height = page.evaluate("document.querySelector('[data-testid=stMain]').scrollHeight")
    size = page.viewport_size
    page.set_viewport_size({"width": size["width"], "height": max(size["height"], height)})
    page.wait_for_timeout(2_000)


def serve_link(browser: Browser) -> str:
    """MEMBER's link in the chat where they typed the most: the fullest card."""
    with INVITES.open(encoding="utf-8", newline="") as file:
        rows = [list(row) for row in csv.reader(file)]
    links = [row[-1] for row in rows if row and row[0].startswith(MEMBER)]
    if not links or not all(link.startswith(f"{SERVE}/") for link in links):
        sys.exit("refused: the invite links do not all point at the local dev serve port")

    def typed(link: str) -> int:
        page = open_page(browser, link, "Messages typed", phone=True)
        found = re.search(r"Messages typed: ([\d,]+)", page.inner_text("body"))
        page.close()
        return int(found[1].replace(",", "")) if found else 0

    return max(links, key=typed)


def shoot(browser: Browser) -> None:
    page = open_page(browser, DASHBOARD, "Messages by hour of day")
    fit_height(page)
    page.screenshot(path=IMAGES / "dashboard.png")

    page = open_page(browser, f"{DASHBOARD}/wrapped", "Messages typed")
    page.screenshot(path=IMAGES / "wrapped.png")

    page = open_page(browser, f"{DASHBOARD}/ask", "stores nothing")
    box = page.get_by_placeholder("Ask a question about the chat")
    box.fill(QUESTION)
    box.press("Enter")
    page.get_by_text(re.compile(r"^\[\d+\] ")).first.wait_for(timeout=600_000)
    page.wait_for_timeout(2_000)
    page.screenshot(path=IMAGES / "ask.png")

    page = open_page(browser, serve_link(browser), "Messages typed", phone=True)
    page.screenshot(path=IMAGES / "wrapped-phone.png")


def main() -> None:
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
    make("dashboard-up")
    try:
        make("serve-up", "SYNTHETIC=1")
        make("invite-links", "SYNTHETIC=1")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            shoot(browser)
            browser.close()
    finally:
        make("revoke-all", "SYNTHETIC=1")
        make("serve-down")


if __name__ == "__main__":
    main()
