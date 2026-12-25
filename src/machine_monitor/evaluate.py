"""Score the minutes that a batch of readings changed.

The features come from features.py, the same functions that training uses. A late reading changes
every minute whose four-hour window contains it, so all of those are worked out again.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import numpy as np
from sqlalchemy import BigInteger, Connection, cast, func, select

from machine_monitor.database import minutes
from machine_monitor.detector import Detector
from machine_monitor.features import FEATURES, WINDOW_MINUTES, MinuteSums, window_features

NOT_JUDGED = [np.nan] * len(FEATURES)


@cache
def shipped_detector() -> Detector:
    """The winner of training/score.py."""
    return Detector.load(Path(__file__).with_name("detector.json"))


@dataclass(frozen=True)
class Span:
    """Minutes since 1970, both ends included."""

    first: int
    last: int


def to_minute(moment: datetime) -> int:
    return int(moment.timestamp()) // 60


def to_moment(minute: int) -> datetime:
    return datetime.fromtimestamp(minute * 60, UTC)


def affected(changed: Span, newest_before: int | None, newest: int) -> Span:
    """Which minutes need a new score. The newest minute may not be over yet, so it has to wait."""
    # What was the newest minute before this batch was waiting for its score. Now it may be over.
    first = changed.first if newest_before is None else min(changed.first, newest_before)
    last = changed.last if newest_before is None else max(changed.last, newest_before)
    return Span(first, min(last + WINDOW_MINUTES - 1, newest - 1))


def score_minutes(conn: Connection, detector: Detector, device_id: int, span: Span) -> None:
    if span.last < span.first:
        return
    query = (
        select(
            cast(func.extract("epoch", minutes.c.minute), BigInteger) / 60,
            minutes.c.count,
            minutes.c.sums,
            minutes.c.features,
            minutes.c.score,
        )
        .where(
            minutes.c.device_id == device_id,
            minutes.c.minute.between(
                to_moment(span.first - WINDOW_MINUTES + 1), to_moment(span.last)
            ),
        )
        .order_by(minutes.c.minute)
    )
    rows = [tuple(row) for row in conn.execute(query)]
    minute = np.array([int(row[0]) for row in rows], dtype=np.int64)
    counts = np.array([row[1] for row in rows], dtype=np.int64)
    sums = np.array([row[2] for row in rows], dtype=np.int64)
    features = window_features(MinuteSums(minute, counts, sums))
    scores = detector.score(features)

    stored = np.array([row[3] or NOT_JUDGED for row in rows])
    differs = (minute >= span.first) & ~np.all(
        (features == stored) | (np.isnan(features) & np.isnan(stored)), axis=1
    )
    changes = [
        {
            "features": None if np.isnan(scores[i]) else features[i].tolist(),
            "score": None if np.isnan(scores[i]) else float(scores[i]),
            "at": to_moment(int(minute[i])),
        }
        for i in np.flatnonzero(differs)
    ]
    if changes:
        conn.exec_driver_sql(
            """
            UPDATE minutes SET features = %(features)s::float8[], score = %(score)s
            WHERE device_id = %(device_id)s AND minute = %(at)s
            """,
            [change | {"device_id": device_id} for change in changes],
        )
