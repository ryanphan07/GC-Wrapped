"""scripts/control_tokens.py: the GGUF header reader and the check against the committed list."""

import importlib.util
import json
import struct
import sys
from pathlib import Path
from types import ModuleType

import pytest

from gcwrapped.tagging import model

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "control_tokens.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("control_tokens", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _load_script()
TINY = model.TINY_MODEL_ID
TOKENS = ["hello", "<|im_end|>", "<think>", "unused", "<tts_pad>"]
TYPES = [1, 3, 4, 5, 3]
CONTROL = ["<think>", "<tts_pad>", "<|im_end|>"]


def _string(text: str) -> bytes:
    return struct.pack("<Q", len(text.encode())) + text.encode()


def _kv(key: str, value_type: int, value: bytes) -> bytes:
    return _string(key) + struct.pack("<I", value_type) + value


def _array(element_type: int, count: int, elements: bytes) -> bytes:
    return struct.pack("<IQ", element_type, count) + elements


def _gguf(magic: bytes = b"GGUF", extra: bytes = b"", extra_count: int = 0) -> bytes:
    """A header with the two keys behind values that must be skipped: a number, a string, a bool
    array and a string array."""
    pairs = [
        _kv("general.alignment", 4, struct.pack("<I", 32)),
        _kv("general.name", 8, _string("tiny")),
        _kv("some.flags", 9, _array(7, 2, b"\x00\x01")),
        _kv("tokenizer.ggml.merges", 9, _array(8, 1, _string("a b"))),
        _kv(script.TOKENS_KEY, 9, _array(8, len(TOKENS), b"".join(map(_string, TOKENS)))),
        _kv(script.TYPES_KEY, 9, _array(5, len(TYPES), struct.pack(f"<{len(TYPES)}i", *TYPES))),
    ]
    header = magic + struct.pack("<IQQ", 3, 0, len(pairs) + extra_count)
    return header + extra + b"".join(pairs)


def _file(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / model.spec_for(TINY).file
    path.write_bytes(data)
    return path


def test_the_reader_returns_the_control_and_user_defined_tokens_sorted(tmp_path: Path) -> None:
    assert script.read_control_tokens(_file(tmp_path, _gguf())) == CONTROL


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (_gguf(magic=b"GGML"), "not a GGUF file"),
        (_gguf()[:-3], "file is cut short"),
        (_gguf()[:2], "file is cut short"),
        (_gguf(extra=_kv("k", 99, b""), extra_count=1), "unknown value type"),
        (b"GGUF" + struct.pack("<IQQ", 3, 0, 0), "a tokenizer key is missing"),
        (_gguf(extra=_kv("k", 8, struct.pack("<Q", 1 << 60)), extra_count=1), "file is cut short"),
    ],
)
def test_a_damaged_file_is_an_error_with_a_fixed_message(
    tmp_path: Path, data: bytes, message: str
) -> None:
    with pytest.raises(script.GgufError, match=f"^{message}$"):
        script.read_control_tokens(_file(tmp_path, data))


@pytest.mark.parametrize(
    ("committed", "code", "verdict"),
    [(CONTROL, 0, "ok"), (CONTROL[:-1], 1, "failed")],
)
def test_check_compares_the_model_file_with_the_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    committed: list[str],
    code: int,
    verdict: str,
) -> None:
    _file(tmp_path, _gguf())
    monkeypatch.setenv("GCW_MODEL_DIR", str(tmp_path))
    fixture = tmp_path / "control_tokens.json"
    fixture.write_text(json.dumps({TINY: committed}), encoding="utf-8")
    assert script.main(["control_tokens.py", "--check", TINY], fixture) == code
    assert capsys.readouterr().out.splitlines() == [
        f"model id: {TINY}",
        "control tokens: 3",
        f"control-tokens: {verdict}",
    ]


def test_without_check_the_tokens_are_printed_as_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _file(tmp_path, _gguf())
    monkeypatch.setenv("GCW_MODEL_DIR", str(tmp_path))
    assert script.main(["control_tokens.py", TINY]) == 0
    assert json.loads(capsys.readouterr().out) == CONTROL


def test_a_missing_file_prints_one_fixed_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GCW_MODEL_DIR", str(tmp_path))
    assert script.main(["control_tokens.py", "--check", TINY]) == 1
    assert capsys.readouterr().out == "control-tokens: model file cannot be opened\n"
