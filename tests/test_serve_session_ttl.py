"""The served app keeps a disconnected session for 12 hours, so a locked phone keeps its page."""

import pytest

from test_serve_upload_limit import _services

OPTION = "server.disconnectedSessionTTL"


def test_only_serve_keeps_a_disconnected_session_for_twelve_hours() -> None:
    flags = {
        name: [line.strip() for line in block.splitlines() if OPTION in line]
        for name, block in _services().items()
    }
    assert {name: found for name, found in flags.items() if found} == {
        "serve": [f"- --{OPTION}=43200"]
    }


@pytest.mark.integration
def test_the_installed_streamlit_has_the_option_as_an_integer() -> None:
    """Streamlit ignores an option it does not know, so a rename would pass unnoticed."""
    pytest.importorskip("streamlit")
    from streamlit import config

    assert config.get_config_options()[OPTION].type is int
