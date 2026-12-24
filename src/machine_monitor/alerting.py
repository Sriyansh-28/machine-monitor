"""When an alert opens and closes, given one score per minute."""

from dataclasses import dataclass
from typing import NamedTuple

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


class State(NamedTuple):  # a tuple, because training makes many millions of these
    """Where things stand at the end of a minute. It is all that the next minute needs to know."""

    minute: int
    bad_in_a_row: int
    alert_since: int | None


def follow(
    minutes: np.ndarray, scores: np.ndarray, limits: Limits, before: State | None = None
) -> list[State]:
    """The state after each minute. Open after ten bad minutes in a row, close only below the
    lower threshold.

    A NaN score means "not enough data". It breaks a row of bad minutes, as a missing minute
    does, but it never closes an open alert.
    """
    states = []
    state = before or State(-1, 0, None)
    for minute, score in zip(minutes.tolist(), scores.tolist(), strict=True):
        in_a_row, since = 0, state.alert_since
        if since is not None:
            if score < limits.close_below:
                since = None
        elif score > limits.open_above:
            in_a_row = 1 + (state.bad_in_a_row if state.minute == minute - 1 else 0)
            if in_a_row == MINUTES_IN_A_ROW:
                in_a_row, since = 0, minute + 1
        state = State(minute, in_a_row, since)
        states.append(state)
    return states


def to_episodes(states: list[State], before: State | None = None) -> list[Episode]:
    """The alerts these states describe, starting with one that was already open."""
    found = []
    since = before.alert_since if before else None
    for state in states:
        if since is not None and state.alert_since is None:
            found.append(Episode(since, state.minute + 1))
        since = state.alert_since
    if since is not None:
        found.append(Episode(since, None))
    return found


def find_episodes(minutes: np.ndarray, scores: np.ndarray, limits: Limits) -> list[Episode]:
    """The same answer as following every minute, much faster. Setting a threshold needs that."""
    bad = np.flatnonzero(scores > limits.open_above)
    good = np.flatnonzero(scores < limits.close_below)
    # Number the bad minutes within each unbroken row, and keep the tenth of every row.
    new_row = np.flatnonzero(np.diff(bad, prepend=-2) + np.diff(minutes[bad], prepend=-2) != 2)
    tenth = new_row + MINUTES_IN_A_ROW - 1
    openings = bad[tenth[tenth < np.append(new_row[1:], len(bad))]]
    found: list[Episode] = []
    position = 0
    while (which := np.searchsorted(openings, position)) < len(openings):
        opened = int(openings[which])
        ending = np.searchsorted(good, opened)
        closed = int(good[ending]) if ending < len(good) else None
        found.append(
            Episode(int(minutes[opened]) + 1, None if closed is None else int(minutes[closed]) + 1)
        )
        if closed is None:
            break
        position = closed
    return found
