"""Store readings so that repeats, late arrivals and any order all end in the same state.

- The primary key is (device, time on the reading), so storing a reading twice does nothing.
- A minute's sums are rebuilt from the readings stored for that minute, never added to. It
  doesn't matter when or in which order they came.
- One transaction does it all with the device's row locked, so two batches from one device can't
  mix, and a crash halfway leaves nothing behind.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import numpy as np
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, create_model
from sqlalchemy import Connection, delete, select, text, update
from sqlalchemy.dialects.postgresql import insert

from machine_monitor.clock import to_minute, to_moment
from machine_monitor.database import devices, minutes, readings
from machine_monitor.evaluate import (
    Span,
    affected,
    evaluate,
    shipped_detector,
)
from machine_monitor.features import minute_sums
from machine_monitor.quiet import end_silence
from machine_monitor.signals import ANALOG, DIGITAL, LIMITS, SCALE, SIGNALS

MAX_READINGS_PER_BATCH = 1000
KEEP_READINGS = timedelta(days=7)
KEEP_MINUTES = timedelta(days=90)
# Clocks drift a little. Further ahead than this is a wrong clock.
CLOCK_TOLERANCE = timedelta(minutes=5)

STRICT = ConfigDict(extra="forbid", allow_inf_nan=False)
FIELDS: dict[str, Any] = {
    "ts": (AwareDatetime, ...),
    **{name: (Annotated[float, Field(strict=True)], ...) for name in ANALOG},
    **{name: (Annotated[int, Field(strict=True, ge=0, le=1)], ...) for name in DIGITAL},
}
Reading: Any = create_model("Reading", __config__=STRICT, **FIELDS)


class Batch(BaseModel):
    model_config = STRICT
    readings: list[Reading] = Field(min_length=1, max_length=MAX_READINGS_PER_BATCH)


class QuotaUsed(Exception):
    """A demo device has stored all it may."""


class Rejected(BaseModel):
    too_old: int = 0
    in_future: int = 0
    out_of_range: int = 0


class Receipt(BaseModel):
    """What happened to a batch. Anything counted here must not be sent again."""

    received: int
    stored: int
    duplicates: int  # already stored, with the same values
    conflicts: int  # another reading is already stored for that time. The first one stays
    rejected: Rejected


VALUE_COLUMNS = [readings.c[name.lower()] for name in SIGNALS]
INSERT_READINGS = text(
    f"""
    INSERT INTO readings (device_id, ts, {", ".join(c.name for c in VALUE_COLUMNS)})
    SELECT :device_id, * FROM unnest(
        CAST(:ts AS timestamptz[]),
        {", ".join(f"CAST(:{c.name} AS {c.type.compile()}[])" for c in VALUE_COLUMNS)}
    )
    ON CONFLICT DO NOTHING
    RETURNING ts
    """  # noqa: S608 (the names come from signals.py, never from a request)
)

READINGS_OF_MINUTES = text(
    f"""
    SELECT CAST(floor(extract(epoch FROM ts)) AS bigint),
           {", ".join(f"CAST({c.name} AS integer)" for c in VALUE_COLUMNS)}
    FROM unnest(CAST(:changed AS timestamptz[])) AS changed (minute)
    JOIN readings ON device_id = :device_id
                 AND ts >= changed.minute AND ts < changed.minute + interval '1 minute'
    """  # noqa: S608 (the names come from signals.py, never from a request)
)
_new_minute = insert(minutes)
SAVE_MINUTES = _new_minute.on_conflict_do_update(
    index_elements=["device_id", "minute"],
    set_={"count": _new_minute.excluded.count, "sums": _new_minute.excluded.sums},
)


def start_of_minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def to_values(reading: Any) -> tuple[int | bool, ...]:
    """The reading as it is stored: whole steps of 1/SCALE, then on or off."""
    return (
        *(round(getattr(reading, name) * SCALE) for name in ANALOG),
        *(bool(getattr(reading, name)) for name in DIGITAL),
    )


def is_possible(reading: Any) -> bool:
    return all(low <= getattr(reading, name) <= high for name, (low, high) in LIMITS.items())


def store_batch(conn: Connection, device_id: int, batch: Batch, now: datetime) -> Receipt:
    device = conn.execute(
        select(devices.c.last_reading_at, devices.c.readings_left)
        .where(devices.c.id == device_id)
        .with_for_update()
    ).one()
    newest_before = device.last_reading_at
    rejected = Rejected()
    accepted: list[tuple[datetime, tuple[int | bool, ...]]] = []
    for reading in batch.readings:
        if reading.ts > now + CLOCK_TOLERANCE:
            rejected.in_future += 1
        elif not is_possible(reading):
            rejected.out_of_range += 1
        else:
            accepted.append((reading.ts.astimezone(UTC), to_values(reading)))

    times = [ts for ts, _ in accepted] + ([newest_before] if newest_before else [])
    newest = max(times, default=None)
    if newest:
        # Whole minutes only, so that a minute is always rebuilt from all of its readings.
        cutoff = start_of_minute(newest) - KEEP_READINGS
        rejected.too_old = sum(ts < cutoff for ts, _ in accepted)
        accepted = [row for row in accepted if row[0] >= cutoff]
    new = insert_readings(conn, device_id, accepted)
    # Only new readings count, so sending a stored batch again always works. This undoes the insert.
    if device.readings_left is not None and len(new) > device.readings_left:
        raise QuotaUsed
    conflicts = count_conflicts(conn, device_id, accepted) if len(new) < len(accepted) else 0
    if new and newest:
        rebuild_minutes(conn, device_id, {start_of_minute(ts) for ts in new})
        changed = Span(to_minute(min(new)), to_minute(max(new)))
        waiting = to_minute(newest_before) if newest_before else None
        span = affected(changed, waiting, to_minute(newest))
        evaluate(conn, shipped_detector(), device_id, span, to_minute(newest))
        forget_old(conn, device_id, newest)
    conn.execute(
        update(devices)
        .where(devices.c.id == device_id)
        .values(
            last_seen_at=now,
            last_reading_at=newest,
            readings_left=devices.c.readings_left - len(new),
        )
    )
    end_silence(conn, device_id, now)
    return Receipt(
        received=len(batch.readings),
        stored=len(new),
        duplicates=len(accepted) - len(new) - conflicts,
        conflicts=conflicts,
        rejected=rejected,
    )


def insert_readings(
    conn: Connection, device_id: int, rows: list[tuple[datetime, tuple[int | bool, ...]]]
) -> list[datetime]:
    """Returns the times that were not stored before."""
    if not rows:
        return []
    columns = zip(*(values for _, values in rows), strict=True)
    parameters: dict[str, Any] = {
        # Written out as a Postgres array, which is much faster than converting each number.
        column.name: "{" + ",".join(map(str, cells)) + "}"
        for column, cells in zip(VALUE_COLUMNS, columns, strict=True)
    }
    parameters |= {"device_id": device_id, "ts": [ts for ts, _ in rows]}
    return [ts.astimezone(UTC) for ts in conn.execute(INSERT_READINGS, parameters).scalars()]


def count_conflicts(
    conn: Connection, device_id: int, rows: list[tuple[datetime, tuple[int | bool, ...]]]
) -> int:
    """How many of these differ from the reading that is stored for the same time."""
    query = select(readings.c.ts, *VALUE_COLUMNS).where(
        readings.c.device_id == device_id, readings.c.ts.in_({ts for ts, _ in rows})
    )
    stored = {row[0]: tuple(row[1:]) for row in conn.execute(query)}
    return sum(stored[ts] != values for ts, values in rows)


def rebuild_minutes(conn: Connection, device_id: int, changed: set[datetime]) -> None:
    rows = conn.execute(READINGS_OF_MINUTES, {"device_id": device_id, "changed": list(changed)})
    stored = np.array([tuple(row) for row in rows], dtype=np.int64)
    values = stored[:, 1:]
    values[:, len(ANALOG) :] *= SCALE  # on and off are stored as true and false
    rebuilt = minute_sums(stored[:, 0], values)
    conn.execute(
        SAVE_MINUTES,
        [
            {
                "device_id": device_id,
                "minute": to_moment(minute),
                "count": count,
                "sums": sums,
            }
            for minute, count, sums in zip(
                rebuilt.minute.tolist(), rebuilt.count.tolist(), rebuilt.sums.tolist(), strict=True
            )
        ],
    )


def forget_old(conn: Connection, device_id: int, newest: datetime) -> None:
    for table, moment, keep in (
        (readings, readings.c.ts, KEEP_READINGS),
        (minutes, minutes.c.minute, KEEP_MINUTES),
    ):
        cutoff = start_of_minute(newest) - keep
        conn.execute(delete(table).where(table.c.device_id == device_id, moment < cutoff))
