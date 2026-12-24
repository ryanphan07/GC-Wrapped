"""The control tokens a model file lists, and a check against the committed list.

Usage: python scripts/control_tokens.py [--check] <model id>

A GGUF file names every token of its vocabulary and each token's type in its header. This prints
the tokens of type control or user-defined, sorted, as JSON: the strings the server reads as one
special token, which `break_control_tokens` (src/gcwrapped/tagging/prompt.py) must break up. With
--check it compares them with tests/fixtures/control_tokens.json and exits 1 on any difference.
It opens the one file of the registered model and lists no directory. The vocabulary is public.
"""

import argparse
import json
import os
import struct
import sys
from pathlib import Path
from typing import BinaryIO

from gcwrapped.tagging import model

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "control_tokens.json"
TOKENS_KEY = "tokenizer.ggml.tokens"
TYPES_KEY = "tokenizer.ggml.token_type"
WANTED_TYPES = frozenset({3, 4})  # control and user-defined

MAGIC = b"GGUF"
VERSIONS = (2, 3)  # both write 64-bit lengths and counts
STRING = 8
ARRAY = 9
INT32 = 5
# value type -> size in bytes, for the fixed-size types
SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


class GgufError(Exception):
    """The model file cannot be read. The message is fixed text."""


class _Reader:
    def __init__(self, handle: BinaryIO) -> None:
        self.handle = handle
        self.size = os.fstat(handle.fileno()).st_size

    def read(self, count: int) -> bytes:
        # The size test comes first, so a damaged length never asks for a huge buffer.
        if count > self.size:
            raise GgufError("file is cut short")
        data = self.handle.read(count)
        if len(data) != count:
            raise GgufError("file is cut short")
        return data

    def u32(self) -> int:
        return int(struct.unpack("<I", self.read(4))[0])

    def u64(self) -> int:
        return int(struct.unpack("<Q", self.read(8))[0])

    def string(self) -> bytes:
        return self.read(self.u64())

    def skip(self, value_type: int) -> None:
        if value_type == STRING:
            self.string()
        elif value_type == ARRAY:
            element_type, count = self.u32(), self.u64()
            if element_type in SIZES:
                self.read(SIZES[element_type] * count)
            else:
                for _ in range(count):
                    self.skip(element_type)
        elif value_type in SIZES:
            self.read(SIZES[value_type])
        else:
            raise GgufError("unknown value type")

    def array(self, value_type: int, element_type: int) -> int:
        """The length of an array value that must hold `element_type`."""
        if value_type != ARRAY or self.u32() != element_type:
            raise GgufError("a tokenizer key has an unexpected type")
        return self.u64()


def read_control_tokens(path: Path) -> list[str]:
    """The sorted control and user-defined tokens of one GGUF file, from its header only."""
    tokens: list[bytes] | None = None
    types: tuple[int, ...] | None = None
    try:
        handle = path.open("rb")
    except OSError:
        raise GgufError("model file cannot be opened") from None
    with handle:
        reader = _Reader(handle)
        if reader.read(len(MAGIC)) != MAGIC:
            raise GgufError("not a GGUF file")
        if reader.u32() not in VERSIONS:
            raise GgufError("unsupported GGUF version")
        reader.u64()  # tensor count
        for _ in range(reader.u64()):
            key = reader.string()
            value_type = reader.u32()
            if key == TOKENS_KEY.encode():
                tokens = [reader.string() for _ in range(reader.array(value_type, STRING))]
            elif key == TYPES_KEY.encode():
                count = reader.array(value_type, INT32)
                types = struct.unpack(f"<{count}i", reader.read(4 * count))
            else:
                reader.skip(value_type)
            if tokens is not None and types is not None:
                break
    if tokens is None or types is None:
        raise GgufError("a tokenizer key is missing")
    if len(tokens) != len(types):
        raise GgufError("token and type counts differ")
    pairs = zip(tokens, types, strict=True)
    return sorted({t.decode("utf-8", "replace") for t, kind in pairs if kind in WANTED_TYPES})


def main(argv: list[str], fixture: Path = FIXTURE) -> int:
    parser = argparse.ArgumentParser(prog="control_tokens.py")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("model_id")
    args = parser.parse_args(argv[1:])
    try:
        spec = model.spec_for(args.model_id)
        tokens = read_control_tokens(model.model_dir() / spec.file)
    except model.UnknownModelError:
        print("control-tokens: model id is not registered")
        return 1
    except GgufError as exc:
        print(f"control-tokens: {exc}")
        return 1
    if not args.check:
        print(json.dumps(tokens, indent=2))
        return 0
    ok = json.loads(fixture.read_text(encoding="utf-8")).get(args.model_id) == tokens
    print(f"model id: {args.model_id}")
    print(f"control tokens: {len(tokens)}")
    print(f"control-tokens: {'ok' if ok else 'failed'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
