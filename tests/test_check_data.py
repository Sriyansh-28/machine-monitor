import numpy as np

from training.check_data import moment, runs
from training.dataset import to_seconds


def test_moment_is_the_reverse_of_to_seconds() -> None:
    assert moment(to_seconds("2020-04-18 00:23")) == "2020-04-18 00:23"


def test_runs_are_broken_by_a_change_and_by_a_gap() -> None:
    seconds = np.array([0, 10, 20, 30, 40, 500, 510])
    active = np.array([True, True, False, True, True, True, True])
    assert runs(active, seconds).tolist() == [[0, 1], [3, 4], [5, 6]]


def test_no_readings_have_no_runs() -> None:
    assert len(runs(np.array([], dtype=bool), np.array([], dtype=np.int64))) == 0
