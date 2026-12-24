"""Command-line entry point (`gcw`)."""

import argparse
import logging
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import psycopg
from pydantic import ValidationError

from gcwrapped import (
    consent_coverage,
    consent_prune,
    docker,
    eval_all,
    eval_provenance,
    ledger,
    metrics,
    purge,
    purge_member,
    real_ingest,
)
from gcwrapped.answers import commands as answers
from gcwrapped.answers.grades import DEFAULT_COUNT
from gcwrapped.consent import AllowlistError, load_allowlist, require_allowlist
from gcwrapped.dashboard import services as dashboard_services
from gcwrapped.db import database_name, database_url
from gcwrapped.labeling import commands as labeling
from gcwrapped.landing import check_landing, find_export_roots
from gcwrapped.load import LoadError, load_messages
from gcwrapped.log import setup_logging
from gcwrapped.migrate import MigrationError, migrate
from gcwrapped.parse_check import check_export, render
from gcwrapped.parsers import instagram_format as fmt
from gcwrapped.parsers.instagram import (
    ParseError,
    ParseStats,
    parse_export,
    parse_export_consented,
)
from gcwrapped.retrieval import commands as retrieval
from gcwrapped.runs import latest_run
from gcwrapped.serve import commands as serve
from gcwrapped.serve import redeploy, usage_record
from gcwrapped.tagging import commands as tagging
from gcwrapped.tagging.model import MODEL_ID as DEFAULT_MODEL_ID

logger = logging.getLogger(__name__)

TRACEBACK_VAR = "GCW_TRACEBACK"

_NO_THREADS = "error: no message threads found under the given path(s)"
_NO_ALLOWLISTED_THREADS = (
    "error: no allowlisted message threads found under the given path(s) "
    "(see GCW_THREAD_ALLOWLIST; `gcw check-landing` shows what matches)"
)
_NO_ROOTS = "error: no export roots found in the landing directory (one subfolder per export)"
_NO_DB_CONFIG = (
    "error: database not configured (set GCW_DB_NAME, POSTGRES_USER, POSTGRES_PASSWORD; "
    "DATABASE_URL, if set, must name the same database)"
)


_SERVE_TARGETS = {
    "serve-up": "start the db and the serve-mode dashboard (D154)",
    "serve-down": "stop the serve-mode dashboard",
    "serve-status": "serve, tunnel, active links, last usage event, usage window, page check",
    "invite-links": "issue a link to every eligible member without one (GCW_INVITE_FILE)",
    "revoke-link": "revoke one member's link",
    "revoke-all": "revoke every link",
    "tunnel-up": "publish the serve port with Tailscale Funnel",
    "tunnel-down": "turn the public address off",
    "tunnel-status": "whether the serve port is published",
    "go-live": "serve-up, invite-links, tunnel-up, serve-status",
    "go-dark": "revoke-all, tunnel-down, serve-down",
    "usage-summary": "the D155 usage counts, and the window's dates and state",
    "reset-window": "forget the usage window's start, unless a member has used a link (D158)",
    "usage-record": "open a pull request with the finished window's counts",
}


def _serve(args: argparse.Namespace) -> int:
    match args.command:
        case "serve-up":
            return serve.run_serve_up(synthetic=args.synthetic)
        case "serve-down":
            return serve.run_serve_down()
        case "serve-status":
            return serve.run_serve_status(synthetic=args.synthetic)
        case "invite-links":
            return serve.run_invite_links(synthetic=args.synthetic)
        case "revoke-link":
            return serve.run_revoke_link(args.member, synthetic=args.synthetic)
        case "revoke-all":
            return serve.run_revoke_all(synthetic=args.synthetic)
        case "tunnel-up":
            return serve.run_tunnel_up()
        case "tunnel-down":
            return serve.run_tunnel_down()
        case "tunnel-status":
            return serve.run_tunnel_status()
        case "go-live":
            return serve.run_go_live(synthetic=args.synthetic, use_tunnel=not args.no_tunnel)
        case "go-dark":
            return serve.run_go_dark(synthetic=args.synthetic)
        case "reset-window":
            return serve.run_reset_window(synthetic=args.synthetic)
        case "usage-record":
            return usage_record.run(synthetic=args.synthetic, open_pr=not args.no_pr)
        case _:
            return serve.run_usage_summary(synthetic=args.synthetic)


def _no_op() -> None:
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gcw", description="GC Wrapped pipeline")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="apply unapplied SQL migrations to the target database")
    ingest = sub.add_parser("ingest", help="parse export(s) and load them into Postgres")
    ingest.add_argument(
        "paths",
        type=Path,
        nargs="*",
        help="export root(s); several roots are unioned and deduplicated",
    )
    ingest.add_argument(
        "--landing",
        type=Path,
        metavar="DIR",
        help="ingest every export root (subfolder) under DIR instead of listing paths",
    )
    check = sub.add_parser(
        "check-landing",
        help="consent check of a landing directory: counts of thread folders and allowlisted IDs",
    )
    check.add_argument("landing", type=Path, metavar="DIR")
    sub.add_parser("last-run", help="print counts from the latest raw.load_runs row")
    parse = sub.add_parser("parse", help="parse export(s) and print counts (no DB needed)")
    parse.add_argument(
        "paths",
        type=Path,
        nargs="+",
        help="export root(s); several roots are unioned and deduplicated",
    )
    pcheck = sub.add_parser(
        "parse-check", help="parse a whole export, count errors per class, print counts only"
    )
    pcheck.add_argument("path", type=Path, metavar="EXPORT_DIR", help="one export root")
    sub.add_parser(
        "metrics", help="aggregate counts report: warehouse, dbt and pytest (fixed labels only)"
    )
    sub.add_parser(
        "redaction-audit",
        help="redact every ingested message in memory and print aggregate counts only",
    )
    sub.add_parser(
        "text-audit",
        help="count user text and Instagram placeholders per pattern (aggregate counts only)",
    )
    sub.add_parser(
        "consent-template",
        help="create or extend the per-sender consent ledger from the warehouse (counts only)",
    )
    consent_load = sub.add_parser(
        "consent-load",
        help="validate the whole consent ledger, then load it into raw.sender_consent",
    )
    consent_load.add_argument(
        "--no-start",
        action="store_true",
        help="do not start compose services (the database is already running, as in CI)",
    )
    purge_cmd = sub.add_parser(
        "purge-unlisted",
        help="delete warehouse rows of threads not in GCW_THREAD_ALLOWLIST (dry run by default)",
    )
    purge_cmd.add_argument(
        "--confirm", action="store_true", help="actually delete, in one transaction"
    )
    member_cmd = sub.add_parser(
        "purge-member",
        help="delete one person's messages, reactions and derived rows (dry run by default)",
    )
    member_cmd.add_argument("--member", required=True, metavar="ID", help="a member id")
    member_cmd.add_argument(
        "--confirm", action="store_true", help="actually delete, in one transaction"
    )
    member_cmd.add_argument(
        "--synthetic", action="store_true", help="refuse any database but gcw_dev"
    )
    prune_cmd = sub.add_parser(
        "consent-prune",
        help="remove everything derived from messages no longer eligible (dry run by default)",
    )
    prune_cmd.add_argument(
        "--apply", action="store_true", help="actually delete and rewrite the private files"
    )
    sub.add_parser(
        "consent-coverage",
        help="aggregate consent coverage (fixed lines); private priority list to GCW_LABEL_DIR",
    )
    sub.add_parser(
        "label-tags",
        help="label the frozen 200-message tag sample in this terminal (D85, D86)",
    )
    sub.add_parser(
        "label-questions",
        help="write retrieval questions from the frozen candidates in this terminal (D86)",
    )
    sub.add_parser(
        "label-summary",
        help="aggregate counts about the labels so far (fixed lines only)",
    )
    tag = sub.add_parser(
        "tag",
        help="tag local-eligible messages with the local llama.cpp model (fixed lines only)",
    )
    tag.add_argument(
        "--limit", type=int, default=None, metavar="N", help="tag at most N messages this run"
    )
    tag.add_argument(
        "--model", default=None, metavar="ID", help="a registered model id (default: promoted)"
    )
    tag.add_argument(
        "--no-start",
        action="store_true",
        help="do not start compose services (the Airflow container has no docker)",
    )
    tag_eval = sub.add_parser(
        "tag-eval",
        help="run one model over the hand labels, store predictions, score (D92)",
    )
    tag_eval.add_argument("--model", required=True, metavar="ID", help="a registered model id")
    tag_eval.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic labels (gcw_dev only)"
    )
    tag_compare = sub.add_parser(
        "tag-compare",
        help="compare two models' stored predictions under the D93 win rule",
    )
    tag_compare.add_argument("--a", required=True, metavar="ID", help="arm A model id")
    tag_compare.add_argument("--b", required=True, metavar="ID", help="arm B model id")
    tag_compare.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic labels (gcw_dev only)"
    )
    tag_promote = sub.add_parser(
        "tag-promote",
        help="make a model the default; refused unless the latest verdict names it the winner",
    )
    tag_promote.add_argument("--model", required=True, metavar="ID", help="a registered model id")
    classifier_eval = sub.add_parser(
        "classifier-eval",
        help="train classifiers on the LLM's tags, score them on the hand labels (D144-D147)",
    )
    classifier_eval.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic labels (gcw_dev only)"
    )
    sub.add_parser(
        "encoder-model", help="download the classifier's pinned encoder, checking each sha256"
    )
    embed = sub.add_parser(
        "embed", help="embed local-eligible messages with the local model (fixed lines only)"
    )
    embed.add_argument("--synthetic", action="store_true", help="refuse any database but gcw_dev")
    retrieval_eval = sub.add_parser(
        "retrieval-eval", help="search each question with one method, store and score (D104)"
    )
    retrieval_eval.add_argument("--method", required=True, metavar="M", help="vector or hybrid")
    retrieval_eval.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic questions (gcw_dev only)"
    )
    retrieval_compare = sub.add_parser(
        "retrieval-compare", help="apply the D104 win rule to two stored retrieval runs"
    )
    retrieval_compare.add_argument("--a", required=True, metavar="M", help="vector (baseline)")
    retrieval_compare.add_argument("--b", required=True, metavar="M", help="hybrid (variant)")
    retrieval_compare.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic questions (gcw_dev only)"
    )
    retrieval_promote = sub.add_parser(
        "retrieval-promote",
        help="make a method the default; refused unless the latest verdict names it the winner",
    )
    retrieval_promote.add_argument("--method", required=True, metavar="M", help="vector or hybrid")
    identity = sub.add_parser(
        "answer-identity",
        help="hash what search returns and the model would be sent (synthetic only, D136)",
    )
    identity.add_argument(
        "--synthetic", action="store_true", help="required: the committed questions, gcw_dev only"
    )
    retrieval_misses = sub.add_parser(
        "retrieval-misses",
        help="where the latest retrieval-eval of each method ranked the right message (counts)",
    )
    retrieval_misses.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic questions (gcw_dev only)"
    )
    ask = sub.add_parser(
        "ask", help="ask the chat questions at a prompt; answers go to the terminal only (D113)"
    )
    ask.add_argument("--synthetic", action="store_true", help="refuse any database but gcw_dev")
    answer_eval = sub.add_parser(
        "answer-eval", help="answer each question with the local model and score (D112)"
    )
    answer_eval.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic questions (gcw_dev only)"
    )
    answer_eval.add_argument(
        "--variant", default=None, metavar="V", help="prompt variant a or b (default: promoted)"
    )
    answer_compare = sub.add_parser(
        "answer-compare", help="apply the D121 win rule to the stored A and B answer runs"
    )
    answer_compare.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic questions (gcw_dev only)"
    )
    answer_promote = sub.add_parser(
        "answer-promote",
        help="make a prompt variant the default; refused unless the latest verdict names it",
    )
    answer_promote.add_argument("--variant", required=True, metavar="V", help="a or b")
    grade = sub.add_parser(
        "grade-answers",
        help="hand-grade answers in this terminal; stores grades and IDs, no text (D120)",
    )
    grade.add_argument(
        "--n", type=int, default=DEFAULT_COUNT, metavar="N", help="answers to grade this run"
    )
    grade.add_argument(
        "--synthetic", action="store_true", help="the committed synthetic questions (gcw_dev only)"
    )
    grade_summary = sub.add_parser(
        "grade-summary", help="counts and rates of the hand grades (fixed lines only)"
    )
    grade_summary.add_argument(
        "--synthetic", action="store_true", help="the synthetic grades (gcw_dev only)"
    )
    eval_all_cmd = sub.add_parser(
        "eval-all", help="run every retrieval and answer eval in order, then promote (D122)"
    )
    eval_all_cmd.add_argument(
        "--synthetic", action="store_true", help="synthetic questions, gcw_dev only, no promotion"
    )
    provenance = sub.add_parser(
        "eval-provenance",
        help="hashes of the questions and stored eval runs, and whether they agree (D143)",
    )
    provenance.add_argument(
        "--synthetic", action="store_true", help="the committed questions and synthetic runs"
    )
    sub.add_parser(
        "dashboard-services",
        help="start the db, llm (promoted model) and embed services the dashboard needs",
    )
    for name, text in _SERVE_TARGETS.items():
        target = sub.add_parser(name, help=text)
        if name not in ("serve-down", "tunnel-up", "tunnel-down", "tunnel-status"):
            target.add_argument(
                "--synthetic", action="store_true", help="refuse any database but gcw_dev"
            )
        if name == "revoke-link":
            target.add_argument("--member", required=True, metavar="ID", help="a member id")
        if name == "usage-record":
            target.add_argument(
                "--no-pr", action="store_true", help="leave the worktree; push nothing"
            )
        if name == "go-live":
            target.add_argument(
                "--no-tunnel", action="store_true", help="with --synthetic: this machine only"
            )
    redeploy_cmd = sub.add_parser(
        "redeploy",
        help="checks, consent-coverage, real-ingest, reset-window, go-live and a last check",
    )
    redeploy_cmd.add_argument(
        "--synthetic", action="store_true", help="gcw_dev and the generated exports only"
    )
    redeploy_cmd.add_argument(
        "--no-tunnel", action="store_true", help="with --synthetic: this machine only"
    )
    redeploy_cmd.add_argument(
        "--from",
        dest="start",
        default=redeploy.STEPS[0],
        metavar="STEP",
        help=f"continue at a step: {', '.join(redeploy.STEPS)}",
    )
    llm_model = sub.add_parser(
        "llm-model", help="download a registered model file, checking its sha256"
    )
    llm_model.add_argument(
        "--model", default=DEFAULT_MODEL_ID, metavar="ID", help="a registered model id"
    )
    real = sub.add_parser(
        "real-ingest",
        help="guarded pipeline run for a real-data env file; prints allowlisted lines only",
    )
    real.add_argument(
        "--env-file", default="", metavar="PATH", help="the env file (empty means not set)"
    )
    return parser


def _parse_check(path: Path) -> int:
    """Counts and exception class names only. Exit 1 if any error or no threads were found."""
    try:
        report = check_export(path)
    except Exception as exc:  # unexpected failure: class name only, no path, no message
        print(f"error: parse-check failed ({type(exc).__name__})")
        return 1
    if not report.threads:
        print(_NO_THREADS)
        return 1
    for line in render(report):
        print(line)
    return 1 if report.errors else 0


def _parse(paths: Sequence[Path]) -> int:
    """Print counts only. Never print message content, names or titles."""
    stats = ParseStats()
    start = time.perf_counter()
    try:
        for _ in parse_export(paths, stats):
            pass
    except ParseError as exc:
        print(f"error: {exc}")
        return 1
    elapsed = time.perf_counter() - start
    if not stats.thread_ids:
        print(_NO_THREADS)
        return 1
    print(f"threads: {len(stats.thread_ids)}")
    print(f"messages: {stats.messages}")
    print(f"duplicates dropped: {stats.duplicates_dropped}")
    print(f"elapsed seconds: {elapsed:.2f}")
    return 0


def _migrate() -> int:
    try:
        url = database_url()
    except ValidationError:
        print(_NO_DB_CONFIG)
        return 1
    print(f"target database: {database_name(url)}")
    try:
        applied = migrate(url)
    except MigrationError as exc:
        print(f"error: {exc}")
        return 1
    except psycopg.Error as exc:
        print(f"error: migrate failed ({type(exc).__name__})")
        return 1
    for version in applied:
        print(f"applied: {version}")
    print(f"migrations applied: {len(applied)}")
    return 0


def _check_landing(landing: Path) -> int:
    """Consent check: counts only, never folder names, IDs or paths inside the landing dir.

    Fails if there are no export roots, no thread folders, or none of the allowlisted IDs found.
    An empty allowlist is reported as 0 configured (and so fails), not as an error.
    """
    try:
        allowlist = load_allowlist()
    except AllowlistError as exc:
        print(f"error: {exc}")
        return 1
    report = check_landing(landing, allowlist)
    if not report.roots:
        print(_NO_ROOTS)
        return 1
    for line in report.lines():
        print(line)
    if report.thread_folders == 0:
        print("error: no thread folders found in the landing directory")
        return 1
    if not report.found:
        print("error: none of the allowlisted IDs were found (check GCW_THREAD_ALLOWLIST)")
        return 1
    return 0


def _last_run() -> int:
    """Print counts from the latest load run. Never prints anything but numbers and status."""
    try:
        url = database_url()
    except ValidationError:
        print(_NO_DB_CONFIG)
        return 1
    print(f"target database: {database_name(url)}")
    try:
        run = latest_run(url)
    except psycopg.Error as exc:
        print(f"error: could not read load runs ({type(exc).__name__})")
        return 1
    if run is None:
        print("error: no load runs recorded")
        return 1
    print(f"load id: {run.load_id}")
    print(f"status: {run.status}")
    print(f"rows parsed: {run.rows_parsed}")
    print(f"rows inserted: {run.rows_inserted}")
    elapsed = "n/a" if run.elapsed_seconds is None else f"{run.elapsed_seconds:.2f}"
    print(f"elapsed seconds: {elapsed}")
    return 0


def _ingest(paths: Sequence[Path]) -> int:
    """Parse and load allowlisted threads. Counts only. Errors name the exception type only."""
    try:
        allowlist = require_allowlist()  # deny by default: no allowlist, no ingest
    except AllowlistError as exc:
        print(f"error: {exc}")
        return 1
    if not any(fmt.select_threads(path, allowlist).threads for path in paths):
        print(_NO_ALLOWLISTED_THREADS)  # checked first so a wrong path leaves no run row behind
        return 1
    try:
        url = database_url()
    except ValidationError:
        print(_NO_DB_CONFIG)
        return 1
    print(f"target database: {database_name(url)}")
    stats = ParseStats()
    start = time.perf_counter()
    try:
        result = load_messages(
            url, parse_export_consented(paths, allowlist, stats), roots_count=len(paths)
        )
    except LoadError as exc:  # class name, row index, field name only
        print(f"error: ingest failed ({exc.summary})")
        return 1
    except psycopg.errors.UndefinedTable:
        print("error: raw tables missing; run `gcw migrate` first")
        return 1
    except Exception as exc:  # psycopg messages can echo row data, so print the type only
        print(f"error: ingest failed ({type(exc).__name__})")
        return 1
    elapsed = time.perf_counter() - start
    print(f"threads allowlisted: {len(stats.thread_ids)}")
    print(f"folders skipped (not allowlisted): {stats.folders_not_allowlisted}")
    print(f"folders skipped (unrecognised shape): {stats.folders_other_shape}")
    print(f"rows parsed: {result.rows_parsed}")
    print(f"rows inserted: {result.rows_inserted}")
    print(f"duplicates skipped: {result.duplicates_skipped}")
    if result.rows_purged:
        print(f"rows left out (purged members): {result.rows_purged}")
    print(f"elapsed seconds: {elapsed:.2f}")
    return 0


def _run(argv: Sequence[str] | None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging()
    if args.command == "parse":
        return _parse(args.paths)
    if args.command == "parse-check":
        return _parse_check(args.path)
    if args.command == "ingest":
        if bool(args.paths) == (args.landing is not None):
            build_parser().error("give export path(s) or --landing DIR, not both or neither")
        if args.landing is not None:
            roots = find_export_roots(args.landing)
            if not roots:
                print(_NO_ROOTS)
                return 1
            return _ingest(roots)
        return _ingest(args.paths)
    if args.command == "check-landing":
        return _check_landing(args.landing)
    if args.command == "real-ingest":
        return real_ingest.run(args.env_file)
    if args.command == "metrics":
        return metrics.run()
    if args.command == "redaction-audit":
        # Imported here: the redaction dependencies are dev-only, and the Airflow image's venv
        # (which runs every other command) does not have them.
        from gcwrapped import redaction_audit

        return redaction_audit.run()
    if args.command == "text-audit":
        from gcwrapped import text_audit

        return text_audit.run()
    if args.command == "label-tags":
        return labeling.run_label_tags()
    if args.command == "label-questions":
        return labeling.run_label_questions()
    if args.command == "label-summary":
        return labeling.run_label_summary()
    if args.command == "tag":
        if args.no_start:
            return tagging.run_tag(
                limit=args.limit, model_id=args.model, start_db=None, start_llm=None
            )
        return tagging.run_tag(limit=args.limit, model_id=args.model)
    if args.command == "tag-eval":
        return tagging.run_tag_eval(args.model, synthetic=args.synthetic)
    if args.command == "tag-compare":
        return tagging.run_tag_compare(args.a, args.b, synthetic=args.synthetic)
    if args.command == "tag-promote":
        return tagging.run_tag_promote(args.model)
    if args.command == "llm-model":
        return tagging.run_llm_model(args.model)
    if args.command == "classifier-eval":
        # Imported here: scikit-learn is in a dev dependency group the Airflow image lacks.
        from gcwrapped.classifier import commands as classifier

        return classifier.run_classifier_eval(synthetic=args.synthetic)
    if args.command == "encoder-model":
        from gcwrapped.classifier import encoder_model

        return encoder_model.run_encoder_model()
    if args.command == "embed":
        return retrieval.run_embed(synthetic=args.synthetic)
    if args.command == "retrieval-eval":
        return retrieval.run_retrieval_eval(args.method, synthetic=args.synthetic)
    if args.command == "retrieval-compare":
        return retrieval.run_retrieval_compare(args.a, args.b, synthetic=args.synthetic)
    if args.command == "retrieval-promote":
        return retrieval.run_retrieval_promote(args.method)
    if args.command == "retrieval-misses":
        return retrieval.run_retrieval_misses(synthetic=args.synthetic)
    if args.command == "answer-identity":
        return answers.run_answer_identity(synthetic=args.synthetic)
    if args.command == "ask":
        return answers.run_ask(synthetic=args.synthetic)
    if args.command == "answer-eval":
        return answers.run_answer_eval(synthetic=args.synthetic, variant=args.variant)
    if args.command == "answer-compare":
        return answers.run_answer_compare(synthetic=args.synthetic)
    if args.command == "answer-promote":
        return answers.run_answer_promote(args.variant)
    if args.command == "grade-answers":
        return answers.run_grade_answers(args.n, synthetic=args.synthetic)
    if args.command == "grade-summary":
        return answers.run_grade_summary(synthetic=args.synthetic)
    if args.command == "eval-all":
        return eval_all.run(synthetic=args.synthetic)
    if args.command == "eval-provenance":
        return eval_provenance.run(synthetic=args.synthetic)
    if args.command in _SERVE_TARGETS:
        return _serve(args)
    if args.command == "redeploy":
        return redeploy.run(
            synthetic=args.synthetic, use_tunnel=not args.no_tunnel, start=args.start
        )
    if args.command == "dashboard-services":
        return dashboard_services.run()
    if args.command == "purge-member":
        return purge_member.run(args.member, confirm=args.confirm, synthetic=args.synthetic)
    if args.command == "consent-template":
        return ledger.run_template()
    if args.command == "consent-load":
        return purge_member.consent_load(_no_op if args.no_start else docker.start_database)
    if args.command == "purge-unlisted":
        return purge.run(confirm=args.confirm)
    if args.command == "consent-prune":
        return consent_prune.run(apply=args.apply)
    if args.command == "consent-coverage":
        return consent_coverage.run()
    if args.command == "last-run":
        return _last_run()
    if args.command == "migrate":
        return _migrate()
    return 2  # unreachable while subcommands are required


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. An unhandled Exception prints its type name only, then exits 1.

    Settings load before any command's own error handling, and pydantic or logging errors echo the
    raw input value, so str(exc) and tracebacks must never reach the terminal. SystemExit and
    KeyboardInterrupt are not Exceptions and pass through. GCW_TRACEBACK=1 re-raises instead; it is
    read from os.environ because Settings may be what failed. Dev only, synthetic data only.
    """
    try:
        return _run(argv)
    except Exception as exc:
        if os.environ.get(TRACEBACK_VAR) == "1":
            raise
        print(f"gcw: failed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
