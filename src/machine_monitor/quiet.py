"""Alert when a device stops sending. No data is not the same as healthy."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, Engine, Exists, exists, func, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from machine_monitor.alert_book import change, log
from machine_monitor.database import alerts, devices
from machine_monitor.demo import delete_expired

CHECK_EVERY_SECONDS = 60
logger = logging.getLogger(__name__)
HEARD = func.coalesce(devices.c.last_seen_at, devices.c.created_at)


def silence_is_reported() -> Exists:
    """The device has a quiet alert from after it was last heard. For use in a query on devices."""
    return exists().where(
        alerts.c.device_id == devices.c.id, alerts.c.cause == "quiet", alerts.c.opened_at >= HEARD
    )


def open_quiet_alerts(
    conn: Connection, now: datetime, listening_since: datetime, quiet_after: timedelta
) -> int:
    """Open an alert for each silent device that doesn't have one. Returns how many it opened.

    Silence only counts while we were listening. The free server sleeps, and devices can't be
    blamed for that.
    """
    silent = select(
        devices.c.id,
        literal("quiet"),
        literal(now),
        func.jsonb_build_object("last_heard_from", HEARD),
    ).where(
        func.greatest(HEARD, listening_since) < now - quiet_after,
        ~silence_is_reported(),
        devices.c.expires_at.is_(None),  # a demo ends when the visitor closes the page
    )
    query = insert(alerts).from_select(["device_id", "cause", "opened_at", "details"], silent)
    # The database allows one unresolved alert per device and cause, so a second is ignored.
    opened = conn.execute(query.on_conflict_do_nothing().returning(alerts.c.id)).scalars().all()
    for alert_id in opened:
        log(conn, alert_id, "opened")
    return len(opened)


def someone_to_listen_for(conn: Connection) -> bool:
    """Is there a real device whose silence would be news?"""
    real = devices.c.expires_at.is_(None)
    query = select(exists().where(real, ~silence_is_reported()))
    return conn.execute(query).scalar_one()


def end_silence(conn: Connection, device_id: int, now: datetime) -> None:
    quiet = (
        alerts.c.device_id == device_id,
        alerts.c.cause == "quiet",
        alerts.c.ended_at.is_(None),
    )
    for alert in conn.execute(select(alerts.c.id, alerts.c.status).where(*quiet)).all():
        change(conn, alert.id, ended_at=now)
        if alert.status != "resolved":
            change(conn, alert.id, status="resolved", resolved_at=now)
            log(conn, alert.id, "resolved", "The device is sending again")


async def watch_for_silence(engine: Engine, quiet_after: timedelta, request: asyncio.Event) -> None:
    """Check once a minute, but only while there is something to find.

    The free host and the free database sleep only when nothing talks to them, and neither is free
    for a whole month of being awake. So with nobody to listen for and no visitors, close the
    connections and wait for the next request.
    """
    listening_since = datetime.now(UTC)

    def check() -> bool:
        with engine.begin() as conn:
            delete_expired(conn, datetime.now(UTC))
            open_quiet_alerts(conn, datetime.now(UTC), listening_since, quiet_after)
            return someone_to_listen_for(conn)

    while True:
        request.clear()
        await asyncio.sleep(CHECK_EVERY_SECONDS)
        try:
            keep_going = await asyncio.to_thread(check)
        except SQLAlchemyError:
            logger.exception("Could not check for silent devices. Trying again in a minute")
            continue
        if not keep_going and not request.is_set():
            await asyncio.to_thread(engine.dispose)
            await request.wait()
            listening_since = datetime.now(UTC)
