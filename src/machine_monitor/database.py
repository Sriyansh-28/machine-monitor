"""The database tables, described once, and how to connect to them."""

from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Dialect,
    Double,
    Engine,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    TypeDecorator,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from machine_monitor.signals import ANALOG, DIGITAL


class UtcDateTime(TypeDecorator[datetime]):
    """A moment in time, always handed back in UTC whatever the server's own time zone is."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.astimezone(UTC)


metadata = MetaData(
    naming_convention={
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    }
)

devices = Table(
    "devices",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("name", Text, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    # A keyed hash. The key itself is shown once, when the device is added, and never stored.
    Column("key_hash", LargeBinary, nullable=False, unique=True),
    Column("last_seen_at", UtcDateTime),  # our clock: when it last sent anything
    Column("last_reading_at", UtcDateTime),  # its clock: the newest reading
    # Only for demo devices. They are deleted after a while and can store only so much.
    Column("expires_at", UtcDateTime, index=True),
    Column("readings_left", Integer),
)

readings = Table(
    "readings",
    metadata,
    # The key is what makes a repeated batch harmless: the same reading can't be stored twice.
    Column("device_id", ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True),
    Column("ts", UtcDateTime, primary_key=True),
    *(Column(name.lower(), Integer, nullable=False) for name in ANALOG),  # steps of 1/SCALE
    *(Column(name.lower(), Boolean, nullable=False) for name in DIGITAL),
)

minutes = Table(
    "minutes",
    metadata,
    Column("device_id", ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True),
    Column("minute", UtcDateTime, primary_key=True),
    Column("count", Integer, nullable=False),
    Column("sums", ARRAY(Integer), nullable=False),  # in the order of features.SUMMED
    # Empty until the minute is over, and when there is not enough data to judge it.
    Column("features", ARRAY(Double)),  # in the order of features.FEATURES
    Column("score", Double),
    # Where the alert logic stood after this minute, so it can carry on from any point.
    Column("bad_in_a_row", Integer),
    Column("alert_since", UtcDateTime),
)

alerts = Table(
    "alerts",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("device_id", ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
    Column("cause", Text, nullable=False),
    Column("status", Text, nullable=False, server_default="open"),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),  # our clock
    # When the trouble began and ended, according to the readings. Late readings can correct it.
    Column("opened_at", UtcDateTime, nullable=False),
    Column("ended_at", UtcDateTime),
    # When it was marked as resolved, on the device's clock. A person can do that before it ends.
    Column("resolved_at", UtcDateTime),
    # Late readings showed that it should never have opened. It is kept, but no longer counts.
    Column("withdrawn", Boolean, nullable=False, server_default=text("false")),
    Column("detector", Text),
    Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    CheckConstraint("cause IN ('failing', 'quiet')", name="cause"),
    CheckConstraint("status IN ('open', 'acknowledged', 'resolved')", name="status"),
    CheckConstraint("(status = 'resolved') = (resolved_at IS NOT NULL)", name="resolved_at"),
)

alert_events = Table(
    "alert_events",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("alert_id", ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("at", UtcDateTime, nullable=False, server_default=func.now()),  # our clock
    Column("actor", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("note", Text, nullable=False, server_default=""),
)

operators = Table(
    "operators",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("name", Text, nullable=False),
    Column("key_hash", LargeBinary, nullable=False, unique=True),
    # The one device this person may see and act on. Empty means every device.
    Column("device_id", ForeignKey("devices.id", ondelete="CASCADE"), index=True),
)
Index(
    "uq_alerts_one_unresolved_per_cause",
    alerts.c.device_id,
    alerts.c.cause,
    unique=True,
    postgresql_where=alerts.c.status != "resolved",
)
Index("ix_alerts_device_id_opened_at", alerts.c.device_id, alerts.c.opened_at)


def make_engine(database_url: str) -> Engine:
    return create_engine(
        database_url,
        pool_size=5,
        max_overflow=5,
        # The free database suspends itself after a few idle minutes and drops its
        # connections, so check each one before using it.
        pool_pre_ping=True,
        connect_args={"connect_timeout": 15},
    )
