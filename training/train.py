"""Learn what normal looks like and set the alert thresholds. See docs/definitions.md.

    uv run python -m training.train

Uses readings from before 16 April 2020 only. Writes models/rule.json and models/model.json.
"""

from pathlib import Path

import numpy as np
from sklearn.covariance import LedoitWolf

from machine_monitor.alerting import Limits, find_episodes
from machine_monitor.detector import Detector
from machine_monitor.features import FEATURES, minute_sums, window_features
from training.dataset import Readings, load, to_seconds

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"

TRAIN_FROM, THRESHOLD_FROM, SCORE_FROM = "2020-02-01", "2020-03-01", "2020-04-16"
MAX_ALERTS_PER_WEEK = 1
MINUTES_PER_WEEK = 7 * 24 * 60
CANDIDATES = 1001


def build_features(data: Readings) -> tuple[np.ndarray, np.ndarray]:
    """The minutes and their features, from the same two functions the live service calls."""
    minutes = minute_sums(data.seconds, data.values)
    return minutes.minute, window_features(minutes)


def pick_limits(minutes: np.ndarray, scores: np.ndarray) -> tuple[float, Limits]:
    """The lowest threshold that keeps to the budget, and still does at every higher one."""
    normal = float(np.nanmedian(scores))
    weeks = np.sum(~np.isnan(scores)) / MINUTES_PER_WEEK
    best = None
    for candidate in np.linspace(normal, np.nanmax(scores), CANDIDATES)[::-1]:
        limits = Limits(float(candidate), (float(candidate) + normal) / 2)
        if len(find_episodes(minutes, scores, limits)) > MAX_ALERTS_PER_WEEK * weeks:
            break
        best = limits
    if best is None:
        raise ValueError("Even the highest threshold gives too many alerts")
    return normal, best


def build(kind: str, february: np.ndarray, minutes: np.ndarray, features: np.ndarray) -> Detector:
    mean, spread = february.mean(axis=0), february.std(axis=0)
    precision = LedoitWolf().fit((february - mean) / spread).precision_ if kind == "model" else []
    parts = {
        "kind": kind,
        "mean": np.round(mean, 9).tolist(),
        "spread": np.round(spread, 9).tolist(),
        "precision": np.round(precision, 4).tolist(),
    }
    draft = Detector(**parts, normal_score=0, limits=Limits(0, 0))
    normal, limits = pick_limits(minutes, draft.score(features))
    limits = Limits(round(limits.open_above, 6), round(limits.close_below, 6))
    return Detector(**parts, normal_score=round(normal, 6), limits=limits)


def main() -> None:
    data = load().between(TRAIN_FROM, SCORE_FROM)
    minutes, features = build_features(data)
    split = np.searchsorted(minutes, to_seconds(THRESHOLD_FROM) // 60)
    february = features[:split]
    february = february[~np.isnan(february).any(axis=1)]
    print(f"Learning from {len(february):,} minutes of February, {len(FEATURES)} features")
    for kind in ("rule", "model"):
        detector = build(kind, february, minutes[split:], features[split:])
        detector.save(MODELS / f"{kind}.json")
        print(
            f"{detector.version}: normal {detector.normal_score:.3f}, "
            f"opens above {detector.limits.open_above:.3f}, "
            f"closes below {detector.limits.close_below:.3f}"
        )


if __name__ == "__main__":
    main()
