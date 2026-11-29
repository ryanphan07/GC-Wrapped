"""The encoder fit check (D146): can this laptop train and run arm (b)?

Trains the production encoder code on synthetic messages and measures training wall time, peak
resident memory, swap growth and inference time per message, each against a threshold fixed before
the run. `scripts/encoder_fitcheck.py` supplies the synthetic messages. Needs the `encoder` group.
"""

import resource
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from gcwrapped import memory
from gcwrapped.classifier import encoder, encoder_model
from gcwrapped.config import DEFAULT_ENV_FILE, env_file_path
from gcwrapped.docker import require_no_other_stack
from gcwrapped.tagging.scoring import nearest_rank

TRAINING_MESSAGES = 6000
INFERENCE_MESSAGES = 200
# D146 thresholds. The latency one is a tenth of the LLM p50 of the real tagging eval of
# qwen3.5-4b-q4_k_m (METRICS.md, Tagging eval, cd95e19); the real verdict reads that p50 from the
# stored predictions instead.
MAX_TRAINING_SECONDS = 60 * 60
MAX_PEAK_RSS_GIB = 3.0
MAX_SWAP_GROWTH_MIB = memory.MAX_SWAP_GROWTH_KIB // 1024
LLM_P50_SECONDS = 2.696
MAX_INFERENCE_P50_SECONDS = LLM_P50_SECONDS / 10


class NotDefaultEnvFileError(Exception):
    """The fit check is synthetic only: it runs with the default env file alone."""


class WrongMessageCountError(Exception):
    """The fit check is defined for TRAINING_MESSAGES training messages."""


@dataclass(frozen=True)
class Measurements:
    training_seconds: float
    peak_rss_gib: float
    swap_growth_mib: float
    inference_p50: float
    inference_p95: float


def checks(found: Measurements) -> list[tuple[str, bool]]:
    """(what was checked against which threshold, whether it passed), in D146's order."""
    return [
        (
            f"training wall time at most {MAX_TRAINING_SECONDS} seconds",
            found.training_seconds <= MAX_TRAINING_SECONDS,
        ),
        (f"peak RSS at most {MAX_PEAK_RSS_GIB} GiB", found.peak_rss_gib <= MAX_PEAK_RSS_GIB),
        (
            f"swap growth at most {MAX_SWAP_GROWTH_MIB} MiB",
            found.swap_growth_mib <= MAX_SWAP_GROWTH_MIB,
        ),
        (
            f"inference p50 at most {MAX_INFERENCE_P50_SECONDS:.4f} seconds",
            found.inference_p50 <= MAX_INFERENCE_P50_SECONDS,
        ),
    ]


def measure(
    directory: Path, texts: Sequence[str], labels: Sequence[tuple[str, str]]
) -> Measurements:
    """Load and train on `texts`, then predict the first INFERENCE_MESSAGES one at a time."""
    start = memory.start_pass()  # prints; refuses a machine already swapping (D126)
    began = time.perf_counter()
    classifier = encoder.EncoderClassifier(directory)
    tokens = sorted(len(classifier.tokenize(text)) for text in texts)
    print(f"training input tokens p50: {nearest_rank(tokens, 50)}")
    print(f"training input tokens max: {tokens[-1]}", flush=True)

    def progress(epoch: int) -> None:
        elapsed = time.perf_counter() - began
        print(f"epoch {epoch} of {encoder.EPOCHS} done at seconds: {elapsed:.1f}", flush=True)

    classifier.fit(texts, labels, progress)
    training = time.perf_counter() - began
    seconds: list[float] = []
    for text in texts[:INFERENCE_MESSAGES]:
        one = time.perf_counter()
        classifier.predict(text)
        seconds.append(time.perf_counter() - one)
    end = memory.read()
    print(f"available memory at end (MiB): {end.available_kib // 1024}")
    print(f"swap in use at end (MiB): {-(-end.swap_used_kib // 1024)}")
    p50, p95 = (nearest_rank(seconds, percent) for percent in (50, 95))
    assert p50 is not None and p95 is not None
    return Measurements(
        training_seconds=training,
        # ru_maxrss is in KiB on Linux: the most this process ever held.
        peak_rss_gib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024),
        swap_growth_mib=(end.swap_used_kib - start.swap_used_kib) / 1024,
        inference_p50=p50,
        inference_p95=p95,
    )


def run(texts: Sequence[str], labels: Sequence[tuple[str, str]]) -> int:
    """`make encoder-fitcheck`. Exit 0 once measured, whether the check passed or not."""
    step = "env file"
    try:
        if env_file_path() != DEFAULT_ENV_FILE:
            raise NotDefaultEnvFileError
        step = "messages"
        if len(texts) != TRAINING_MESSAGES or len(labels) != TRAINING_MESSAGES:
            raise WrongMessageCountError
        step = "docker"
        require_no_other_stack()
        step = "model"
        directory = encoder_model.require_present()
        torch_version, transformers_version = encoder.versions()
        print(f"model id: {encoder_model.ENCODER_ID}")
        print(f"model revision: {encoder_model.REVISION}")
        print(f"torch version: {torch_version}")
        print(f"transformers version: {transformers_version}")
        print(f"torch threads: {encoder.THREADS}")
        print(f"training messages: {len(texts)}")
        step = "training"
        found = measure(directory, texts, labels)
    except Exception as exc:  # type name only, as every command
        print(f"encoder-fitcheck: failed at {step} ({type(exc).__name__})")
        return 1
    print(f"training seconds: {found.training_seconds:.1f}")
    print(f"peak RSS (GiB): {found.peak_rss_gib:.3f}")
    print(f"swap growth (MiB): {found.swap_growth_mib:.1f}")
    print(f"inference messages: {INFERENCE_MESSAGES}")
    print(f"inference p50 seconds per message: {found.inference_p50:.4f}")
    print(f"inference p95 seconds per message: {found.inference_p95:.4f}")
    results = checks(found)
    for name, passed in results:
        print(f"check {name}: {'pass' if passed else 'fail'}")
    print(f"fit check: {'pass' if all(passed for _, passed in results) else 'fail'}")
    print("encoder-fitcheck: ok")
    return 0
