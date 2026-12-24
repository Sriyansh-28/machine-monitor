"""Cut the three days around each failure out of the dataset, for the demo to replay.

    uv run python -m training.demo

Writes data/demo/, which stays out of git. The Docker image makes its own copy while it is built.
"""

import argparse
import gzip
import json
from pathlib import Path

import numpy as np

from machine_monitor.features import WINDOW_MINUTES
from machine_monitor.signals import SCALE, SIGNALS
from training.dataset import load
from training.failures import FAILURES
from training.score import ROOT, WARNING_MINUTES, show, to_minute

DAYS = 3
# The warning window, and before it enough readings to fill the first four-hour average.
LEAD_MINUTES = WARNING_MINUTES + WINDOW_MINUTES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "demo")
    folder = parser.parse_args().out
    folder.mkdir(parents=True, exist_ok=True)
    data = load()
    for failure in FAILURES:
        first = to_minute(failure.start) - LEAD_MINUTES
        part = data.between(show(first), show(first + DAYS * 24 * 60))
        content = {
            "failure": failure.number,
            "reported_start": failure.start.replace(" ", "T") + ":00Z",
            "reported_end": failure.end.replace(" ", "T") + ":00Z",
            "scale": SCALE,
            "signals": SIGNALS,
            "first": int(part.seconds[0]),
            # Seconds since the reading before, which compresses far better than full times.
            "steps": np.diff(part.seconds, prepend=part.seconds[0]).tolist(),
            "values": part.values.T.tolist(),
        }
        path = folder / f"failure-{failure.number}.json.gz"
        body = json.dumps(content, separators=(",", ":")).encode()
        path.write_bytes(gzip.compress(body, compresslevel=9, mtime=0))
        print(f"{path.name}: {len(part):,} readings, {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
