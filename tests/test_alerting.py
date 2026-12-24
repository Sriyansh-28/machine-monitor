import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from machine_monitor.alerting import (
    MINUTES_IN_A_ROW,
    Episode,
    Limits,
    find_episodes,
    follow,
    to_episodes,
)

LIMITS = Limits(open_above=0.5, close_below=0.3)
N = MINUTES_IN_A_ROW


def episodes(scores: list[float], minutes: list[int] | None = None) -> list[Episode]:
    """Both ways of finding episodes, which must always agree."""
    clock = np.arange(len(scores)) if minutes is None else np.array(minutes)
    series = np.array(scores, dtype=float)
    step_by_step = to_episodes(follow(clock, series, LIMITS))
    assert find_episodes(clock, series, LIMITS) == step_by_step
    return step_by_step


def test_opens_at_the_end_of_the_tenth_bad_minute() -> None:
    assert episodes([0.1] * 5 + [0.9] * N) == [Episode(opened_at=5 + N, closed_at=None)]


def test_a_short_burst_opens_nothing() -> None:
    assert episodes([0.9] * (N - 1) + [0.1] + [0.9] * (N - 1)) == []


def test_exactly_at_the_threshold_is_not_above_it() -> None:
    assert episodes([0.5] * 3 * N) == []


def test_between_the_thresholds_it_stays_open_so_it_does_not_flicker() -> None:
    wobble = [0.9] * N + [0.45, 0.55, 0.35, 0.6, 0.31] * 5
    assert episodes(wobble) == [Episode(N, None)]


def test_closes_below_the_lower_threshold_and_can_open_again() -> None:
    result = episodes([0.9] * N + [0.2] + [0.9] * N)
    assert result == [Episode(N, N + 1), Episode(2 * N + 1, None)]


def test_a_minute_without_enough_data_breaks_the_row() -> None:
    assert episodes([0.9] * (N - 1) + [np.nan] + [0.9] * (N - 1)) == []


def test_a_missing_minute_breaks_the_row() -> None:
    clock = [*range(N - 1), *range(N, 2 * N - 1)]
    assert episodes([0.9] * len(clock), clock) == []


def test_an_open_alert_survives_silence() -> None:
    """No data is not the same as healthy."""
    clock = [*range(N), 5_000, 5_001]
    assert episodes([0.9] * N + [np.nan, 0.4], clock) == [Episode(N, None)]


# Stretches of one level, so that rows of ten and more turn up often.
stretches = st.lists(
    st.tuples(st.sampled_from([0.9, 0.5, 0.4, 0.3, 0.1, np.nan]), st.integers(1, 14)), max_size=20
)


@settings(max_examples=500, deadline=None)
@given(stretches, st.data())
def test_any_series_gives_the_same_episodes_both_ways(
    levels: list[tuple[float, int]], data: st.DataObject
) -> None:
    scores = [level for level, length in levels for _ in range(length)]
    gaps = data.draw(st.lists(st.integers(0, max(len(scores) - 1, 0)), max_size=4))
    clock = [minute + 7 * sum(minute >= gap for gap in gaps) for minute in range(len(scores))]
    episodes(scores, clock)


@settings(max_examples=200, deadline=None)
@given(stretches, st.integers(0, 200))
def test_following_can_stop_and_carry_on_anywhere(
    levels: list[tuple[float, int]], cut: int
) -> None:
    """The live service does this with every batch."""
    scores = np.array([level for level, length in levels for _ in range(length)], dtype=float)
    clock = np.arange(len(scores))
    whole = follow(clock, scores, LIMITS)
    first = follow(clock[:cut], scores[:cut], LIMITS)
    rest = follow(clock[cut:], scores[cut:], LIMITS, first[-1] if first else None)
    assert first + rest == whole
