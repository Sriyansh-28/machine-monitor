"""A private device for each visitor of the demo."""

from datetime import datetime, timedelta
from typing import Any

from pydantic import SecretStr
from sqlalchemy import Connection, delete, func, select, text, update

from machine_monitor.database import devices
from machine_monitor.keys import add_device, add_operator

LIFETIME = timedelta(hours=2)
# Three days of readings, and a bit to spare. Without a limit, anyone could fill the database.
MAX_READINGS = 30_000
ONE_AT_A_TIME = 7_910_002  # any fixed number that nothing else uses as a lock


def delete_expired(conn: Connection, now: datetime) -> None:
    """Everything a device has goes with it."""
    conn.execute(delete(devices).where(devices.c.expires_at < now))


def create_demo(
    conn: Connection, secret: SecretStr, limit: int, now: datetime
) -> dict[str, Any] | None:
    """Returns None if too many demos are running."""
    # Without this lock, many visitors at once could all see one free place and all take it.
    conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": ONE_AT_A_TIME})
    delete_expired(conn, now)
    running = select(func.count()).select_from(devices).where(devices.c.expires_at.is_not(None))
    if conn.execute(running).scalar_one() >= limit:
        return None
    device_id, device_key = add_device(conn, secret, "Demo compressor")
    expires_at = now + LIFETIME
    conn.execute(
        update(devices)
        .where(devices.c.id == device_id)
        .values(expires_at=expires_at, readings_left=MAX_READINGS)
    )
    return {
        "device_id": device_id,
        "device_key": device_key,
        "operator_key": add_operator(conn, secret, "Visitor", device_id),
        "expires_at": expires_at,
    }
