"""Device keys, readings, per-minute sums and alerts"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ANALOG = ("tp2", "tp3", "h1", "dv_pressure", "reservoirs", "oil_temperature", "motor_current")
DIGITAL = (
    *("comp", "dv_eletric", "towers", "mpg"),
    *("lps", "pressure_switch", "oil_level", "caudal_impulses"),
)


def moment(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def device_id(table: str) -> tuple[sa.Column, sa.ForeignKeyConstraint]:
    return (
        sa.Column("device_id", sa.Integer, nullable=False),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], name=f"fk_{table}_device_id", ondelete="CASCADE"
        ),
    )


def upgrade() -> None:
    # Devices from before this migration have no key and never sent anything.
    op.execute("DELETE FROM devices")
    op.add_column("devices", sa.Column("key_hash", sa.LargeBinary, nullable=False))
    op.add_column("devices", moment("last_seen_at", nullable=True))
    op.add_column("devices", moment("last_reading_at", nullable=True))
    op.create_unique_constraint("uq_devices_key_hash", "devices", ["key_hash"])

    op.create_table(
        "readings",
        *device_id("readings"),
        moment("ts"),
        *(sa.Column(name, sa.Integer, nullable=False) for name in ANALOG),
        *(sa.Column(name, sa.Boolean, nullable=False) for name in DIGITAL),
        sa.PrimaryKeyConstraint("device_id", "ts", name="pk_readings"),
    )
    op.create_table(
        "minutes",
        *device_id("minutes"),
        moment("minute"),
        sa.Column("count", sa.Integer, nullable=False),
        sa.Column("sums", postgresql.ARRAY(sa.Integer), nullable=False),
        sa.PrimaryKeyConstraint("device_id", "minute", name="pk_minutes"),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        *device_id("alerts"),
        sa.Column("cause", sa.Text, nullable=False),
        sa.Column("status", sa.Text, server_default="open", nullable=False),
        moment("opened_at"),
        moment("resolved_at", nullable=True),
        sa.Column(
            "details", postgresql.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_alerts"),
        sa.CheckConstraint("cause IN ('failing', 'quiet')", name="ck_alerts_cause"),
        sa.CheckConstraint(
            "status IN ('open', 'acknowledged', 'resolved')", name="ck_alerts_status"
        ),
        sa.CheckConstraint(
            "(status = 'resolved') = (resolved_at IS NOT NULL)", name="ck_alerts_resolved_at"
        ),
    )
    op.create_index(
        "uq_alerts_one_unresolved_per_cause",
        "alerts",
        ["device_id", "cause"],
        unique=True,
        postgresql_where=sa.text("status <> 'resolved'"),
    )
    op.create_index("ix_alerts_device_id_opened_at", "alerts", ["device_id", "opened_at"])


def downgrade() -> None:
    op.drop_table("alerts")
    op.drop_table("minutes")
    op.drop_table("readings")
    op.drop_constraint("uq_devices_key_hash", "devices")
    op.drop_column("devices", "last_reading_at")
    op.drop_column("devices", "last_seen_at")
    op.drop_column("devices", "key_hash")
