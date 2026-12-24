"""Turn readings into the numbers that get scored.

Training and the live service both call these two functions, and there is no other copy. Every
step uses only the readings up to the end of the minute it describes, and only whole-number sums,
so the result is the same to the last bit whatever order the readings arrived in.
"""

from dataclasses import dataclass

import numpy as np

from machine_monitor.signals import SCALE, SECONDS_PER_READING, SIGNALS

WINDOW_MINUTES = 4 * 60
# Judge a window only if at least half of the readings we expect are there.
MIN_READINGS = WINDOW_MINUTES * 60 // SECONDS_PER_READING // 2
# Halfway between "off" (about 0 A) and "idling" (about 4 A) on the dataset page.
MOTOR_ON_AMPS = 2

# What is added up for each minute, and the features made from those sums.
SUMMED = (*SIGNALS, "motor_on")
FEATURE_SOURCES = {  # feature: the sum it comes from
    "under_load": "DV_eletric",
    "motor_on": "motor_on",
    "TP2": "TP2",
    "TP3": "TP3",
    "H1": "H1",
    "DV_pressure": "DV_pressure",
    "Oil_temperature": "Oil_temperature",
    "Motor_current": "Motor_current",
}
FEATURES = tuple(FEATURE_SOURCES)
_COLUMNS = [SUMMED.index(source) for source in FEATURE_SOURCES.values()]


@dataclass(frozen=True)
class MinuteSums:
    """One row per minute that has readings, in time order."""

    minute: np.ndarray  # minutes since 1970
    count: np.ndarray  # readings in that minute
    sums: np.ndarray  # one column per name in SUMMED, in steps of 1/SCALE

    def since(self, minute: int) -> "MinuteSums":
        first = np.searchsorted(self.minute, minute)
        return MinuteSums(self.minute[first:], self.count[first:], self.sums[first:])


def minute_sums(seconds: np.ndarray, values: np.ndarray) -> MinuteSums:
    """Add up the readings of each minute. The readings can be in any order, without repeats."""
    if not len(seconds):
        none = np.empty(0, np.int64)
        return MinuteSums(none, none, np.empty((0, len(SUMMED)), np.int64))
    order = np.argsort(seconds, kind="stable")
    minute = seconds[order] // 60
    values = values[order].astype(np.int64)
    motor_on = (values[:, SIGNALS.index("Motor_current")] >= MOTOR_ON_AMPS * SCALE) * SCALE
    starts = np.flatnonzero(np.diff(minute, prepend=minute[0] - 1))
    return MinuteSums(
        minute=minute[starts],
        count=np.diff(starts, append=len(minute)),
        sums=np.add.reduceat(np.column_stack([values, motor_on]), starts, axis=0),
    )


def window_features(minutes: MinuteSums) -> np.ndarray:
    """One row per minute and one column per feature: averages over the last four hours.

    A row is NaN if fewer than half of the expected readings are there: not enough data to say.
    """
    first = np.searchsorted(minutes.minute, minutes.minute - WINDOW_MINUTES + 1)
    after = np.arange(1, len(minutes.minute) + 1)
    # Running totals make each window one subtraction. With whole numbers that is exact.
    counts = np.concatenate([[0], np.cumsum(minutes.count)])
    totals = np.vstack(
        [np.zeros((1, len(_COLUMNS)), np.int64), minutes.sums[:, _COLUMNS].cumsum(0)]
    )
    count = counts[after] - counts[first]
    result = (totals[after] - totals[first]) / (count[:, None] * SCALE)
    result[count < MIN_READINGS] = np.nan
    return result
