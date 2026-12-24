"""MetroPT-3 as compact arrays: one row per reading, in the order of the file."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from machine_monitor.signals import ANALOG, SCALE, SIGNALS
from training.download import CSV_SHA256, TARGET

# Named after the checksum of the file it was made from, so it can't go stale.
CACHE = TARGET.with_name(f"metropt3-{CSV_SHA256[:12]}.npz")


@dataclass(frozen=True)
class Readings:
    seconds: np.ndarray  # int64: the time on the reading, in seconds since 1970
    values: np.ndarray  # int32: one column per signal, in steps of 1/SCALE of its unit

    def __len__(self) -> int:
        return len(self.seconds)

    def between(self, start: str, end: str) -> "Readings":
        """Readings from start up to, but not including, end. Assumes they are in time order."""
        first, last = np.searchsorted(self.seconds, [to_seconds(start), to_seconds(end)])
        return Readings(self.seconds[first:last], self.values[first:last])

    def signal(self, name: str) -> np.ndarray:
        """One signal in its real unit."""
        return self.values[:, SIGNALS.index(name)] / SCALE

    def as_json(self) -> list[dict[str, Any]]:
        """The readings as a device sends them. The file names no time zone, so we call it UTC."""
        moments = np.datetime_as_string(self.seconds.astype("datetime64[s]"), timezone="UTC")
        rows = [
            [value / SCALE for value in row[: len(ANALOG)]]
            + [value // SCALE for value in row[len(ANALOG) :]]
            for row in self.values.tolist()
        ]
        return [
            {"ts": moment, **dict(zip(SIGNALS, row, strict=True))}
            for moment, row in zip(moments.tolist(), rows, strict=True)
        ]


def to_seconds(moment: str) -> int:
    return int(np.datetime64(moment, "s").astype(np.int64))


def read_csv(path: Path) -> Readings:
    """Read in chunks and shrink each one, to stay small on a laptop with 8 GB."""
    seconds, values = [], []
    for chunk in pd.read_csv(path, usecols=["timestamp", *SIGNALS], chunksize=250_000):
        moments = pd.to_datetime(chunk["timestamp"], format="%Y-%m-%d %H:%M:%S")
        seconds.append(moments.to_numpy().astype("datetime64[s]").astype(np.int64))
        exact = chunk[list(SIGNALS)].to_numpy() * SCALE
        whole = np.rint(exact)
        if np.abs(exact - whole).max() > 1e-6:
            raise ValueError(
                "A value has more than four decimals, so whole numbers would lose some"
            )
        values.append(whole.astype(np.int32))
    return Readings(np.concatenate(seconds), np.concatenate(values))


def load() -> Readings:
    if not CACHE.exists():
        if not TARGET.exists():
            raise SystemExit("The dataset is missing. Run: uv run python -m training.download")
        readings = read_csv(TARGET)
        np.savez(CACHE, seconds=readings.seconds, values=readings.values)
    with np.load(CACHE) as saved:
        return Readings(saved["seconds"], saved["values"])
