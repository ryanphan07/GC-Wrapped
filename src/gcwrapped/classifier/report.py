"""Fixed-line output for `make classifier-eval` (D145-D147).

Every line is built from numbers, schema names, model ids and version hashes, and checked with
fullmatch before anything is printed, so no message text, sender name, message ID or path can
reach the terminal even through a bug.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from gcwrapped.classifier import verdict
from gcwrapped.classifier.data import Teacher
from gcwrapped.classifier.scores import ArmScore, Scored, Scores
from gcwrapped.classifier.split import Split
from gcwrapped.labeling.schema import SENTIMENTS, TOPICS
from gcwrapped.metrics import ALLOWED_DATABASES

COMMAND = "classifier-eval"
_DATABASES = "|".join(sorted(ALLOWED_DATABASES))
_NUM = r"\d+(\.\d+)?"
_SIGNED = r"-?\d+\.\d+"
_INTERVAL = rf"\[{_SIGNED}, {_SIGNED}\]"
_MODEL = r"[A-Za-z0-9._-]+"
_HASH = r"[0-9a-f]{12}"
_PASS = "pass|fail"
_TOPICS = "|".join(TOPICS)
_SENTIMENTS = "|".join(SENTIMENTS)
_ARM = "a|b"
_CHECKS = "|".join(verdict.CHECKS)
_EXCLUDED = "eval message|session of an eval message|window holds an eval message"
UNEMBEDDED_SHAPE = r"messages without a current vector: \d+"
SHAPES = (
    rf"target database: ({_DATABASES})",
    r"labels source: (synthetic|real)",
    rf"embed version: {_HASH}",
    rf"teacher model id: {_MODEL}",
    rf"teacher prompt version: {_HASH}",
    r"eval labels: \d+",
    r"eval labels dropped \(not local-eligible\): \d+",
    r"eval labels without a stored LLM prediction: \d+",
    r"eval labels scored: \d+",
    UNEMBEDDED_SHAPE,
    r"eligible messages with a teacher tag: \d+",
    r"(primary|secondary) training messages: \d+",
    rf"(primary|secondary) excluded \(({_EXCLUDED}|tagger input holds an eval message)\): \d+",
    rf"primary training teacher topic ({_TOPICS}): \d+",
    rf"primary training teacher sentiment ({_SENTIMENTS}): \d+",
    r"eval labels without a teacher tag: \d+",
    r"eval messages where the teacher (topic|sentiment) differs from the stored LLM prediction: "
    r"\d+",
    r"arm a (topic|sentiment) C: \d+(\.\d+)?",
    r"arm a (topic|sentiment) class weight: (none|balanced)",
    rf"arm a (topic|sentiment) CV (macro-F1|accuracy) against the teacher: {_NUM}",
    r"arm a fits that stopped at the iteration limit: \d+",
    rf"arm ({_ARM}) training seconds: {_NUM}",
    rf"(llm|arm ({_ARM})) (topic|sentiment) (accuracy|macro-F1): {_NUM}",
    rf"(llm|arm ({_ARM})) (topic|sentiment) (accuracy|macro-F1) 95% interval: {_INTERVAL}",
    rf"(llm|arm ({_ARM})) p(50|95) seconds per message: {_NUM}",
    rf"(topic|sentiment) majority baseline accuracy: {_NUM}",
    rf"arm ({_ARM}) topic accuracy minus llm: {_SIGNED}",
    rf"arm ({_ARM}) topic accuracy minus llm 95% interval: {_INTERVAL}",
    rf"arm ({_ARM}) secondary split topic accuracy: {_NUM}",
    rf"arm ({_ARM}) secondary split topic accuracy 95% interval: {_INTERVAL}",
    rf"arm ({_ARM}) check lower bound of the difference at least -0\.05: ({_PASS})",
    rf"arm ({_ARM}) check lower bound of accuracy above the majority baseline: ({_PASS})",
    rf"arm ({_ARM}) check p50 at most 0\.1 of the llm p50: ({_PASS})",
    rf"arm ({_ARM}) verdict: (better|non-inferior|fails \(({_CHECKS})(, ({_CHECKS}))*\))",
    rf"winner: ({_ARM}|none)",
    r"verdict file: classifier-\d{8}T\d{12}Z\.json",
    r"classifier-eval: ok",
)
STEPS = (
    "database|label directory|labels|docker|corpus|predictions|split|vectors|training|scoring|"
    "verdict|render"
)
_FAILED_AT = rf"{COMMAND}: failed at ({STEPS}) \([A-Za-z_][A-Za-z0-9_]*\)"


class ShapeError(Exception):
    """A rendered line did not match any allowed shape. Only the class name is ever printed."""


@dataclass(frozen=True)
class Summary:
    database: str
    source: str
    embed_version: str
    teacher: Teacher
    labels: int
    dropped: int
    unpredicted: int  # eligible eval labels the stored LLM run has no row for
    scored: int
    tagged: int  # eligible messages with a teacher tag
    split: Split
    teacher_topics: Counter[str]  # over the primary training set
    teacher_sentiments: Counter[str]
    untagged: int  # eligible eval labels with no teacher tag
    topic_differs: int  # scored messages: teacher tag vs the stored LLM prediction
    sentiment_differs: int


def check(lines: Sequence[str]) -> list[str]:
    for line in lines:
        if not any(re.fullmatch(shape, line) for shape in SHAPES):
            raise ShapeError
    return list(lines)


def unembedded_line(count: int) -> str:
    return check([f"messages without a current vector: {count}"])[0]


def _f(value: float, places: int = 3) -> str:
    return f"{value:.{places}f}"


def _interval(bounds: tuple[float, float]) -> str:
    return f"[{_f(bounds[0])}, {_f(bounds[1])}]"


def _scored_lines(name: str, scored: Scored) -> list[str]:
    lines: list[str] = []
    result = scored.result
    for task, metric in (("topic", result.topic), ("sentiment", result.sentiment)):
        lines += [
            f"{name} {task} accuracy: {_f(metric.accuracy)}",
            f"{name} {task} accuracy 95% interval: {_interval(metric.accuracy_interval)}",
            f"{name} {task} macro-F1: {_f(metric.macro_f1)}",
            f"{name} {task} macro-F1 95% interval: {_interval(metric.macro_f1_interval)}",
        ]
    # Six places: a classifier's inference is far below a millisecond.
    return [
        *lines,
        f"{name} p50 seconds per message: {_f(scored.p50, 6)}",
        f"{name} p95 seconds per message: {_f(scored.p95, 6)}",
    ]


def _arm_lines(score: ArmScore) -> list[str]:
    name = f"arm {score.run.arm}"
    secondary = score.secondary.result.topic
    checks = score.verdict

    def mark(ok: bool) -> str:
        return "pass" if ok else "fail"

    return [
        *_scored_lines(name, score.primary),
        f"{name} topic accuracy minus llm: {_f(score.minus_llm.difference)}",
        f"{name} topic accuracy minus llm 95% interval: {_interval(score.minus_llm.interval)}",
        f"{name} secondary split topic accuracy: {_f(secondary.accuracy)}",
        f"{name} secondary split topic accuracy 95% interval: "
        f"{_interval(secondary.accuracy_interval)}",
        f"{name} check lower bound of the difference at least -0.05: {mark(checks.margin_ok)}",
        f"{name} check lower bound of accuracy above the majority baseline: "
        f"{mark(checks.majority_ok)}",
        f"{name} check p50 at most 0.1 of the llm p50: {mark(checks.latency_ok)}",
        f"{name} verdict: {checks.text}",
    ]


def render(summary: Summary, scores: Scores, verdict_file: str) -> list[str]:
    primary, secondary = summary.split.primary, summary.split.secondary
    lines = [
        f"target database: {summary.database}",
        f"labels source: {summary.source}",
        f"embed version: {summary.embed_version}",
        f"teacher model id: {summary.teacher.model_id}",
        f"teacher prompt version: {summary.teacher.prompt_version}",
        f"eval labels: {summary.labels}",
        f"eval labels dropped (not local-eligible): {summary.dropped}",
        f"eval labels without a stored LLM prediction: {summary.unpredicted}",
        f"eval labels scored: {summary.scored}",
        unembedded_line(0),  # any other count refuses the run before it gets here
        f"eligible messages with a teacher tag: {summary.tagged}",
        f"primary training messages: {len(primary.ids)}",
        f"primary excluded (eval message): {primary.in_eval}",
        f"primary excluded (session of an eval message): {primary.by_neighbour}",
        f"primary excluded (tagger input holds an eval message): {primary.by_context}",
        f"secondary training messages: {len(secondary.ids)}",
        f"secondary excluded (eval message): {secondary.in_eval}",
        f"secondary excluded (window holds an eval message): {secondary.by_neighbour}",
        f"secondary excluded (tagger input holds an eval message): {secondary.by_context}",
        *(f"primary training teacher topic {t}: {summary.teacher_topics[t]}" for t in TOPICS),
        *(
            f"primary training teacher sentiment {s}: {summary.teacher_sentiments[s]}"
            for s in SENTIMENTS
        ),
        f"eval labels without a teacher tag: {summary.untagged}",
        "eval messages where the teacher topic differs from the stored LLM prediction: "
        f"{summary.topic_differs}",
        "eval messages where the teacher sentiment differs from the stored LLM prediction: "
        f"{summary.sentiment_differs}",
    ]
    for score in scores.arms:
        lines += [
            *score.run.details,
            f"arm {score.run.arm} training seconds: {_f(score.run.training_seconds, 2)}",
        ]
    topic, sentiment = scores.llm.result.topic, scores.llm.result.sentiment
    lines += [
        *_scored_lines("llm", scores.llm),
        f"topic majority baseline accuracy: {_f(topic.baseline)}",
        f"sentiment majority baseline accuracy: {_f(sentiment.baseline)}",
    ]
    for score in scores.arms:
        lines += _arm_lines(score)
    lines += [f"winner: {scores.winner}", f"verdict file: {verdict_file}", f"{COMMAND}: ok"]
    return check(lines)


def failure_line(step: str, exc: BaseException) -> str:
    line = f"{COMMAND}: failed at {step} ({type(exc).__name__})"
    if re.fullmatch(_FAILED_AT, line) is None:  # only a strange exception name can land here
        line = f"{COMMAND}: failed at {step} (Exception)"
    return line
