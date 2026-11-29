"""Arm (a) (D146): multinomial logistic regression on the stored vectors, one head per task.

The grid is C x class weight, chosen by 5-fold GroupKFold with groups = (thread, session), scored
by macro-F1 against the teacher's labels, then refitted on the whole training set (D145). The eval
messages never reach this module before the final prediction. lbfgs has no randomness, so the same
data gives the same model.
"""

import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from gcwrapped.classifier.data import Vector
from gcwrapped.tagging import scoring

C_GRID = (0.01, 0.1, 1.0, 10.0)
CLASS_WEIGHTS: tuple[str | None, ...] = (None, "balanced")
MAX_ITER = 2000
FOLDS = 5
# With every core, thread contention made a small fit many times slower than with a few threads.
BLAS_THREADS = 4


class TooFewGroupsError(Exception):
    """The training set spans fewer conversation sessions than there are folds."""


class TooFewClassesError(Exception):
    """The teacher gave every training message the same label."""


@dataclass(frozen=True)
class Choice:
    """The chosen hyperparameters and their cross-validated agreement with the teacher."""

    c: float
    class_weight: str | None
    cv_macro_f1: float  # mean over the folds
    cv_accuracy: float  # mean over the folds


@dataclass(frozen=True)
class Head:
    """One fitted classifier (topic or sentiment)."""

    model: Any  # sklearn's LogisticRegression; sklearn ships no types
    choice: Choice
    hit_max_iter: int  # fits (folds and the refit) that stopped at MAX_ITER

    def predict(self, vector: Vector) -> str:
        return str(self.model.predict(vector.reshape(1, -1))[0])


def _fit(x: Vector, y: Sequence[str], c: float, class_weight: str | None) -> tuple[Any, bool]:
    """(the fitted model, whether the solver stopped at its iteration limit)."""
    model = LogisticRegression(C=c, class_weight=class_weight, solver="lbfgs", max_iter=MAX_ITER)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)  # counted below and printed
        model.fit(x, np.asarray(y))
    return model, bool(np.max(model.n_iter_) >= MAX_ITER)


def fit_head(x: Vector, y: Sequence[str], groups: Sequence[str]) -> Head:
    """Choose on the grid by grouped cross-validation, then refit on everything.

    Ties go to the first grid entry (smaller C, then no class weight), so the choice is
    deterministic. A fold whose training part holds one class predicts that class.
    """
    if len(set(groups)) < FOLDS:
        raise TooFewGroupsError
    if len(set(y)) < 2:
        raise TooFewClassesError
    folds = list(GroupKFold(n_splits=FOLDS).split(x, groups=np.asarray(groups)))
    best: Choice | None = None
    stopped = 0
    for c in C_GRID:
        for class_weight in CLASS_WEIGHTS:
            f1s: list[float] = []
            accuracies: list[float] = []
            for train, held in folds:
                train_y = [y[i] for i in train]
                if len(set(train_y)) < 2:
                    predicted = [train_y[0]] * len(held)
                else:
                    model, at_limit = _fit(x[train], train_y, c, class_weight)
                    stopped += at_limit
                    predicted = [str(p) for p in model.predict(x[held])]
                gold = [y[i] for i in held]
                f1s.append(scoring.macro_f1(gold, predicted))
                accuracies.append(scoring.accuracy(gold, predicted))
            choice = Choice(c, class_weight, sum(f1s) / FOLDS, sum(accuracies) / FOLDS)
            if best is None or choice.cv_macro_f1 > best.cv_macro_f1:
                best = choice
    assert best is not None  # the grid is not empty
    model, at_limit = _fit(x, y, best.c, best.class_weight)
    return Head(model, best, stopped + at_limit)
