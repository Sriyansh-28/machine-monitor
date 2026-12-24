import numpy as np
import pytest

from machine_monitor.features import FEATURES, WINDOW_MINUTES, minute_sums, window_features
from machine_monitor.signals import SCALE, SIGNALS

START = 1_580_515_200  # 1 February 2020, 00:00


def readings(hours: float, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Random but plausible readings, one every 10 seconds."""
    rng = np.random.default_rng(seed)
    seconds = START + np.arange(int(hours * 360)) * 10
    values = rng.integers(0, 10 * SCALE, size=(len(seconds), len(SIGNALS)))
    values[:, 7:] = rng.integers(0, 2, size=(len(seconds), len(SIGNALS) - 7)) * SCALE
    return seconds, values


def feature(result: np.ndarray, name: str) -> np.ndarray:
    return result[:, FEATURES.index(name)]


def test_features_are_the_averages_of_the_last_four_hours() -> None:
    seconds, values = readings(hours=6)
    result = window_features(minute_sums(seconds, values))
    last_four_hours = values[-4 * 360 :]
    under_load = last_four_hours[:, SIGNALS.index("DV_eletric")].mean() / SCALE
    motor_on = (last_four_hours[:, SIGNALS.index("Motor_current")] >= 2 * SCALE).mean()
    assert feature(result, "under_load")[-1] == pytest.approx(under_load, abs=1e-12)
    assert feature(result, "motor_on")[-1] == pytest.approx(motor_on, abs=1e-12)
    tp3 = last_four_hours[:, SIGNALS.index("TP3")].mean() / SCALE
    assert feature(result, "TP3")[-1] == pytest.approx(tp3, abs=1e-12)


def test_the_order_of_readings_changes_nothing_at_all() -> None:
    seconds, values = readings(hours=6)
    shuffled = np.random.default_rng(1).permutation(len(seconds))
    clean = window_features(minute_sums(seconds, values))
    mixed = window_features(minute_sums(seconds[shuffled], values[shuffled]))
    assert np.array_equal(clean, mixed, equal_nan=True)  # equal to the last bit


def test_later_readings_never_change_an_earlier_minute() -> None:
    seconds, values = readings(hours=8)
    half = len(seconds) // 2
    early = window_features(minute_sums(seconds[:half], values[:half]))
    full = window_features(minute_sums(seconds, values))
    assert np.array_equal(early, full[: len(early)], equal_nan=True)


def test_the_live_service_can_start_from_only_the_last_window() -> None:
    seconds, values = readings(hours=10)
    minutes = minute_sums(seconds, values)
    recent = minutes.since(int(minutes.minute[-1]) - WINDOW_MINUTES + 1)
    assert np.array_equal(window_features(recent)[-1], window_features(minutes)[-1])


def test_a_window_with_under_half_its_readings_is_not_judged() -> None:
    seconds, values = readings(hours=3)
    result = window_features(minute_sums(seconds, values))
    judged = ~np.isnan(result).any(axis=1)
    assert not judged[: 2 * 60 - 1].any()  # under two of the four hours
    assert judged[2 * 60 - 1 :].all()


def test_the_window_is_measured_in_time_not_in_rows() -> None:
    """After a day of silence, yesterday's readings are not "the last four hours"."""
    seconds, values = readings(hours=4)
    after = seconds + 86_400
    result = window_features(
        minute_sums(np.concatenate([seconds, after]), np.concatenate([values, values]))
    )
    assert np.isnan(result[240]).all()
    assert np.array_equal(result[-1], result[239])


def test_no_readings_give_no_minutes() -> None:
    empty = minute_sums(np.empty(0, np.int64), np.empty((0, len(SIGNALS)), np.int64))
    assert window_features(empty).shape == (0, len(FEATURES))
