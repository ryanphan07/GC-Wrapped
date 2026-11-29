"""The leakage-safe split (D145): which tagged messages may train a classifier scored on E.

E is the set of hand-labeled messages still eligible. A training message must not have seen an E
message, through any route:

  primary    drop E itself, every message in a (thread, session) that holds an E message, and every
             message whose tagger input (the message plus its earlier context, D85/D89) holds one.
  secondary  drop E itself, every message whose embedding window (D103) holds an E message, and the
             same tagger-input rule. Reported only, to show what same-conversation neighbours are
             worth.

Pure functions over IDs: no database, no file, no message text. Each dropped message is counted
once, under the first rule that catches it in the order above, so the counts add up.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

Session = tuple[str, str]  # (thread_id, session_id)


@dataclass(frozen=True)
class Training:
    """One split's training IDs (in candidate order) and how many each rule removed."""

    ids: tuple[str, ...]
    in_eval: int
    by_neighbour: int  # primary: same session as an E message; secondary: window holds one
    by_context: int  # the tagger input holds an E message


@dataclass(frozen=True)
class Split:
    primary: Training
    secondary: Training


def split_training(
    candidates: Sequence[str],
    eval_ids: Collection[str],
    sessions: Mapping[str, Session],
    windows: Mapping[str, Collection[str]],
    contexts: Mapping[str, Collection[str]],
) -> Split:
    """Both training sets from `candidates` (eligible messages with a teacher tag).

    `sessions`, `windows` and `contexts` must cover every candidate, and `sessions` every E
    message: a missing entry raises KeyError rather than letting a message through unchecked.
    """
    held_out = frozenset(eval_ids)
    held_sessions = {sessions[m] for m in held_out}

    def same_session(message_id: str) -> bool:
        return sessions[message_id] in held_sessions

    def window_holds_eval(message_id: str) -> bool:
        return not held_out.isdisjoint(windows[message_id])

    def context_holds_eval(message_id: str) -> bool:
        return not held_out.isdisjoint(contexts[message_id])

    def apply(neighbour_rule: str) -> Training:
        kept: list[str] = []
        in_eval = by_neighbour = by_context = 0
        for message_id in candidates:
            if message_id in held_out:
                in_eval += 1
            elif (
                same_session(message_id)
                if neighbour_rule == "session"
                else window_holds_eval(message_id)
            ):
                by_neighbour += 1
            elif context_holds_eval(message_id):
                by_context += 1
            else:
                kept.append(message_id)
        return Training(tuple(kept), in_eval, by_neighbour, by_context)

    return Split(primary=apply("session"), secondary=apply("window"))
