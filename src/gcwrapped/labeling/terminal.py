"""Terminal I/O for the labeling flows, behind a small interface so tests can script it.

Real message text is printed here and nowhere else: to the terminal, never to a log or a file.

`safe_text` strips control characters before anything is printed. A chat message is untrusted
input, and an escape sequence in one could rewrite the screen or put text in the terminal's title.
"""

import os
import sys
import unicodedata
from typing import Protocol

EOF_KEY = ""  # what `key` returns when input is exhausted; `line` returns None. Both mean "quit".
JOINERS = "\u200c\u200d"  # zero width non-joiner and joiner
SKIN_TONES = frozenset(map(chr, range(0x1F3FB, 0x1F400)))


class Terminal(Protocol):
    def key(self) -> str:
        """One keypress, without waiting for Enter. EOF_KEY at end of input."""

    def line(self, prompt: str) -> str | None:
        """A line typed after `prompt`, without its newline. None at end of input."""

    def out(self, text: str) -> None:
        """Print one line."""


def safe_text(text: str) -> str:
    """`text` with every control or format character replaced, and newlines shown as a space.

    Categories Cc (controls, including ESC), Cf (format, e.g. bidi overrides), Cs, Co, Cn are
    replaced by U+FFFD, except that line breaks and tabs become a space, so a multi-line message
    stays one readable line.
    """
    out: list[str] = []
    for ch in text:
        if ch in "\n\r\t":
            out.append(" ")
        elif unicodedata.category(ch).startswith("C"):
            out.append("�")
        else:
            out.append(ch)
    return "".join(out)


def _between_emoji_or_letters(text: str, index: int) -> bool:
    """Whether the characters either side of `text[index]` are ones a joiner can join.

    Before it: a letter, a combining mark (part of the letter or emoji it follows: the variation
    selector in the rainbow flag, the virama in Indic scripts), an emoji (category So) or a skin
    tone. After it: a letter or an emoji.
    """
    if not 0 < index < len(text) - 1:
        return False
    before, after = text[index - 1], text[index + 1]
    before_category = unicodedata.category(before)
    after_category = unicodedata.category(after)
    return (before_category[0] in "LM" or before_category == "So" or before in SKIN_TONES) and (
        after_category[0] == "L" or after_category == "So"
    )


def page_text(text: str) -> str:
    """`safe_text` for a web page, which can draw joined characters: U+200D and U+200C are kept
    between emoji or letters, so a family emoji stays one picture.

    Everything else is replaced as in `safe_text`, bidirectional overrides included. A terminal
    keeps using `safe_text`.
    """
    return "".join(
        ch if ch in JOINERS and _between_emoji_or_letters(text, i) else safe_text(ch)
        for i, ch in enumerate(text)
    )


class StdTerminal:
    """stdin/stdout. On a real terminal `key` uses cbreak mode (Ctrl-C still interrupts); with
    piped input (scripted runs) it reads one character at a time, so the same flow works both ways.
    """

    def key(self) -> str:
        stream = sys.stdin
        if not stream.isatty():
            return stream.read(1)
        import termios
        import tty

        fd = stream.fileno()
        saved = termios.tcgetattr(fd)
        try:
            # TCSANOW, not tty's default TCSAFLUSH: a flush would throw away a key typed ahead
            # between two prompts, which is how a fast "1g" loses its second key.
            tty.setcbreak(fd, termios.TCSANOW)
            return stream.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)

    def line(self, prompt: str) -> str | None:
        sys.stdout.write(prompt)
        sys.stdout.flush()
        raw = sys.stdin.readline()
        return raw.rstrip("\n") if raw else None

    def out(self, text: str) -> None:
        print(text, flush=True)

    def discard_input(self) -> None:
        """Drop keys typed before now, on a real terminal only (piped input is the script)."""
        stream = sys.stdin
        if stream.isatty():
            import termios

            termios.tcflush(stream.fileno(), termios.TCIFLUSH)


class KeypressTerminal(StdTerminal):
    """StdTerminal for hand grading (D120), where a stray key would corrupt a measured result.

    On a real terminal `key` returns everything one unbuffered read gives: one keypress is one
    character, while an arrow key (an escape sequence) or a paste arrives as several and matches no
    choice. Nothing is left in a Python buffer, so `discard_input` really drops what was typed
    before. Labeling keeps StdTerminal, which takes fast typing one character at a time.
    """

    def key(self) -> str:
        stream = sys.stdin
        if not stream.isatty():
            return stream.read(1)
        import termios
        import tty

        fd = stream.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd, termios.TCSANOW)
            return os.read(fd, 64).decode("utf-8", errors="replace")
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
