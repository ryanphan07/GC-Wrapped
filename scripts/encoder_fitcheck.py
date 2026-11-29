"""`make encoder-fitcheck` (D146): synthetic messages for `gcwrapped.classifier.fitcheck`.

The messages come from the synthetic generator (tests/synthetic): conversations whose typed
messages draw on the labeled synthetic sentences and the generator's short chat lines. Each training
input is built by the tagger's own input builder, so it carries the same earlier context a real
input would. Labels are the synthetic stand-in teacher's. Nothing is read from any database or data
directory.
"""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from gcwrapped.classifier import fitcheck, standin
from gcwrapped.labeling.source import EligibleIndex, Message
from gcwrapped.parsers import instagram_format as fmt
from gcwrapped.tagging.prompt import messages_for
from synthetic import instagram
from synthetic.eval_set import EVAL_TEXTS

SEED = 20261129
# Every labeled sentence once and each short line three times: a mix of short and sentence-long.
TEXTS = [*EVAL_TEXTS, *instagram._TEXTS * 3]
THREAD_LENGTH = 400


def synthetic_inputs(count: int) -> tuple[list[str], list[tuple[str, str]]]:
    """(tagger inputs, stand-in labels) for `count` synthetic typed messages."""
    rng = random.Random(SEED)
    messages: list[Message] = []
    thread = 0
    while len(messages) < count:
        history = instagram.build_conversation(rng, ["Ana Ruiz", "Sam Lee"], THREAD_LENGTH, TEXTS)
        # Messages whose text came from the pool: not calls, shares or empty ones.
        typed = [m for m in history if m.get(fmt.KEY_CONTENT) in TEXTS]
        messages += [
            Message(f"{thread}-{n}", str(thread), str(m[fmt.KEY_CONTENT]))
            for n, m in enumerate(typed)
        ]
        thread += 1
    messages = messages[:count]
    index = EligibleIndex(messages)
    labels = standin.teacher_labels(index)
    return (
        [messages_for(index, m)[1] for m in messages],
        [labels[m.message_id] for m in messages],
    )


if __name__ == "__main__":
    sys.exit(fitcheck.run(*synthetic_inputs(fitcheck.TRAINING_MESSAGES)))
