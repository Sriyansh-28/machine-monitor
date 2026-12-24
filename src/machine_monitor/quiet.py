"""Alert when a device stops sending. No data is not the same as healthy."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, Engine, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from machine_monitor.database import alerts, devices

CHECK_EVERY_SECONDS = 60
log = logging.getLogger(__name__)


def open_quiet_alerts(
    conn: Connection, now: datetime, listening_since: datetime, quiet_after: timedelta
) -> int:
    """Open an alert for each silent device that doesn't have one. Returns how many it opened.

    Silence only counts while we were listening. The free server sleeps, and devices can't be
    blamed for that.
    """
    heard = func.coalesce(devices.c.last_seen_at, devices.c.created_at)
    silent = select(
        devices.c.id,
        literal("quiet"),
        literal(now),
        func.jsonb_build_object("last_heard_from", heard),
    ).where(func.greatest(heard, listening_since) < now - quiet_after)
    query = insert(alerts).from_select(["device_id", "cause", "opened_at", "details"], silent)
    # The database allows one unresolved alert per device and cause, so a second is ignored.
    opened = conn.execute(query.on_conflict_do_nothing().returning(alerts.c.id))
    return len(opened.all())


def end_silence(conn: Connection, device_id: int, now: datetime) -> None:
    conn.execute(
        update(alerts)
        .where(
            alerts.c.device_id == device_id,
            alerts.c.cause == "quiet",
            alerts.c.status != "resolved",
        )
        .values(status="resolved", resolved_at=now)
    )


async def watch_for_silence(engine: Engine, quiet_after: timedelta) -> None:
    """Check once a minute for as long as the service is awake."""
    listening_since = datetime.now(UTC)

    def check() -> None:
        with engine.begin() as conn:
            open_quiet_alerts(conn, datetime.now(UTC), listening_since, quiet_after)

    while True:
        await asyncio.sleep(CHECK_EVERY_SECONDS)
        try:
            await asyncio.to_thread(check)
        except SQLAlchemyError:
            log.exception("Could not check for silent devices. Trying again in a minute")
