"""The classifier's pure parts: the leakage-safe split (D145), the grid search (D146), the win rule
(D147) and the synthetic stand-ins. The split is fed by the production window builder and tagger
context, so the rules are tested against what a vector and a tag really saw."""

import random
import subprocess
import sys

import numpy as np
import pytest

from gcwrapped.classifier import logreg, standin, verdict
from gcwrapped.classifier.data import tagger_contexts
from gcwrapped.classifier.split import Split, split_training
from gcwrapped.labeling.schema import SENTIMENTS, TOPICS
from gcwrapped.labeling.source import EligibleIndex, Message
from gcwrapped.retrieval.window import SourceMessage, build_windows

# --- the split ---------------------------------------------------------------------------------


def _messages(layout: list[tuple[str, int]]) -> list[SourceMessage]:
    """`layout`: (thread, session length) in time order. IDs are "<thread>.<session>.<n>"."""
    found: list[SourceMessage] = []
    counts: dict[str, int] = {}
    for thread, length in layout:
        number = counts[thread] = counts.get(thread, 0) + 1
        found += [
            SourceMessage(
                f"{thread}.{number}.{n}", thread, f"{thread}:s{number}", "SENDER", f"text {n}"
            )
            for n in range(length)
        ]
    return found


def _split(
    messages: list[SourceMessage], eval_ids: set[str], candidates: list[str] | None = None
) -> tuple[
    Split, dict[str, tuple[str, str]], dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]
]:
    index = EligibleIndex(Message(m.message_id, m.thread_id, m.text) for m in messages)
    order = [m.message_id for m in messages]
    sessions = {m.message_id: (m.thread_id, m.session_id) for m in messages}
    windows = {w.message_id: w.member_ids for w in build_windows(messages)}
    contexts = tagger_contexts(index, order)
    split = split_training(
        order if candidates is None else candidates, eval_ids, sessions, windows, contexts
    )
    return split, sessions, windows, contexts


def test_primary_drops_the_session_and_secondary_only_the_window() -> None:
    messages = _messages([("a", 8), ("a", 4)])
    split, _, _, _ = _split(messages, {"a.1.0"})

    assert split.primary.ids == ("a.2.0", "a.2.1", "a.2.2", "a.2.3")
    assert (split.primary.in_eval, split.primary.by_neighbour, split.primary.by_context) == (
        1,
        7,
        0,
    )
    # The window reaches two messages each way, the context two messages back.
    assert split.secondary.ids == (
        *(f"a.1.{n}" for n in range(3, 8)),
        *(f"a.2.{n}" for n in range(4)),
    )
    assert (split.secondary.in_eval, split.secondary.by_neighbour) == (1, 2)
    assert split.secondary.by_context == 0


def test_a_near_duplicate_of_an_eval_message_in_its_session_is_excluded() -> None:
    messages = _messages([("a", 10), ("b", 3)])
    duplicate = "a.1.9"  # far outside the eval message's window and context
    texts = {"a.1.0": "pizza friday at seven", duplicate: "pizza friday at 7"}
    messages = [
        SourceMessage(m.message_id, m.thread_id, m.session_id, m.sender, texts[m.message_id])
        if m.message_id in texts
        else m
        for m in messages
    ]
    split, _, windows, contexts = _split(messages, {"a.1.0"})

    assert "a.1.0" not in windows[duplicate] and "a.1.0" not in contexts[duplicate]
    assert duplicate not in split.primary.ids
    assert duplicate in split.secondary.ids  # what the secondary split is there to measure


def test_a_tagger_context_that_crosses_a_session_boundary_is_excluded() -> None:
    messages = _messages([("a", 4), ("a", 4)])
    split, sessions, windows, contexts = _split(messages, {"a.1.3"})

    for later in ("a.2.0", "a.2.1"):  # another session, but the tagger saw the eval message
        assert sessions[later] != sessions["a.1.3"] and "a.1.3" not in windows[later]
        assert "a.1.3" in contexts[later]
        assert later not in split.primary.ids and later not in split.secondary.ids
    assert split.primary.ids == ("a.2.2", "a.2.3")
    assert split.primary.by_context == 2 and split.secondary.by_context == 2


def test_context_does_not_cross_threads_and_same_session_names_in_other_threads_stay() -> None:
    messages = _messages([("a", 2), ("b", 2)])
    split, _, _, _ = _split(messages, {"a.1.1"})
    assert split.primary.ids == ("b.1.0", "b.1.1")


def test_only_candidates_are_trained_on_and_an_unknown_one_fails_closed() -> None:
    messages = _messages([("a", 3), ("b", 3)])
    split, sessions, windows, contexts = _split(messages, {"a.1.0"}, ["b.1.2", "a.1.0"])
    assert split.primary.ids == ("b.1.2",)
    with pytest.raises(KeyError):
        split_training(["unseen"], {"a.1.0"}, sessions, windows, contexts)
    with pytest.raises(KeyError):  # an eval message with no session would hide its neighbours
        split_training(["b.1.0"], {"unseen"}, sessions, windows, contexts)


@pytest.mark.parametrize("seed", range(25))
def test_no_training_message_ever_saw_an_eval_message(seed: int) -> None:
    rng = random.Random(seed)
    messages = _messages(
        [(rng.choice("abc"), rng.randint(1, 9)) for _ in range(rng.randint(2, 14))]
    )
    ids = [m.message_id for m in messages]
    held = set(rng.sample(ids, rng.randint(1, max(1, len(ids) // 4))))
    split, sessions, windows, contexts = _split(messages, held)
    held_sessions = {sessions[m] for m in held}

    for m in split.primary.ids:
        assert sessions[m] not in held_sessions
        assert held.isdisjoint(windows[m]) and held.isdisjoint(contexts[m])
    for m in split.secondary.ids:
        assert held.isdisjoint(windows[m]) and held.isdisjoint(contexts[m]) and m not in held
    assert set(split.primary.ids) <= set(split.secondary.ids)
    # Nothing is dropped that no rule names, and each dropped message is counted once.
    for training in (split.primary, split.secondary):
        dropped = training.in_eval + training.by_neighbour + training.by_context
        assert len(training.ids) + dropped == len(ids)
    kept_out = set(ids) - held - set(split.secondary.ids)
    assert all(not (held.isdisjoint(windows[m]) and held.isdisjoint(contexts[m])) for m in kept_out)


# --- the grid search ---------------------------------------------------------------------------


def _planted(n: int = 120, noise: float = 0.05) -> tuple[np.ndarray, list[str], list[str]]:
    rng = np.random.default_rng(0)
    labels = [TOPICS[i % 3] for i in range(n)]
    x = rng.normal(0, noise, (n, 8))
    for i, label in enumerate(labels):
        x[i, TOPICS.index(label)] += 1.0
    groups = [f"s{i // 6}" for i in range(n)]
    return x, labels, groups


def test_the_head_learns_a_planted_signal_and_is_deterministic() -> None:
    x, y, groups = _planted()
    first, again = logreg.fit_head(x, y, groups), logreg.fit_head(x, y, groups)

    assert first.choice == again.choice
    assert first.choice.cv_macro_f1 > 0.95 and first.choice.cv_accuracy > 0.95
    assert first.choice.c in logreg.C_GRID and first.choice.class_weight in logreg.CLASS_WEIGHTS
    assert [first.predict(v) for v in x[:6]] == y[:6]
    assert np.array_equal(first.model.coef_, again.model.coef_)


def test_the_grid_is_the_pre_registered_one() -> None:
    assert logreg.C_GRID == (0.01, 0.1, 1.0, 10.0)
    assert logreg.CLASS_WEIGHTS == (None, "balanced")
    assert (logreg.MAX_ITER, logreg.FOLDS) == (2000, 5)


def test_ties_go_to_the_first_grid_entry() -> None:
    x, y, groups = _planted(noise=0.0)  # every C separates the classes perfectly
    head = logreg.fit_head(x * 100, y, groups)
    assert (head.choice.c, head.choice.class_weight) == (0.01, None)


def test_folds_never_split_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    x, y, groups = _planted()
    seen: list[set[str]] = []
    fit = logreg._fit

    def recording(x_train: np.ndarray, y_train: list[str], c: float, w: str | None) -> object:
        rows = {tuple(row) for row in x_train}
        seen.append({groups[i] for i in range(len(x)) if tuple(x[i]) in rows})
        return fit(x_train, y_train, c, w)

    monkeypatch.setattr(logreg, "_fit", recording)
    logreg.fit_head(x, y, groups)
    assert len(seen) == len(logreg.C_GRID) * len(logreg.CLASS_WEIGHTS) * logreg.FOLDS + 1
    sizes = {len(used) for used in seen[:-1]}
    assert sizes == {16}  # 20 sessions, 5 folds: whole sessions are held out
    assert len(seen[-1]) == 20


def test_too_few_sessions_or_classes_is_refused() -> None:
    x, y, groups = _planted()
    with pytest.raises(logreg.TooFewGroupsError):
        logreg.fit_head(x, y, [f"s{i % 4}" for i in range(len(y))])
    with pytest.raises(logreg.TooFewClassesError):
        logreg.fit_head(x, ["food"] * len(y), groups)


def test_a_fold_whose_training_part_has_one_class_still_scores() -> None:
    x, _, _ = _planted(n=30)
    y = ["food"] * 24 + ["plans"] * 6  # session s4 holds every "plans"
    head = logreg.fit_head(x, y, [f"s{i // 6}" for i in range(30)])
    assert 0.0 <= head.choice.cv_accuracy <= 1.0


# --- the win rule (D147) -----------------------------------------------------------------------


def _judge(
    difference_lower: float = -0.01,
    accuracy_lower: float = 0.40,
    majority: float = 0.25,
    p50: float = 0.001,
    llm_p50: float = 2.0,
) -> verdict.ArmVerdict:
    return verdict.judge(difference_lower, accuracy_lower, majority, p50, llm_p50)


@pytest.mark.parametrize(
    ("result", "text"),
    [
        (_judge(), "non-inferior"),
        (_judge(difference_lower=0.001), "better"),
        (_judge(difference_lower=0.0), "non-inferior"),  # "above 0" is strict
        (_judge(difference_lower=-0.05), "non-inferior"),  # the margin is inclusive
        (_judge(difference_lower=-0.1 + 0.05), "non-inferior"),  # float noise
        (_judge(difference_lower=-0.051), "fails (margin)"),
        (_judge(accuracy_lower=0.25), "fails (majority)"),  # "above" is strict
        (_judge(p50=0.2), "non-inferior"),  # one tenth exactly
        (_judge(p50=0.201), "fails (latency)"),
        (
            _judge(difference_lower=-0.2, accuracy_lower=0.1, p50=1.0),
            "fails (margin, majority, latency)",
        ),
        (_judge(difference_lower=0.2, p50=1.0), "fails (latency)"),  # superior is not enough
    ],
)
def test_the_arm_verdict(result: verdict.ArmVerdict, text: str) -> None:
    assert result.text == text
    assert result.passes == (not text.startswith("fails"))


def test_the_winner_between_arms() -> None:
    passes, better, fails = _judge(), _judge(difference_lower=0.1), _judge(p50=1.0)
    assert verdict.winner({"a": passes}) == "a"
    assert verdict.winner({"a": fails}) == "none"
    assert verdict.winner({"a": fails, "b": passes}) == "b"
    assert verdict.winner({"a": passes, "b": fails}) == "a"
    assert verdict.winner({"a": fails, "b": fails}) == "none"
    # Both pass: (a) unless (b) minus (a) lies entirely above 0, whatever each arm's own verdict.
    assert verdict.winner({"a": passes, "b": better}, b_minus_a_lower=0.0) == "a"
    assert verdict.winner({"a": better, "b": passes}, b_minus_a_lower=-0.1) == "a"
    assert verdict.winner({"a": passes, "b": passes}, b_minus_a_lower=0.001) == "b"
    with pytest.raises(ValueError, match="interval"):
        verdict.winner({"a": passes, "b": passes})


# --- stand-ins ---------------------------------------------------------------------------------


def test_the_synthetic_stand_ins_are_deterministic_valid_and_imperfect() -> None:
    index = EligibleIndex(Message(f"{i:064x}", "t", f"words {i % 7}") for i in range(40))
    labels = standin.teacher_labels(index)
    assert labels == standin.teacher_labels(index) and len(labels) == 40
    assert labels[f"{0:064x}"] == labels[f"{7:064x}"]  # the text alone decides
    assert all(t in TOPICS and s in SENTIMENTS for t, s in labels.values())

    gold = {m: ("food", "neutral") for m in labels}
    rows = standin.llm_predictions(gold, list(labels))
    wrong = [r for r in rows.values() if r.topic != "food"]
    assert 0 < len(wrong) < len(rows)
    assert all(r.topic in TOPICS and r.sentiment in SENTIMENTS for r in rows.values())
    assert {r.seconds for r in rows.values()} == {standin.LLM_SECONDS}


# --- optional dependencies ---------------------------------------------------------------------


def test_the_cli_imports_no_classifier_dependency() -> None:
    """The Airflow and dashboard images run `gcw` without the dev dependency groups."""
    code = (
        "import sys, gcwrapped.cli; "
        "found = {'numpy', 'sklearn', 'torch', 'transformers'} & set(sys.modules); "
        "sys.exit(1 if found else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
