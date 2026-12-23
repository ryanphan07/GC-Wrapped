"""page_text: safe_text for the served pages, which keeps the two joiners where they join."""

import pytest

from gcwrapped.labeling.terminal import page_text, safe_text

ZWJ, ZWNJ, BAD = "\u200d", "\u200c", "\ufffd"


@pytest.mark.parametrize(
    "text",
    [
        f"\U0001f468{ZWJ}\U0001f469{ZWJ}\U0001f467",  # family
        f"\U0001f469\U0001f3fd{ZWJ}\U0001f4bb",  # skin tone before the joiner
        f"\U0001f3f3\ufe0f{ZWJ}\U0001f308",  # variation selector before the joiner
        f"\U0001f468{ZWJ}\u2695\ufe0f",  # health worker
        f"\u0645\u06cc{ZWNJ}\u062e",  # Persian
        f"\u0915\u094d{ZWJ}\u0937",  # Devanagari, after a virama
    ],
)
def test_a_joiner_between_emoji_or_letters_is_kept(text: str) -> None:
    assert page_text(text) == text


@pytest.mark.parametrize("joiner", [ZWJ, ZWNJ])
@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("{j}", BAD),
        ("{j}a", f"{BAD}a"),
        ("a{j}", f"a{BAD}"),
        ("a {j}b", f"a {BAD}b"),
        ("a{j} b", f"a{BAD} b"),
        ("1{j}2", f"1{BAD}2"),
        ("a{j}{j}b", f"a{BAD}{BAD}b"),
        ("a{j}\u202eb", f"a{BAD}{BAD}b"),
    ],
)
def test_a_lone_joiner_is_replaced(joiner: str, template: str, expected: str) -> None:
    assert page_text(template.format(j=joiner)) == expected


@pytest.mark.parametrize(
    "ch",
    ["\u202a", "\u202b", "\u202c", "\u202d", "\u202e", "\u2066", "\u2067", "\u2068", "\u2069",
     "\u200b", "\u200e", "\u200f", "\ufeff", "\x1b", "\x00", "\ud800", "\ue000"],
)  # fmt: skip
def test_every_other_control_or_format_character_is_replaced(ch: str) -> None:
    assert page_text(f"a{ch}b") == f"a{BAD}b"


def test_line_breaks_become_spaces_as_on_the_terminal() -> None:
    assert page_text("a\nb\tc\rd") == "a b c d"


def test_the_terminal_still_replaces_the_joiners() -> None:
    assert safe_text(f"\U0001f468{ZWJ}\U0001f469 a{ZWNJ}b") == (
        f"\U0001f468{BAD}\U0001f469 a{BAD}b"
    )
