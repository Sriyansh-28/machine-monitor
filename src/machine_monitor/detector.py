"""Score the features. There are two detectors, stored as plain JSON: a rule and a model.

JSON instead of a pickle means that loading a detector can't run code, a person can read it, and
the server doesn't need scikit-learn.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import numpy as np

from machine_monitor.alerting import Limits
from machine_monitor.features import FEATURES


@dataclass(frozen=True)
class Reason:
    signal: str
    value: float
    normal: float  # the February average
    share: float  # how much of the score comes from this signal, from 0 to 1


@dataclass(frozen=True)
class Detector:
    kind: Literal["rule", "model"]
    mean: list[float]  # February's average and spread of each feature
    spread: list[float]
    precision: list[list[float]]  # inverse covariance of the scaled features. Empty for the rule
    normal_score: float  # the median score in the threshold period
    limits: Limits

    @property
    def version(self) -> str:
        """The same content always has the same version, and different content never does."""
        content = json.dumps(asdict(self), sort_keys=True)
        return f"{self.kind}-{hashlib.sha256(content.encode()).hexdigest()[:8]}"

    def score(self, features: np.ndarray) -> np.ndarray:
        """One score per row. Higher is worse, and NaN means not enough data."""
        if self.kind == "rule":
            return features[:, FEATURES.index("under_load")]
        # Rounded so that the last bits can't depend on how many rows are scored at once.
        return np.round(np.sqrt(self._parts(features).sum(axis=1)), 9)

    def reasons(self, features: np.ndarray, top: int = 3) -> list[Reason]:
        """The signals that contributed most to one minute's score, biggest first."""
        if self.kind == "rule":
            parts = np.array([float(name == "under_load") for name in FEATURES])
        else:
            parts = self._parts(features[None, :])[0]
        # With linked signals a part can be negative: it makes the others less surprising.
        shares = np.maximum(parts, 0) / np.maximum(parts, 0).sum()
        # Ties, such as everything the rule ignores, go by distance from February's normal.
        distance = np.abs((features - self.mean) / self.spread)
        order = np.lexsort((-distance, -shares))[:top]
        return [
            Reason(FEATURES[i], float(features[i]), self.mean[i], float(shares[i])) for i in order
        ]

    def _parts(self, features: np.ndarray) -> np.ndarray:
        """What each feature adds to the squared distance from February."""
        scaled = (features - self.mean) / self.spread
        return scaled * (scaled @ np.array(self.precision))

    def save(self, path: Path) -> None:
        content = {"version": self.version, "features": FEATURES, **asdict(self)}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8", newline="\n")

    @classmethod
    def load(cls, path: Path) -> "Detector":
        content = json.loads(path.read_text(encoding="utf-8"))
        version, features = content.pop("version"), content.pop("features")
        if tuple(features) != FEATURES:
            raise ValueError(f"{path.name} was made for other features. Train it again")
        detector = cls(**{**content, "limits": Limits(**content["limits"])})
        if detector.version != version:
            raise ValueError(f"{path.name} was edited after training. Train it again")
        return detector
