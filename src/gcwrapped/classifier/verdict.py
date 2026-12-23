"""The pre-registered win rule (D147): pure functions, no I/O.

An arm passes only if all three hold: the lower bound of the paired interval of its topic accuracy
minus the LLM's is at least -0.05; the lower bound of its own topic accuracy interval is above the
majority-class accuracy; and its p50 seconds per message is at most one tenth of the LLM's.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from gcwrapped.tagging import scoring

MARGIN = scoring.MARGIN  # -0.05, the D93 margin
MAX_LATENCY_SHARE = 0.1
CHECKS = ("margin", "majority", "latency")  # the order failed checks are named in
NO_WINNER = "none"
_FLOAT_NOISE_PLACES = 9  # as D93: a bound that differs by float noise counts as equal


@dataclass(frozen=True)
class ArmVerdict:
    margin_ok: bool
    majority_ok: bool
    latency_ok: bool
    superior: bool  # the paired lower bound is above 0

    @property
    def passes(self) -> bool:
        return self.margin_ok and self.majority_ok and self.latency_ok

    @property
    def text(self) -> str:
        """ "better", "non-inferior" or "fails (<failed checks>)"."""
        if self.passes:
            return "better" if self.superior else "non-inferior"
        ok = (self.margin_ok, self.majority_ok, self.latency_ok)
        failed = [name for name, passed in zip(CHECKS, ok, strict=True) if not passed]
        return f"fails ({', '.join(failed)})"


def judge(
    difference_lower: float,
    accuracy_lower: float,
    majority: float,
    p50: float,
    llm_p50: float,
) -> ArmVerdict:
    """`difference_lower`: lower bound of (arm minus LLM). `accuracy_lower`: the arm's own."""

    def clean(value: float) -> float:
        return round(value, _FLOAT_NOISE_PLACES)

    return ArmVerdict(
        margin_ok=clean(difference_lower) >= MARGIN,
        majority_ok=clean(accuracy_lower) > clean(majority),
        latency_ok=clean(p50) <= clean(llm_p50 * MAX_LATENCY_SHARE),
        superior=clean(difference_lower) > 0,
    )


def winner(verdicts: Mapping[str, ArmVerdict]) -> str:
    """The passing arm's name, or "none". Two passing arms raise ValueError: D147's tie-break
    between them went with arm (b) (D151)."""
    passing = [arm for arm, verdict in verdicts.items() if verdict.passes] or [NO_WINNER]
    (only,) = passing
    return only
