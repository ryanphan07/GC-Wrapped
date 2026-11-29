"""Arm (b) (D146): the pinned encoder fine-tuned on the teacher's labels, CPU only.

Arm (b) failed its fit check on memory (D151), so `make classifier-eval` does not run it. Only the
fit check and the tests use this module.

One encoder with two linear heads (topic, sentiment), trained together on the summed
cross-entropy: half the time and memory of two encoders. The input is the tagger's own user turn
(D85, D89: earlier context, then the message; no sender names), cut to MAX_TOKENS from the left so
the message being labeled, which comes last, survives. A message's representation is the mean of
its token vectors, how this model was trained to represent a sentence.

Training needs the `encoder` dependency group (torch, transformers); each is imported where it is
used, so this module imports without them, as every module of the package must. The model is read
from a local directory only; the Hugging Face libraries are put offline before they are imported. No
trained weights are ever written to disk. A fixed seed and thread count make a run repeatable.

Messages live only in memory.
"""

import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import torch

# Set before any import of the libraries: no network request and no output but this package's lines.
os.environ.update(
    HF_HUB_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
    HF_HUB_DISABLE_PROGRESS_BARS="1",
    TOKENIZERS_PARALLELISM="false",
)

from gcwrapped.labeling.schema import SENTIMENTS, TOPICS

MAX_TOKENS = 128
BATCH_SIZE = 16
EPOCHS = 3
LEARNING_RATE = 5e-5  # AdamW with its default weight decay; no schedule (D146: no tuning)
SEED = 20261129
THREADS = 8  # as the llama.cpp services; fixed so a run repeats and timings compare
SETTINGS = (MAX_TOKENS, BATCH_SIZE, EPOCHS, LEARNING_RATE, SEED, THREADS, "mean pooling")


def versions() -> tuple[str, str]:
    """(torch, transformers)."""
    import torch
    import transformers

    return str(torch.__version__), str(transformers.__version__)


class EncoderClassifier:
    """A fresh copy of the pretrained encoder with two untrained heads."""

    def __init__(self, directory: Path) -> None:
        import torch
        import transformers

        torch.set_num_threads(THREADS)
        torch.use_deterministic_algorithms(True)
        torch.manual_seed(SEED)  # the heads' initial weights, and dropout
        transformers.logging.set_verbosity_error()
        transformers.logging.disable_progress_bar()
        # The tokenizer file itself, not a class guessed from the model type.
        self._tokenizer = transformers.PreTrainedTokenizerFast.from_pretrained(
            directory, local_files_only=True
        )
        self._tokenizer.truncation_side = "left"
        self._encoder = transformers.AutoModel.from_pretrained(
            directory, local_files_only=True, use_safetensors=True, add_pooling_layer=False
        )
        config = self._encoder.config
        self._dropout = torch.nn.Dropout(config.hidden_dropout_prob)
        self._heads = torch.nn.ModuleList(
            torch.nn.Linear(config.hidden_size, len(classes)) for classes in (TOPICS, SENTIMENTS)
        )
        parameters = [*self._encoder.parameters(), *self._heads.parameters()]
        self._optimizer = torch.optim.AdamW(parameters, lr=LEARNING_RATE)

    def tokenize(self, text: str) -> list[int]:
        encoded = self._tokenizer(text, truncation=True, max_length=MAX_TOKENS)
        return [int(i) for i in encoded["input_ids"]]

    def _logits(self, batch: Sequence[Sequence[int]]) -> list["torch.Tensor"]:
        """(topic logits, sentiment logits) of token lists, padded to the longest of them."""
        import torch

        width = max(len(ids) for ids in batch)
        pad = self._tokenizer.pad_token_id
        input_ids = torch.tensor([[*ids, *[pad] * (width - len(ids))] for ids in batch])
        mask = torch.tensor([[1] * len(ids) + [0] * (width - len(ids)) for ids in batch])
        hidden = self._encoder(input_ids=input_ids, attention_mask=mask).last_hidden_state
        weights = mask.unsqueeze(-1).to(hidden.dtype)
        pooled = self._dropout((hidden * weights).sum(1) / weights.sum(1))
        return [head(pooled) for head in self._heads]

    def _loss(
        self, batch: Sequence[Sequence[int]], targets: Sequence[tuple[int, int]]
    ) -> "torch.Tensor":
        import torch

        logits = self._logits(batch)
        gold = torch.tensor(targets)
        losses = [torch.nn.functional.cross_entropy(logits[t], gold[:, t]) for t in (0, 1)]
        return losses[0] + losses[1]

    def loss(self, batch: Sequence[Sequence[int]], targets: Sequence[tuple[int, int]]) -> float:
        """The batch's loss with dropout off and no update."""
        import torch

        self._train_mode(False)
        with torch.inference_mode():
            return float(self._loss(batch, targets))

    def step(self, batch: Sequence[Sequence[int]], targets: Sequence[tuple[int, int]]) -> float:
        """One optimizer update; returns the loss before it."""
        self._train_mode(True)
        self._optimizer.zero_grad()
        loss = self._loss(batch, targets)
        loss.backward()
        self._optimizer.step()
        return float(loss.detach())

    def _train_mode(self, training: bool) -> None:
        for module in (self._encoder, self._dropout, self._heads):
            module.train(training)

    def fit(
        self,
        texts: Sequence[str],
        labels: Sequence[tuple[str, str]],
        on_epoch: Callable[[int], None] = lambda _: None,
    ) -> None:
        """EPOCHS passes in a seeded, shuffled order; `on_epoch` gets each finished one's number."""
        import torch

        tokens = [self.tokenize(text) for text in texts]
        targets = [(TOPICS.index(t), SENTIMENTS.index(s)) for t, s in labels]
        order = torch.Generator().manual_seed(SEED)
        for epoch in range(1, EPOCHS + 1):
            shuffled = torch.randperm(len(tokens), generator=order).tolist()
            for start in range(0, len(shuffled), BATCH_SIZE):
                chosen = shuffled[start : start + BATCH_SIZE]
                self.step([tokens[i] for i in chosen], [targets[i] for i in chosen])
            on_epoch(epoch)

    def predict(self, text: str) -> tuple[str, str]:
        """(topic, sentiment) of one message: tokenizing and the forward pass."""
        import torch

        self._train_mode(False)
        with torch.inference_mode():
            topic, sentiment = (int(x.argmax()) for x in self._logits([self.tokenize(text)]))
        return TOPICS[topic], SENTIMENTS[sentiment]
