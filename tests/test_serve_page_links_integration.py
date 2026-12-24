"""The labeled link between serve mode's two pages, the only way between them: the page list is
hidden.

Streamlit is in the dashboard dependency group (`make sync`), which the unit-test job lacks.
"""

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("streamlit")

import streamlit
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
FORWARD = ":material/arrow_forward:"
BACK = ":material/arrow_back:"
BOTTOM = 3  # RootContainer.BOTTOM: AppTest has no accessor for the bottom area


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


def _icons(app: AppTest) -> list[str]:
    return [link.proto.icon for link in app.get("page_link")]


def _bordered(app: AppTest) -> list[list[str]]:
    """The page-link labels inside each bordered container of the bottom area."""
    found: list[list[str]] = []
    nodes = [app._tree.children[BOTTOM]] if BOTTOM in app._tree.children else []
    while nodes:
        node: Any = nodes.pop()  # AppTest has no typed accessor for a block's proto
        if node.type == "flex_container" and node.proto.flex_container.border:
            found.append([link.proto.label for link in node.get("page_link")])
        nodes.extend(getattr(node, "children", {}).values())
    return found


def test_the_page_link_carries_the_token_to_the_other_page(token: str) -> None:
    app = _open(token)
    assert [link.proto.query_string for link in app.get("page_link")] == [f"k={token}"]
    app = app.switch_page(ACTIVITY).run()
    assert [link.proto.query_string for link in app.get("page_link")] == [f"k={token}"]


def test_each_page_links_to_the_other(token: str) -> None:
    app = _open(token)
    assert app.title[0].value == "Wrapped" and _links(app) == [TO_ACTIVITY]
    assert _icons(app) == [FORWARD] and _bordered(app) == [[TO_ACTIVITY[0]]]
    app = app.switch_page(ACTIVITY).run()
    assert app.title[0].value == "Activity" and _links(app) == [TO_WRAPPED]
    assert _icons(app) == [BACK] and _bordered(app) == [[TO_WRAPPED[0]]]
    app = app.switch_page(WRAPPED).run()
    assert app.title[0].value == "Wrapped" and _links(app) == [TO_ACTIVITY]
    assert _icons(app) == [FORWARD] and _bordered(app) == [[TO_ACTIVITY[0]]]


def test_the_page_list_is_hidden(token: str, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    real = streamlit.navigation

    def record(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(streamlit, "navigation", record)
    app = _open(token)
    assert seen.get("position") == "hidden"
    assert app.title[0].value == "Wrapped"
    assert [link.proto.query_string for link in app.get("page_link")] == [f"k={token}"]


@pytest.mark.parametrize("bad", [None, "x" * 43])
def test_a_missing_or_unknown_token_gets_no_link(token: str, bad: str | None) -> None:
    app = _open(bad)
    assert [e.value for e in app.text] == [session.REFUSED]
    assert _links(app) == [] and _bordered(app) == []


def test_a_link_revoked_between_two_clicks_gets_no_link(served: Warehouse, token: str) -> None:
    app = _open(token)
    assert _links(app) == [TO_ACTIVITY]
    links.revoke(served.url, ANA1)
    app = app.switch_page(ACTIVITY).run()
    assert [e.value for e in app.text] == [session.REFUSED]
    assert _links(app) == [] and _bordered(app) == []


def test_a_database_failure_gets_no_link(token: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GCW_SERVE_PASSWORD", "wrong")
    app = _open(token)
    assert [e.value for e in app.error] == [session.UNAVAILABLE]
    assert _links(app) == [] and _bordered(app) == []
