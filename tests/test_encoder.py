"""Arm (b)'s encoder code (D146) with a tiny randomly initialized model: no download.

Needs the optional `encoder` group: `make test-encoder`. Without it this module is skipped.
"""

import hashlib
from importlib.util import find_spec, module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

import pytest

if find_spec("torch") is None or find_spec("transformers") is None:
    pytest.skip("needs the optional encoder dependency group", allow_module_level=True)

import torch

import tiny_encoder
from gcwrapped.classifier import encoder, encoder_model, fitcheck
from gcwrapped.labeling.schema import SENTIMENTS, TOPICS
from gcwrapped.tagging import prompt

pytestmark = pytest.mark.encoder

WORDS = ("food", "plans", "school", "work", "pizza", "friday", "exam", "shift", "ok", "lol")
TEXTS = [f"{WORDS[n % 4]} {WORDS[4 + n % 4]} {WORDS[8 + n % 2]}" for n in range(48)]
LABELS = [(("food", "plans", "school", "work")[n % 4], SENTIMENTS[n % 3]) for n in range(48)]


@pytest.fixture
def model_dir(tmp_path: Path) -> Path:
    return tiny_encoder.save(tmp_path / "tiny", WORDS)


def _batch(classifier: encoder.EncoderClassifier) -> tuple[list[list[int]], list[tuple[int, int]]]:
    tokens = [classifier.tokenize(text) for text in TEXTS[:16]]
    targets = [(TOPICS.index(t), SENTIMENTS.index(s)) for t, s in LABELS[:16]]
    return tokens, targets


def _weights(classifier: encoder.EncoderClassifier) -> list[torch.Tensor]:
    return [p.detach().clone() for p in classifier._encoder.parameters()]


def test_the_settings_are_the_pre_registered_ones() -> None:
    assert (encoder.MAX_TOKENS, encoder.BATCH_SIZE, encoder.EPOCHS) == (128, 16, 3)
    assert encoder.LEARNING_RATE == 5e-5


def test_one_training_step_reduces_the_loss(model_dir: Path) -> None:
    classifier = encoder.EncoderClassifier(model_dir)
    batch, targets = _batch(classifier)
    before = classifier.loss(batch, targets)
    weights = _weights(classifier)

    classifier.step(batch, targets)

    assert classifier.loss(batch, targets) < before
    assert any(not torch.equal(a, b) for a, b in zip(weights, _weights(classifier), strict=True))


def test_measuring_the_loss_changes_nothing_and_ignores_dropout(model_dir: Path) -> None:
    classifier = encoder.EncoderClassifier(model_dir)
    batch, targets = _batch(classifier)
    weights = _weights(classifier)
    assert classifier.loss(batch, targets) == classifier.loss(batch, targets)
    assert all(torch.equal(a, b) for a, b in zip(weights, _weights(classifier), strict=True))


def test_predictions_are_valid_labels_one_pair_per_message(model_dir: Path) -> None:
    classifier = encoder.EncoderClassifier(model_dir)
    classifier.fit(TEXTS, LABELS)
    found = [classifier.predict(text) for text in (*TEXTS[:8], "never seen words", "")]
    assert len(found) == 10
    assert all(topic in TOPICS and sentiment in SENTIMENTS for topic, sentiment in found)
    topic_logits, sentiment_logits = classifier._logits([classifier.tokenize("food")] * 2)
    assert topic_logits.shape == (2, len(TOPICS))
    assert sentiment_logits.shape == (2, len(SENTIMENTS))


def test_a_fixed_seed_gives_identical_predictions(model_dir: Path) -> None:
    runs: list[tuple[list[tuple[str, str]], list[torch.Tensor]]] = []
    for _ in range(2):
        torch.manual_seed(len(runs) + 100)  # whatever ran before must not matter
        classifier = encoder.EncoderClassifier(model_dir)
        classifier.fit(TEXTS, LABELS)
        runs.append(([classifier.predict(t) for t in TEXTS], _weights(classifier)))
    assert runs[0][0] == runs[1][0]
    assert all(torch.equal(a, b) for a, b in zip(runs[0][1], runs[1][1], strict=True))
    assert torch.get_num_threads() == encoder.THREADS


def test_every_epoch_covers_each_message_once_in_a_shuffled_order(
    model_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    classifier = encoder.EncoderClassifier(model_dir)
    sizes: list[int] = []
    seen: list[tuple[int, int]] = []

    def step(batch: list[list[int]], targets: list[tuple[int, int]]) -> float:
        sizes.append(len(batch))
        seen.extend(targets)
        return 0.0

    monkeypatch.setattr(classifier, "step", step)
    epochs: list[int] = []
    texts, labels = TEXTS[:40], LABELS[:40]
    classifier.fit(texts, labels, epochs.append)

    assert epochs == [1, 2, 3] and sizes == [16, 16, 8] * 3
    wanted = sorted((TOPICS.index(t), SENTIMENTS.index(s)) for t, s in labels)
    assert all(sorted(seen[n : n + 40]) == wanted for n in (0, 40, 80))
    assert seen[:40] != seen[40:80]


def test_a_long_input_keeps_its_end_where_the_message_to_label_is(model_dir: Path) -> None:
    classifier = encoder.EncoderClassifier(model_dir)
    tokens = classifier.tokenize("ok " * 400 + "pizza")
    start, end = classifier.tokenize("")
    assert len(tokens) == encoder.MAX_TOKENS
    assert (tokens[0], tokens[-1]) == (start, end)
    assert tokens[-2] == classifier.tokenize("pizza")[1]


def test_a_missing_model_directory_is_never_fetched(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        encoder.EncoderClassifier(tmp_path / "absent")


def test_training_writes_no_file(model_dir: Path) -> None:
    def digest() -> dict[str, str]:
        return {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in model_dir.parent.rglob("*")
            if p.is_file()
        }

    before = digest()
    classifier = encoder.EncoderClassifier(model_dir)
    classifier.fit(TEXTS[:16], LABELS[:16])
    classifier.predict("pizza")
    assert digest() == before


# --- the fit check -----------------------------------------------------------------------------


def _script() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "scripts" / "encoder_fitcheck.py"
    spec = spec_from_file_location("encoder_fitcheck_script", path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_synthetic_training_inputs_are_the_taggers_own_and_realistic() -> None:
    texts, labels = _script().synthetic_inputs(300)
    assert len(texts) == len(labels) == 300
    assert all(prompt.USER_MESSAGE_HEADER in text for text in texts)
    with_context = sum(prompt.USER_CONTEXT_HEADER in text for text in texts)
    assert with_context >= 290  # all but each thread's first message
    assert all(t in TOPICS and s in SENTIMENTS for t, s in labels)
    assert len({t for t, _ in labels}) > 5
    assert "SENTINEL" not in "".join(texts)
    assert (texts, labels) == _script().synthetic_inputs(300)


def test_the_thresholds_are_the_pre_registered_ones() -> None:
    assert fitcheck.TRAINING_MESSAGES == 6000 and fitcheck.INFERENCE_MESSAGES == 200
    at_limit = fitcheck.Measurements(3600.0, 3.0, 256.0, 0.2696, 1.0)
    assert [passed for _, passed in fitcheck.checks(at_limit)] == [True] * 4
    over = fitcheck.Measurements(3600.1, 3.001, 256.1, 0.2697, 1.0)
    assert [passed for _, passed in fitcheck.checks(over)] == [False] * 4


def test_the_fit_check_measures_and_prints_each_check(
    model_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fitcheck, "TRAINING_MESSAGES", len(TEXTS))
    monkeypatch.setattr(fitcheck, "INFERENCE_MESSAGES", 5)
    monkeypatch.setattr(encoder_model, "require_present", lambda: model_dir)
    monkeypatch.setenv("ENV_FILE", ".env")

    assert fitcheck.run(TEXTS, LABELS) == 0

    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert out.err == "" and lines[-1] == "encoder-fitcheck: ok"
    assert f"model revision: {encoder_model.REVISION}" in lines
    assert f"training messages: {len(TEXTS)}" in lines and "inference messages: 5" in lines
    assert [line.rsplit(": ", 1)[1] for line in lines if line.startswith("check ")] == ["pass"] * 4
    assert lines[-2] == "fit check: pass"
    assert sum(line.startswith("epoch ") for line in lines) == encoder.EPOCHS


def test_a_failed_check_is_reported_and_still_exits_zero(
    model_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fitcheck, "TRAINING_MESSAGES", len(TEXTS))
    monkeypatch.setattr(fitcheck, "MAX_PEAK_RSS_GIB", 0.001)
    monkeypatch.setattr(encoder_model, "require_present", lambda: model_dir)
    monkeypatch.setenv("ENV_FILE", ".env")

    assert fitcheck.run(TEXTS, LABELS) == 0

    lines = capsys.readouterr().out.splitlines()
    assert "check peak RSS at most 0.001 GiB: fail" in lines and "fit check: fail" in lines


def test_the_fit_check_refuses_another_env_file_and_a_missing_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fitcheck, "TRAINING_MESSAGES", len(TEXTS))
    other = tmp_path / "other.env"
    other.write_text("GCW_MODEL_DIR=/nowhere\n", encoding="utf-8")
    monkeypatch.setenv("ENV_FILE", str(other))
    assert fitcheck.run(TEXTS, LABELS) == 1
    monkeypatch.setenv("ENV_FILE", ".env")
    assert fitcheck.run(TEXTS[:1], LABELS[:1]) == 1
    monkeypatch.setenv("GCW_MODEL_DIR", str(tmp_path))
    assert fitcheck.run(TEXTS, LABELS) == 1
    assert capsys.readouterr().out.splitlines() == [
        "encoder-fitcheck: failed at env file (NotDefaultEnvFileError)",
        "encoder-fitcheck: failed at messages (WrongMessageCountError)",
        "encoder-fitcheck: failed at model (EncoderModelMissingError)",
    ]
