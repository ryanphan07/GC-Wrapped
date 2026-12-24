"""What each `gcw` command line hands to the command behind it.

The commands are replaced by recorders (they are not what is under test): the CLI's part is which
one runs and with what. A dropped flag runs a synthetic eval on the real one's files, and an added
one turns a dry run into a delete.
"""

import importlib
import inspect
from collections.abc import Callable

import pytest

from gcwrapped import cli

ANSWERS = "gcwrapped.answers.commands"
RETRIEVAL = "gcwrapped.retrieval.commands"
TAGGING = "gcwrapped.tagging.commands"
SERVE = "gcwrapped.serve.commands"

# command line -> (module, function, arguments that must arrive)
CASES: list[tuple[str, str, str, dict[str, object]]] = [
    # deleting is opt-in
    ("purge-unlisted", "gcwrapped.purge", "run", {"confirm": False}),
    ("purge-unlisted --confirm", "gcwrapped.purge", "run", {"confirm": True}),
    (
        "purge-member --member abc",
        "gcwrapped.purge_member",
        "run",
        {"member": "abc", "confirm": False, "synthetic": False},
    ),
    (
        "purge-member --member abc --confirm --synthetic",
        "gcwrapped.purge_member",
        "run",
        {"member": "abc", "confirm": True, "synthetic": True},
    ),
    ("consent-prune", "gcwrapped.consent_prune", "run", {"apply": False}),
    ("consent-prune --apply", "gcwrapped.consent_prune", "run", {"apply": True}),
    ("tag-eval --model m", TAGGING, "run_tag_eval", {"model_id": "m", "synthetic": False}),
    (
        "tag-eval --model m --synthetic",
        TAGGING,
        "run_tag_eval",
        {"model_id": "m", "synthetic": True},
    ),
    (
        "tag-compare --a x --b y --synthetic",
        TAGGING,
        "run_tag_compare",
        {"a_id": "x", "b_id": "y", "synthetic": True},
    ),
    (
        "redeploy",
        "gcwrapped.serve.redeploy",
        "run",
        {"synthetic": False, "use_tunnel": True, "start": "consent-coverage"},
    ),
    (
        "redeploy --synthetic --no-tunnel --from go-live",
        "gcwrapped.serve.redeploy",
        "run",
        {"synthetic": True, "use_tunnel": False, "start": "go-live"},
    ),
    ("tag-promote --model m", TAGGING, "run_tag_promote", {"model_id": "m"}),
    ("llm-model --model m", TAGGING, "run_llm_model", {"model_id": "m"}),
    (
        "classifier-eval --synthetic",
        "gcwrapped.classifier.commands",
        "run_classifier_eval",
        {"synthetic": True},
    ),
    ("embed --synthetic", RETRIEVAL, "run_embed", {"synthetic": True}),
    (
        "retrieval-eval --method hybrid --synthetic",
        RETRIEVAL,
        "run_retrieval_eval",
        {"method": "hybrid", "synthetic": True},
    ),
    (
        "retrieval-compare --a vector --b hybrid",
        RETRIEVAL,
        "run_retrieval_compare",
        {"a": "vector", "b": "hybrid", "synthetic": False},
    ),
    (
        "retrieval-promote --method hybrid",
        RETRIEVAL,
        "run_retrieval_promote",
        {"method": "hybrid"},
    ),
    ("retrieval-misses --synthetic", RETRIEVAL, "run_retrieval_misses", {"synthetic": True}),
    ("answer-identity --synthetic", ANSWERS, "run_answer_identity", {"synthetic": True}),
    ("ask --synthetic", ANSWERS, "run_ask", {"synthetic": True}),
    (
        "answer-eval --variant b --synthetic",
        ANSWERS,
        "run_answer_eval",
        {"synthetic": True, "variant": "b"},
    ),
    ("answer-compare --synthetic", ANSWERS, "run_answer_compare", {"synthetic": True}),
    ("answer-promote --variant b", ANSWERS, "run_answer_promote", {"variant": "b"}),
    (
        "grade-answers --n 7 --synthetic",
        ANSWERS,
        "run_grade_answers",
        {"synthetic": True, "count": 7},
    ),
    ("grade-summary --synthetic", ANSWERS, "run_grade_summary", {"synthetic": True}),
    ("eval-all", "gcwrapped.eval_all", "run", {"synthetic": False}),
    ("eval-all --synthetic", "gcwrapped.eval_all", "run", {"synthetic": True}),
    ("serve-up --synthetic", SERVE, "run_serve_up", {"synthetic": True}),
    ("serve-down", SERVE, "run_serve_down", {}),
    ("serve-status --synthetic", SERVE, "run_serve_status", {"synthetic": True}),
    ("invite-links --synthetic", SERVE, "run_invite_links", {"synthetic": True}),
    ("revoke-link --member abc", SERVE, "run_revoke_link", {"member": "abc", "synthetic": False}),
    ("revoke-all --synthetic", SERVE, "run_revoke_all", {"synthetic": True}),
    ("tunnel-up", SERVE, "run_tunnel_up", {}),
    ("tunnel-down", SERVE, "run_tunnel_down", {}),
    ("tunnel-status", SERVE, "run_tunnel_status", {}),
    ("go-live", SERVE, "run_go_live", {"synthetic": False, "use_tunnel": True}),
    (
        "go-live --synthetic --no-tunnel",
        SERVE,
        "run_go_live",
        {"synthetic": True, "use_tunnel": False},
    ),
    ("go-dark --synthetic", SERVE, "run_go_dark", {"synthetic": True}),
    ("usage-summary --synthetic", SERVE, "run_usage_summary", {"synthetic": True}),
    ("usage-record", "gcwrapped.serve.usage_record", "run", {"synthetic": False, "open_pr": True}),
    (
        "usage-record --synthetic --no-pr",
        "gcwrapped.serve.usage_record",
        "run",
        {"synthetic": True, "open_pr": False},
    ),
    ("reset-window --synthetic", SERVE, "run_reset_window", {"synthetic": True}),
]


def _recorder(real: Callable[..., object], calls: list[dict[str, object]]) -> Callable[..., int]:
    signature = inspect.signature(real)

    def record(*args: object, **kwargs: object) -> int:
        bound = signature.bind(*args, **kwargs)  # a call the real function refuses fails here
        bound.apply_defaults()
        calls.append(dict(bound.arguments))
        return 7

    return record


@pytest.mark.parametrize(
    ("command_line", "module", "function", "expected"), CASES, ids=[case[0] for case in CASES]
)
def test_a_command_line_runs_its_command_with_its_flags(
    command_line: str,
    module: str,
    function: str,
    expected: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = importlib.import_module(module)
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(target, function, _recorder(getattr(target, function), calls))

    assert cli.main(command_line.split()) == 7  # the command's exit status is the CLI's

    (arrived,) = calls
    assert {name: arrived[name] for name in expected} == expected
