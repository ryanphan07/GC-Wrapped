"""Serve mode's pages (D154), run by Streamlit's AppTest against gcw_test as gcw_serve.

Streamlit is in the dashboard dependency group (`make sync`), which the unit-test job lacks.
"""

import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest

from gcwrapped.serve import access, links, session
from serve_support import (
    ANA,
    BO,
    CY,
    LEE,
    NIA,
    OWNER,
    SENTINEL,
    T1,
    T2,
    TEXT,
    TITLES,
    ZED,
    Warehouse,
    member_key,
    served,
)
from test_serve_integration import BASE, _issue

pa = pytest.importorskip("pyarrow")  # comes with streamlit; no type stubs

__all__ = ["served"]  # a fixture, used by name

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "dashboard" / "serve.py"
ACTIVITY = "serve_views/activity.py"
WRAPPED = "serve_views/wrapped.py"
ANA1, ANA2 = member_key(T1, ANA), member_key(T2, ANA)
BO1, CY2 = member_key(T1, BO), member_key(T2, CY)


@pytest.fixture
def tokens(served: Warehouse, tmp_path: Path) -> dict[str, str]:
    return _issue(served, tmp_path / "invite.csv")


def _open(token: str | None = None, **params: str) -> AppTest:
    app = AppTest.from_file(str(APP), default_timeout=60)
    if token is not None:
        app.query_params["k"] = token
    for name, value in params.items():
        app.query_params[name] = value
    return app.run()


def _page(app: AppTest, page: str) -> AppTest:
    return app.switch_page(page).run()


def _everything(app: AppTest) -> str:
    """Every string the page put on screen, tables and charts' data included."""
    elements = (*app.title, *app.text, *app.markdown, *app.caption, *app.error, *app.info,
                *app.exception, *app.subheader)  # fmt: skip
    shown = [str(e.value) for e in elements]
    shown += [f"{m.label} {m.value}" for m in app.metric]
    shown += [str(d.value.to_dict("records")) for d in app.dataframe]
    return "\n".join(shown)


def _elements(node: Any) -> list[Any]:
    """Every element on the page's main area in screen order, containers walked into."""
    children = getattr(node, "children", None)
    if children is None:
        return [node]
    return [found for key in sorted(children) for found in _elements(children[key])]


def _kinds(app: AppTest) -> list[str]:
    return [element.type for element in _elements(app.main)]


def _texts(app: AppTest) -> list[str]:
    return [str(e.value) for e in app.text]


def _refusal_page(app: AppTest) -> list[tuple[str, str]]:
    assert not app.exception
    return [(e.type, str(e.value)) for e in _elements(app.main)]


REFUSAL = [("title", "GC Wrapped"), ("text", session.REFUSED)]


def _no_opt_out(app: AppTest) -> None:
    """No caption at all and no opt-out wording anywhere (D157)."""
    assert not app.caption and not app.markdown and not app.sidebar.caption
    shown = _everything(app).lower()
    assert "opt out" not in shown and "opt-out" not in shown and "opted" not in shown


def _names(app: AppTest) -> list[str]:
    """Activity's leaderboard: after the chat's name, each member's card is a name and its lines."""
    return _texts(app)[1::2]


def _cards(app: AppTest) -> dict[str, list[str]]:
    return {n: lines.split("\n") for n, lines in zip(_names(app), _texts(app)[2::2], strict=True)}


def _subheaders(app: AppTest) -> list[str]:
    return [str(e.value) for e in app.subheader]


def _chart_rows(app: AppTest, index: int) -> list[dict[str, Any]]:
    chart = [e for e in _elements(app.main) if e.type == "vega_lite_chart"][index]
    data = chart.proto.datasets[0].data.data if chart.proto.datasets else chart.proto.data.data
    rows: list[dict[str, Any]] = pa.ipc.open_stream(data).read_all().to_pylist()
    return rows


def _first_chart(app: AppTest) -> list[dict[str, Any]]:
    return _chart_rows(app, 0)


def _usage(warehouse: Warehouse) -> list[tuple[object, ...]]:
    return warehouse.execute(
        "SELECT l.member_key, u.page, u.outcome FROM serve.usage AS u "
        "LEFT JOIN serve.links AS l USING (link_id) ORDER BY u.at"
    )


def test_a_link_shows_its_members_card_and_their_threads_activity(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    app = _open(tokens[ANA1])
    assert not app.exception and not app.error
    assert _kinds(app) == ["title", "text", "text", "text"]
    assert app.title[0].value == "Wrapped"
    chat, name, card = _texts(app)
    assert chat == TITLES[T1] and name == ANA and "Messages typed: 5" in card
    _no_opt_out(app)
    assert app.query_params["k"] == tokens[ANA1]  # kept, so a refresh still works
    for other in (BO, CY, OWNER, LEE, TITLES[T2]):
        assert other not in _everything(app)

    app = _page(app, ACTIVITY)
    assert not app.exception and not app.error
    assert _kinds(app) == [
        "title",
        "text",
        *["metric"] * 4,
        "subheader",
        "vega_lite_chart",
        "subheader",
        "vega_lite_chart",
        "subheader",
        *["text"] * 6,  # three members, each a name and its lines
    ]
    assert app.title[0].value == "Activity"
    assert _texts(app)[0] == TITLES[T1] and not app.dataframe  # a table is cut off on a phone
    assert [(m.label, m.value) for m in app.metric][:2] == [("Messages", "10"), ("Members", "3")]
    # consent yes by name, most messages first; no "Others" card for the local sender
    assert _names(app) == [ANA, BO, OWNER]
    _no_opt_out(app)
    shown = _everything(app)
    for hidden in (CY, LEE, NIA, ZED, TEXT, TITLES[T2]):
        assert hidden not in shown
    assert not app.selectbox and not app.text_input and not app.chat_input and not app.button


def test_the_refusal_says_to_open_the_sent_link_again() -> None:
    # A visit to the bare address lands here too.
    assert session.REFUSED == (
        "Open this page again from the link Ryan sent you. If that does not work, message Ryan."
    )


def test_a_joined_emoji_reaches_the_pages_whole(served: Warehouse, tokens: dict[str, str]) -> None:
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
    served.execute(
        "UPDATE analytics.fct_messages SET thread_title = %s WHERE thread_id = %s",
        f"{family} a\u200d \u202e",
        T1,
    )
    for table in ("analytics.fct_messages", "raw.sender_consent"):  # the profile is a view
        served.execute(
            f"UPDATE {table} SET sender_name = %s WHERE thread_id = %s AND sender_name = %s",
            family,
            T1,
            ANA,
        )
    chat, name = _texts(_open(tokens[ANA1]))[:2]
    assert chat == f"{family} a\ufffd \ufffd" and name == family


def test_a_joined_emoji_in_a_name_reaches_activity_whole(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
    for table in ("analytics.fct_messages", "raw.sender_consent"):  # the profile is a view
        served.execute(
            f"UPDATE {table} SET sender_name = %s WHERE thread_id = %s AND sender_name = %s",
            f"{family} a\u200d \u202e",
            T1,
            ANA,
        )
    app = _page(_open(tokens[ANA1]), ACTIVITY)
    assert not app.exception and _names(app)[0] == f"{family} a\ufffd \ufffd"


@pytest.mark.parametrize("title", [None, "", " \n\t "])
def test_a_chat_without_a_name_gets_no_empty_line(
    served: Warehouse, tokens: dict[str, str], title: str | None
) -> None:
    served.execute("UPDATE analytics.fct_messages SET thread_title = %s", title)
    app = _open(tokens[ANA1])
    assert not app.exception and _texts(app)[0] == ANA
    assert _kinds(_page(app, ACTIVITY))[:2] == ["title", "metric"]


def test_a_chat_name_cannot_carry_control_characters_to_the_page(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    served.execute(
        "UPDATE analytics.fct_messages SET thread_title = %s WHERE thread_id = %s",
        "SENTINELCHAT\x1b[2J\u202e",
        T1,
    )
    assert _texts(_open(tokens[ANA1]))[0] == "SENTINELCHAT\ufffd[2J\ufffd"


def test_each_member_card_says_what_the_table_did(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    served.execute(
        "UPDATE analytics.fct_messages SET reply_seconds = NULL "
        "WHERE thread_id = %s AND sender_name = %s",
        T1,
        BO,
    )
    cards = _cards(_page(_open(tokens[ANA1]), ACTIVITY))
    assert cards[ANA][:3] == [
        "5 messages, 15 words",
        "Median reply time: 2 minutes",
        "90th percentile reply: 2 minutes",
    ]
    assert cards[ANA][3] == "Top reaction given: none"  # it was on a local sender's message
    assert cards[ANA][4].startswith("Top reaction received: ")
    assert cards[BO][:2] == ["3 messages, 9 words", "Reply time: no replies yet"]
    assert cards[BO][3] == "Top reaction received: none"


@pytest.mark.parametrize(("days", "unit"), [(90, "day"), (91, "month")])
def test_a_long_chat_is_charted_by_month(
    served: Warehouse, tokens: dict[str, str], days: int, unit: str
) -> None:
    # the planted messages are on 5 and 6 January; move one so the thread spans `days`
    served.execute(
        "UPDATE analytics.fct_messages SET sent_at_local = "
        "timestamp '2026-01-05 09:00' + %s * interval '1 day' WHERE message_key = 'm1-0'",
        days,
    )
    app = _page(_open(tokens[ANA1]), ACTIVITY)
    assert not app.exception and _subheaders(app)[0] == f"Messages per {unit}"
    counts = [row["messages"] for row in _first_chart(app)]
    assert sum(counts) == 10
    # April is the far message's month; February and March stay on the axis as zeros
    if unit == "month":
        assert counts == [9, 0, 0, 1]
    else:  # one point per day from the first message to the last, silent days at zero
        assert len(counts) == 91 and counts[-1] == 1
        assert sum(counts[:2]) == 9 and counts[2:-1] == [0] * 88


@pytest.mark.parametrize(
    ("days", "titles"),
    [(90, ["date", "hour of day"]), (91, ["month", "hour of day"])],
)
def test_no_chart_can_be_dragged_or_zoomed(
    served: Warehouse, tokens: dict[str, str], days: int, titles: list[str]
) -> None:
    served.execute(
        "UPDATE analytics.fct_messages SET sent_at_local = "
        "timestamp '2026-01-05 09:00' + %s * interval '1 day' WHERE message_key = 'm1-0'",
        days,
    )
    app = _page(_open(tokens[ANA1]), ACTIVITY)
    charts = [e for e in _elements(app.main) if e.type == "vega_lite_chart"]
    specs = [json.loads(chart.proto.spec) for chart in charts]
    for chart, spec in zip(charts, specs, strict=True):
        # a selection bound to the scales is what pans on drag and zooms on the wheel
        assert '"bind"' not in chart.proto.spec
        # the one selection is the tapped value's
        assert chart.proto.spec.count('"params"') == 1 and "params" not in spec
        (selection,) = [p for layer in spec["layer"] for p in layer.get("params", [])]
        assert selection["name"] == "picked"
        assert selection["select"]["type"] == "point" and selection["select"]["on"] == "click"
        assert spec["layer"][0]["mark"]["tooltip"] is True
    encodings = [spec["layer"][0]["encoding"] for spec in specs]
    assert [encoding["x"]["title"] for encoding in encodings] == titles
    assert [encoding["y"]["title"] for encoding in encodings] == ["messages"] * 2


@pytest.mark.parametrize(
    ("days", "first", "zero", "last"),
    [
        (
            90,
            "Jan 5, 2026: 5 messages",
            "Jan 7, 2026: 0 messages",
            "Apr 5, 2026: 1 message",
        ),
        (91, "Jan 2026: 9 messages", "Feb 2026: 0 messages", "Apr 2026: 1 message"),
    ],
)
def test_each_point_and_bar_has_its_value_in_words(
    served: Warehouse, tokens: dict[str, str], days: int, first: str, zero: str, last: str
) -> None:
    served.execute(
        "UPDATE analytics.fct_messages SET sent_at_local = "
        "timestamp '2026-01-05 09:00' + %s * interval '1 day' WHERE message_key = 'm1-0'",
        days,
    )
    app = _page(_open(tokens[ANA1]), ACTIVITY)
    labels = [row["value_label"] for row in _chart_rows(app, 0)]
    assert labels[0] == first and zero in labels and labels[-1] == last
    hours = _chart_rows(app, 1)
    assert [row["value_label"] for row in hours] == [
        f"{h:02d}:00: {row['messages']} message{'' if row['messages'] == 1 else 's'}"
        for h, row in enumerate(hours)
    ]
    hour_labels = [row["value_label"] for row in hours]
    assert hour_labels[0] == "00:00: 0 messages" and hour_labels[9] == "09:00: 3 messages"


def test_a_count_in_a_value_label_has_a_thousands_separator(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    served.execute(
        "INSERT INTO analytics.fct_messages SELECT (jsonb_populate_record(m, "
        "jsonb_build_object('message_key', 'many-' || n))).* "
        "FROM analytics.fct_messages AS m, generate_series(1, 1200) AS n "
        "WHERE m.message_key = 'm1-0'"
    )
    app = _page(_open(tokens[ANA1]), ACTIVITY)
    for index in (0, 1):
        row = max(_chart_rows(app, index), key=lambda r: int(r["messages"]))
        assert row["messages"] > 1000
        assert row["value_label"].endswith(f": {row['messages']:,} messages")


def test_a_tapped_value_is_written_above_each_chart(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    app = _page(_open(tokens[ANA1]), ACTIVITY)
    charts = [e for e in _elements(app.main) if e.type == "vega_lite_chart"]
    assert len(charts) == 2
    for chart in charts:
        spec = json.loads(chart.proto.spec)
        bars, picking, text = spec["layer"]
        assert picking["encoding"] == bars["encoding"] and picking["mark"]["opacity"] == 0
        assert picking["params"][0]["select"]["nearest"] is True
        assert text["mark"]["type"] == "text"
        assert text["encoding"]["text"]["field"] == "value_label"
        assert text["transform"] == [{"filter": {"param": "picked", "empty": False}}]
        assert spec["padding"]["top"] == 28
        assert not chart.proto.selection_mode  # no rerun: the tap stays in the browser


def test_a_rerun_and_a_refresh_keep_the_address_and_load(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    app = _open(tokens[ANA1])
    again = app.run()
    assert again.query_params["k"] == tokens[ANA1]
    assert not again.error and _texts(again)[:2] == [TITLES[T1], ANA]
    # a refresh is a new session on the same address
    fresh = _open(again.query_params["k"])
    assert not fresh.error and _texts(fresh)[:2] == [TITLES[T1], ANA]
    assert [outcome for _, _, outcome in _usage(served)] == ["ok", "ok"]


def test_the_other_thread_is_another_link(served: Warehouse, tokens: dict[str, str]) -> None:
    app = _page(_open(tokens[CY2]), ACTIVITY)
    assert _names(app) == [CY, ANA, OWNER]
    assert _texts(app)[0] == TITLES[T2]
    assert BO not in _everything(app) and TITLES[T1] not in _everything(app)


@pytest.mark.parametrize("name", ["member_id", "member", "member_key", "thread_id", "link_id"])
def test_other_query_parameters_choose_nothing(
    served: Warehouse, tokens: dict[str, str], name: str
) -> None:
    other = T2 if name == "thread_id" else CY2
    app = _open(tokens[BO1], **{name: other})
    assert _texts(app)[:2] == [TITLES[T1], BO]
    app.query_params[name] = other
    app = _page(app, ACTIVITY)
    assert CY not in _everything(app) and TITLES[T2] not in _everything(app)
    # and without a link they open nothing at all
    assert _refusal_page(_open(None, **{name: other})) == _refusal_page(_open(None))


@pytest.mark.parametrize("held", [CY2, "0" * 64, "", 1, None])
def test_a_changed_session_value_reaches_nobody(
    served: Warehouse, tokens: dict[str, str], held: object
) -> None:
    app = _open(tokens[BO1])
    app.query_params.clear()  # an address without `?k=` leaves the session's value in charge
    app.session_state[session.LINK] = held
    assert _refusal_page(app.run()) == REFUSAL


def test_session_values_naming_a_member_are_ignored(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    app = _open(tokens[BO1])
    for name in ("member_key", "member_id", "thread_id", "link_id", session.PAGE):
        app.session_state[name] = CY2
    app = app.run()
    assert _texts(app)[:2] == [TITLES[T1], BO]
    shown = _everything(_page(app, ACTIVITY))
    assert CY not in shown and TITLES[T2] not in shown


def test_a_new_token_replaces_the_session_and_a_bad_one_ends_it(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    app = _open(tokens[BO1])
    app.query_params["k"] = tokens[CY2]  # whoever holds a link may open it
    assert _texts(app.run())[:2] == [TITLES[T2], CY]
    app.query_params["k"] = "x" * 43
    assert _refusal_page(app.run()) == REFUSAL
    assert _refusal_page(app.run()) == REFUSAL


def test_missing_unknown_malformed_and_revoked_tokens_get_one_page(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    links.revoke(served.url, ANA1)
    pages = [
        _refusal_page(_open(token))
        for token in (None, "x" * 43, "short", "", tokens[ANA1], access.token_hash(tokens[BO1]))
    ]
    assert pages == [REFUSAL] * len(pages)


@pytest.mark.parametrize("change", ["revoked", "consent"])
def test_a_link_stops_working_on_the_next_click(
    served: Warehouse, tokens: dict[str, str], change: str
) -> None:
    app = _open(tokens[ANA1])
    if change == "revoked":
        links.revoke(served.url, ANA1)
    else:
        served.consent(T1, ANA, "local")
    assert _refusal_page(_page(app, ACTIVITY)) == REFUSAL


def test_usage_counts_page_loads_and_one_refusal_per_session(
    served: Warehouse,
    tokens: dict[str, str],
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    app = _open(tokens[ANA1])
    app = app.run()  # a rerun of the same page is not another load
    app = _page(app, ACTIVITY).run()
    app = _page(app, WRAPPED)
    _open("x" * 43).run().run()
    assert _usage(served) == [
        (ANA1, "wrapped", "ok"),
        (ANA1, "activity", "ok"),
        (ANA1, "wrapped", "ok"),
        (None, None, "refused"),
    ]
    out = capfd.readouterr()
    logged = caplog.text + out.out + out.err
    stored = str(served.execute("SELECT * FROM serve.usage"))
    for secret in (tokens[ANA1], access.token_hash(tokens[ANA1]), "x" * 43, SENTINEL, BASE):
        assert str(secret) not in logged and str(secret) not in stored
    # the keys the app stores; Streamlit's own query string holds the token, as the address does
    assert tokens[ANA1] not in repr(app.session_state._state.filtered_state)


def test_a_database_failure_shows_a_fixed_message_and_logs_the_type_only(
    served: Warehouse,
    tokens: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("GCW_SERVE_PASSWORD", f"{SENTINEL}-wrong")
    app = _open(tokens[ANA1])
    assert not app.exception
    assert [e.value for e in app.error] == [session.UNAVAILABLE]
    assert "OperationalError" in caplog.text
    for secret in (SENTINEL, tokens[ANA1], str(access.token_hash(tokens[ANA1]))):
        assert secret not in caplog.text and secret not in _everything(app)


_IMPORTS = """
import json, sys
from streamlit.testing.v1 import AppTest

app = AppTest.from_file(sys.argv[1], default_timeout=60)
app.query_params["k"] = sys.argv[2]
app.run()
app.switch_page("serve_views/activity.py").run()
refused = []
for page in ("views/ask.py", "views/activity.py", "views/wrapped.py"):
    try:
        app.switch_page(page)
    except ValueError:
        refused.append(page)
modules = sorted(m for m in sys.modules if m.split(".")[0] == "gcwrapped")
print(json.dumps({"title": app.title[0].value, "refused": refused, "modules": modules}))
"""


def test_the_ask_page_and_model_clients_are_never_loaded(
    served: Warehouse, tokens: dict[str, str]
) -> None:
    """In a fresh interpreter, so that no other test's imports are seen."""
    done = subprocess.run(
        [sys.executable, "-c", _IMPORTS, str(APP), tokens[ANA1]],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    result: dict[str, Any] = json.loads(done.stdout.splitlines()[-1])
    assert result["title"] == "Activity"
    assert result["refused"] == ["views/ask.py", "views/activity.py", "views/wrapped.py"]
    assert set(result["modules"]) == {
        "gcwrapped",
        "gcwrapped.config",
        "gcwrapped.dashboard",
        "gcwrapped.dashboard.wrapped",
        "gcwrapped.labeling",
        "gcwrapped.labeling.terminal",
        "gcwrapped.serve",
        "gcwrapped.serve.access",
        "gcwrapped.serve.session",
    }
