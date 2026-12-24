"""Alerts in the database: open, acknowledged, resolved, and who changed what and when.

Two things are kept apart. When the trouble began and ended comes from the readings alone, and
late readings can correct it. The status is what people and the system did about it, and every
change is written to the history.
"""

from datetime import datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import Connection, Row, insert, select, update

from machine_monitor.alerting import Episode
from machine_monitor.clock import to_minute, to_moment
from machine_monitor.database import alert_events, alerts, devices, minutes
from machine_monitor.detector import Detector
from machine_monitor.features import FEATURES, WINDOW_MINUTES

SYSTEM = "system"
# After a repair the four-hour average still remembers the fault. If the score is still bad when
# that memory has gone, the repair did not work.
REOPEN_AFTER = timedelta(minutes=WINDOW_MINUTES)


class NotAllowed(Exception):
    """This change makes no sense for an alert in its current state."""


def log(conn: Connection, alert_id: int, action: str, note: str = "", actor: str = SYSTEM) -> None:
    conn.execute(
        insert(alert_events).values(alert_id=alert_id, actor=actor, action=action, note=note)
    )


def change(conn: Connection, alert_id: int, **values: Any) -> None:
    conn.execute(update(alerts).where(alerts.c.id == alert_id).values(**values))


def explain(
    conn: Connection, detector: Detector, device_id: int, opened_at: datetime
) -> dict[str, Any]:
    """The values that triggered an alert, and the signals that contributed most."""
    row = conn.execute(
        select(minutes.c.score, minutes.c.features).where(
            minutes.c.device_id == device_id,
            minutes.c.minute == to_moment(to_minute(opened_at) - 1),
        )
    ).one()
    return {
        "score": row.score,
        "opens_above": detector.limits.open_above,
        "closes_below": detector.limits.close_below,
        "values": dict(zip(FEATURES, row.features, strict=True)),
        "reasons": [vars(reason) for reason in detector.reasons(np.array(row.features))],
    }


def overlap(alert: Row[Any], episode: Episode) -> bool:
    opened, ended = to_minute(alert.opened_at), alert.ended_at and to_minute(alert.ended_at)
    return (ended is None or episode.opened_at <= ended) and (
        episode.closed_at is None or opened <= episode.closed_at
    )


def reconcile(
    conn: Connection, detector: Detector, device_id: int, since: int, episodes: list[Episode]
) -> None:
    """Make the alerts that opened at or after a minute match what the readings now say."""
    current = list(
        conn.execute(
            select(alerts)
            .where(
                alerts.c.device_id == device_id,
                alerts.c.cause == "failing",
                alerts.c.opened_at >= to_moment(since),
                ~alerts.c.withdrawn,
            )
            .order_by(alerts.c.opened_at)
        )
    )
    pairs: list[tuple[Episode, Row[Any] | None]] = []
    for episode in episodes:
        match = next((alert for alert in current if overlap(alert, episode)), None)
        if match is not None:
            current.remove(match)
        pairs.append((episode, match))
    # First the ones that go away, because only one alert per cause may be unresolved.
    for alert in current:
        withdraw(conn, alert)
    for episode, match in pairs:
        if match is None:
            record(conn, detector, device_id, episode)
        else:
            correct(conn, detector, match, episode)


def record(conn: Connection, detector: Detector, device_id: int, episode: Episode) -> None:
    opened_at = to_moment(episode.opened_at)
    ended_at = None if episode.closed_at is None else to_moment(episode.closed_at)
    details = explain(conn, detector, device_id, opened_at)
    alert_id = conn.execute(
        insert(alerts)
        .values(
            device_id=device_id,
            cause="failing",
            opened_at=opened_at,
            ended_at=ended_at,
            status="resolved" if ended_at else "open",
            resolved_at=ended_at,
            detector=detector.version,
            details=details,
        )
        .returning(alerts.c.id)
    ).scalar_one()
    log(conn, alert_id, "opened")
    if ended_at:
        log(conn, alert_id, "resolved", "It was already over when these readings arrived")


def withdraw(conn: Connection, alert: Row[Any]) -> None:
    resolved_at = alert.resolved_at or alert.ended_at or alert.opened_at
    change(conn, alert.id, withdrawn=True, status="resolved", resolved_at=resolved_at)
    log(conn, alert.id, "withdrawn", "With the late readings included, it should not have opened")


def correct(conn: Connection, detector: Detector, alert: Row[Any], episode: Episode) -> None:
    opened_at = to_moment(episode.opened_at)
    ended_at = None if episode.closed_at is None else to_moment(episode.closed_at)
    # Late readings can change the numbers it opened with, even if the time stays the same.
    details = explain(conn, detector, alert.device_id, opened_at)
    if details != alert.details:
        change(conn, alert.id, details=details, detector=detector.version)
    if opened_at != alert.opened_at:
        change(conn, alert.id, opened_at=opened_at)
        log(
            conn,
            alert.id,
            "corrected",
            f"Late readings moved the start from {alert.opened_at:%Y-%m-%d %H:%M}",
        )
    if ended_at == alert.ended_at:
        return
    change(conn, alert.id, ended_at=ended_at)
    # Did the system resolve it, because the trouble had ended? Then that has to follow.
    resolved_by_system = alert.status == "resolved" and alert.resolved_at == alert.ended_at
    if ended_at and (alert.status != "resolved" or resolved_by_system):
        change(conn, alert.id, status="resolved", resolved_at=ended_at)
        if alert.status != "resolved":
            log(conn, alert.id, "resolved", "The score is back below the closing threshold")
    elif ended_at is None and resolved_by_system:
        change(conn, alert.id, status="open", resolved_at=None)
        log(conn, alert.id, "reopened", "Late readings show that it had not ended")


def reopen_if_still_bad(conn: Connection, device_id: int, newest: datetime) -> None:
    """Someone resolved it, but the machine never recovered."""
    query = select(alerts.c.id).where(
        alerts.c.device_id == device_id,
        alerts.c.cause == "failing",
        alerts.c.status == "resolved",
        alerts.c.ended_at.is_(None),
        ~alerts.c.withdrawn,
        alerts.c.resolved_at <= newest - REOPEN_AFTER,
    )
    for alert_id in conn.execute(query).scalars().all():
        change(conn, alert_id, status="open", resolved_at=None)
        log(conn, alert_id, "reopened", "Four hours after it was resolved, it has not recovered")


def act(conn: Connection, alert_id: int, action: str, actor: str, note: str) -> None:
    """A person acknowledges or resolves an alert."""
    # The same lock that storing readings takes, so a click and a batch can't undo each other.
    device_time = conn.execute(
        select(devices.c.last_reading_at)
        .join(alerts, alerts.c.device_id == devices.c.id)
        .where(alerts.c.id == alert_id)
        .with_for_update(of=devices)
    ).scalar_one()
    alert = conn.execute(select(alerts).where(alerts.c.id == alert_id)).one()
    if alert.status == "resolved":
        raise NotAllowed("This alert is already resolved")
    if action == "acknowledge":
        if alert.status == "acknowledged":
            raise NotAllowed("This alert is already acknowledged")
        change(conn, alert_id, status="acknowledged")
        log(conn, alert_id, "acknowledged", note, actor)
        return
    change(conn, alert_id, status="resolved", resolved_at=device_time or alert.opened_at)
    log(conn, alert_id, "resolved", note, actor)
