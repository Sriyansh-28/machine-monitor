import json
from pathlib import Path

import numpy as np
import pytest

from machine_monitor.alerting import Limits, find_episodes
from machine_monitor.detector import Detector
from machine_monitor.features import FEATURES
from training.train import build, pick_limits

N = len(FEATURES)
NORMAL = np.linspace(1, 2, N)


def february(rows: int = 2000) -> np.ndarray:
    return NORMAL + np.random.default_rng(0).normal(0, 0.1, size=(rows, N))


@pytest.fixture(scope="module")
def model() -> Detector:
    data = february()
    return build("model", data, np.arange(len(data)), data)


def test_the_further_from_normal_the_higher_the_score(model: Detector) -> None:
    rows = np.array([NORMAL, NORMAL + 0.2, NORMAL + 0.5])
    scores = model.score(rows)
    assert scores[0] < scores[1] < scores[2]


def test_the_score_of_a_minute_does_not_depend_on_its_neighbours(model: Detector) -> None:
    rows = february(500)
    alone = np.concatenate([model.score(row[None, :]) for row in rows])
    assert np.array_equal(model.score(rows), alone)


def test_the_main_reason_is_the_signal_that_moved(model: Detector) -> None:
    row = NORMAL.copy()
    row[FEATURES.index("DV_pressure")] += 5
    reasons = model.reasons(row)
    assert reasons[0].signal == "DV_pressure"
    assert reasons[0].share > 0.9
    assert reasons[0].value - reasons[0].normal == pytest.approx(5, abs=0.02)


def test_not_enough_data_gives_no_score(model: Detector) -> None:
    assert np.isnan(model.score(np.full((1, N), np.nan)))[0]


def test_saving_and_loading_gives_the_same_detector(model: Detector, tmp_path: Path) -> None:
    model.save(tmp_path / "model.json")
    assert Detector.load(tmp_path / "model.json") == model


def test_a_hand_edited_file_is_refused(model: Detector, tmp_path: Path) -> None:
    path = tmp_path / "model.json"
    model.save(path)
    content = json.loads(path.read_text())
    content["limits"]["open_above"] *= 2
    path.write_text(json.dumps(content))
    with pytest.raises(ValueError, match="edited"):
        Detector.load(path)


def test_the_threshold_is_the_lowest_that_keeps_to_the_budget() -> None:
    """Two weeks with bumps of height 0.3, 0.5, 0.7 and 0.9. Two alerts are allowed."""
    scores = np.full(2 * 7 * 24 * 60, 0.1)
    for number, height in enumerate((0.3, 0.5, 0.7, 0.9)):
        scores[1000 * (number + 1) :][:30] = height
    minutes = np.arange(len(scores))
    normal, limits = pick_limits(minutes, scores)
    assert normal == pytest.approx(0.1)
    assert limits.open_above == pytest.approx(0.5, abs=0.001)
    assert limits.close_below == pytest.approx((0.5 + 0.1) / 2, abs=0.001)
    assert len(find_episodes(minutes, scores, limits)) == 2
    lower = Limits(limits.open_above - 0.002, limits.close_below)
    assert len(find_episodes(minutes, scores, lower)) == 3
