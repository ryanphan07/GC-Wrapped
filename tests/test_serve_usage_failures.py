"""A usage row that cannot be written (D155) costs the count, not the page, and the log names the
error's type only."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest

from gcwrapped.serve import access, links, session
from serve_support import ANA, T1, Warehouse, member_key, served

__all__ = ["served"]  # a fixture: imported so pytest finds it

pytestmark = pytest.mark.integration

APP = Path(__file__).resolve().parents[1] / "dashboard" / "serve.py"
BASE = "https://sentinelhost.tail1234.ts.net"


def _open(token: str) -> AppTest:
    app = AppTest.from_file(str(APP), default_timeout=60)
    app.query_params["k"] = token
    return app.run()


def _token(warehouse: Warehouse, path: Path) -> str:
    links.invite(warehouse.url, BASE, path)
    mine = member_key(T1, ANA)
    (line,) = [x for x in path.read_text(encoding="utf-8").splitlines() if mine in x]
    return line.split("?k=")[1]


def _no_usage_writes(warehouse: Warehouse) -> None:
    warehouse.execute("REVOKE ALL ON serve.usage FROM gcw_serve")


def _assert_logged_by_type_only(caplog: pytest.LogCaptureFixture, token: str) -> None:
    assert "usage not recorded (InsufficientPrivilege)" in caplog.text
    for secret in ("SENTINEL", token, str(access.token_hash(token))):
        assert secret not in caplog.text


def test_the_page_still_shows_when_its_load_cannot_be_counted(
    served: Warehouse, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    token = _token(served, tmp_path / "invite.csv")
    _no_usage_writes(served)

    app = _open(token)

    assert not app.exception and not app.error
    assert app.title  # the page rendered, not only the chat's name
    assert served.execute("SELECT count(*) FROM serve.usage") == [(0,)]
    _assert_logged_by_type_only(caplog, token)


def test_a_bad_link_is_still_refused_when_the_refusal_cannot_be_counted(
    served: Warehouse, caplog: pytest.LogCaptureFixture
) -> None:
    token = "a" * 43
    _no_usage_writes(served)

    app = _open(token)

    assert not app.exception
    assert [t.value for t in app.text] == [session.REFUSED]
    _assert_logged_by_type_only(caplog, token)
