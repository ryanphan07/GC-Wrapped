"""The labeled link between serve mode's two pages, for phones, where the sidebar is closed.

Streamlit is in the dashboard dependency group (`make sync`), which the unit-test job lacks.
"""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest

from gcwrapped.serve import links, session
from serve_support import ANA, T1, Warehouse, member_key, served
from test_serve_integration import _issue

__all__ = ["served"]  # a fixture, used by name

pytestmark = pytest.mark.integration

APP = Path(__file__).resolve().parents[1] / "dashboard" / "serve.py"
ACTIVITY = "serve_views/activity.py"
WRAPPED = "serve_views/wrapped.py"
ANA1 = member_key(T1, ANA)
TO_ACTIVITY = ("See the chat's activity", "activity")
TO_WRAPPED = ("Back to your Wrapped", "")  # the default page has the empty url path


@pytest.fixture
def token(served: Warehouse, tmp_path: Path) -> str:
    return _issue(served, tmp_path / "invite.csv")[ANA1]


def _open(token: str | None) -> AppTest:
    app = AppTest.from_file(str(APP), default_timeout=60)
    if token is not None:
        app.query_params["k"] = token
    return app.run()


def _links(app: AppTest) -> list[tuple[str, str]]:
    assert not app.exception
    return [(link.proto.label, link.proto.page) for link in app.get("page_link")]


def test_each_page_links_to_the_other(token: str) -> None:
    app = _open(token)
    assert app.title[0].value == "Wrapped" and _links(app) == [TO_ACTIVITY]
    app = app.switch_page(ACTIVITY).run()
    assert app.title[0].value == "Activity" and _links(app) == [TO_WRAPPED]
    app = app.switch_page(WRAPPED).run()
    assert app.title[0].value == "Wrapped" and _links(app) == [TO_ACTIVITY]


@pytest.mark.parametrize("bad", [None, "x" * 43])
def test_a_missing_or_unknown_token_gets_no_link(token: str, bad: str | None) -> None:
    app = _open(bad)
    assert [e.value for e in app.text] == [session.REFUSED]
    assert _links(app) == []


def test_a_link_revoked_between_two_clicks_gets_no_link(served: Warehouse, token: str) -> None:
    app = _open(token)
    assert _links(app) == [TO_ACTIVITY]
    links.revoke(served.url, ANA1)
    app = app.switch_page(ACTIVITY).run()
    assert [e.value for e in app.text] == [session.REFUSED]
    assert _links(app) == []


def test_a_database_failure_gets_no_link(token: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GCW_SERVE_PASSWORD", "wrong")
    app = _open(token)
    assert [e.value for e in app.error] == [session.UNAVAILABLE]
    assert _links(app) == []
