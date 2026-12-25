"""Score the minutes that a batch of readings changed, and update the alerts.

The features come from features.py, the same functions that training uses. A late reading changes
every minute whose four-hour window contains it, so all of those are worked out again.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import BigInteger, Connection, cast, func, select

from machine_monitor.alert_book import reconcile, reopen_if_still_bad
from machine_monitor.alerting import State, follow, to_episodes
from machine_monitor.clock import to_moment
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


def affected(changed: Span, newest_before: int | None, newest: int) -> Span:
    """Which minutes need a new score. The newest minute may not be over yet, so it has to wait."""
    # What was the newest minute before this batch was waiting for its score. Now it may be over.
    first = changed.first if newest_before is None else min(changed.first, newest_before)
    last = changed.last if newest_before is None else max(changed.last, newest_before)
    return Span(first, min(last + WINDOW_MINUTES - 1, newest - 1))


def evaluate(conn: Connection, detector: Detector, device_id: int, span: Span, newest: int) -> None:
    """Bring the scores in the span up to date, then the alerts from its start until now."""
    scored = rescore(conn, detector, device_id, span) if span.first <= span.last else {}
    before, after = refollow(conn, detector, device_id, span.first, newest, scored)
    since = span.first + 1 if before.alert_since is None else before.alert_since
    reconcile(conn, detector, device_id, since, to_episodes(after, before))
    reopen_if_still_bad(conn, device_id, to_moment(newest))


def epoch_minute(column: Any) -> Any:
    return cast(func.extract("epoch", column) / 60, BigInteger)


def rescore(
    conn: Connection, detector: Detector, device_id: int, span: Span
) -> dict[int, dict[str, Any]]:
    """The minutes in the span whose features are no longer right, with the new values."""
    first = to_moment(span.first - WINDOW_MINUTES + 1)
    rows = conn.execute(
        select(epoch_minute(minutes.c.minute), minutes.c.count, minutes.c.sums, minutes.c.features)
        .where(
            minutes.c.device_id == device_id,
            minutes.c.minute.between(first, to_moment(span.last)),
        )
        .order_by(minutes.c.minute)
    ).all()
    minute = np.array([row[0] for row in rows], dtype=np.int64)
    counts = np.array([row[1] for row in rows], dtype=np.int64)
    sums = np.array([row[2] for row in rows], dtype=np.int64)
    features = window_features(MinuteSums(minute, counts, sums))
    scores = detector.score(features)
    stored = np.array([row[3] or NOT_JUDGED for row in rows])
    same = np.all((features == stored) | (np.isnan(features) & np.isnan(stored)), axis=1)
    return {
        int(minute[i]): {
            "features": None if np.isnan(scores[i]) else features[i].tolist(),
            "score": None if np.isnan(scores[i]) else float(scores[i]),
        }
        for i in np.flatnonzero((minute >= span.first) & ~same)
    }


def refollow(
    conn: Connection,
    detector: Detector,
    device_id: int,
    first: int,
    newest: int,
    scored: dict[int, dict[str, Any]],
) -> tuple[State, list[State]]:
    """Run the alert logic again from the first changed minute, and save what is different.

    Returns the state before that minute and the states from there on.
    """
    minute, since = epoch_minute(minutes.c.minute), epoch_minute(minutes.c.alert_since)
    query = select(minute, minutes.c.score, minutes.c.bad_in_a_row, since).where(
        minutes.c.device_id == device_id
    )
    earlier = query.where(minutes.c.minute < to_moment(first)).order_by(minutes.c.minute.desc())
    row = conn.execute(earlier.limit(1)).first()
    before = State(row[0], row[2], row[3]) if row else State(-1, 0, None)

    # The newest minute may not be over yet, so it is left out.
    later = minutes.c.minute >= to_moment(first), minutes.c.minute < to_moment(newest)
    rows = conn.execute(query.where(*later).order_by(minutes.c.minute)).all()
    clock = np.array([row[0] for row in rows], dtype=np.int64)
    scores = [scored[row[0]]["score"] if row[0] in scored else row[1] for row in rows]
    states = follow(clock, np.array(scores, dtype=float), detector.limits, before)

    changes = []
    for row, state in zip(rows, states, strict=True):
        if row[0] in scored or (row[2], row[3]) != (state.bad_in_a_row, state.alert_since):
            changes.append(
                {
                    "device_id": device_id,
                    "at": to_moment(state.minute),
                    "rescored": state.minute in scored,
                    "bad": state.bad_in_a_row,
                    "since": state.alert_since and to_moment(state.alert_since),
                    **scored.get(state.minute, {"features": None, "score": None}),
                }
            )
    if changes:
        conn.exec_driver_sql(SAVE, changes)
    return before, states


SAVE = """
    UPDATE minutes SET
        features = CASE WHEN %(rescored)s THEN %(features)s::float8[] ELSE features END,
        score = CASE WHEN %(rescored)s THEN %(score)s::float8 ELSE score END,
        bad_in_a_row = %(bad)s,
        alert_since = %(since)s
    WHERE device_id = %(device_id)s AND minute = %(at)s
"""
