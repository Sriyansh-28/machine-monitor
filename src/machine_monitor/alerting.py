"""When an alert opens and closes, given one score per minute."""

from dataclasses import dataclass

import numpy as np

MINUTES_IN_A_ROW = 10


@dataclass(frozen=True)
class Limits:
    open_above: float
    close_below: float


@dataclass(frozen=True)
class Episode:
    """A stretch of trouble. Times are the end of the deciding minute, in minutes since 1970."""

    opened_at: int
    closed_at: int | None  # None while it is still going on


def find_episodes(minutes: np.ndarray, scores: np.ndarray, limits: Limits) -> list[Episode]:
    """Open after ten bad minutes in a row, close only below the lower threshold.

    A NaN score means "not enough data". It breaks a row of bad minutes, as a missing minute
    does, but it never closes an open alert.
    """
    found: list[Episode] = []
    opened_at: int | None = None
    in_a_row = 0
    previous = None
    for minute, score in zip(minutes.tolist(), scores.tolist(), strict=True):
        if opened_at is not None:
            if score < limits.close_below:
                found.append(Episode(opened_at, minute + 1))
                opened_at, in_a_row = None, 0
        elif score > limits.open_above:
            in_a_row = in_a_row + 1 if previous == minute - 1 else 1
            if in_a_row == MINUTES_IN_A_ROW:
                opened_at = minute + 1
        else:
            in_a_row = 0
        previous = minute
    if opened_at is not None:
        found.append(Episode(opened_at, None))
    return found
