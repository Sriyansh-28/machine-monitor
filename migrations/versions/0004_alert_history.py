"""Alert history, operators, and the state of the alert logic after each minute"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def moment(name: str, **options: object) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def upgrade() -> None:
    op.add_column("minutes", sa.Column("bad_in_a_row", sa.Integer))
    op.add_column("minutes", moment("alert_since"))

    now = sa.func.now()
    op.add_column("alerts", moment("created_at", server_default=now, nullable=False))
    op.add_column("alerts", moment("ended_at"))
    op.add_column(
        "alerts",
        sa.Column("withdrawn", sa.Boolean, server_default=sa.text("false"), nullable=False),
    )
    op.add_column("alerts", sa.Column("detector", sa.Text))
    op.create_table(
        "alert_events",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), nullable=False),
        sa.Column("alert_id", sa.BigInteger, nullable=False),
        moment("at", server_default=now, nullable=False),
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("note", sa.Text, server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_alert_events"),
        sa.ForeignKeyConstraint(
            ["alert_id"], ["alerts.id"], name="fk_alert_events_alert_id", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_alert_events_alert_id", "alert_events", ["alert_id"])
    op.create_table(
        "operators",
        sa.Column("id", sa.Integer, sa.Identity(always=True), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("key_hash", sa.LargeBinary, nullable=False),
        sa.Column("device_id", sa.Integer),
        sa.PrimaryKeyConstraint("id", name="pk_operators"),
        sa.UniqueConstraint("key_hash", name="uq_operators_key_hash"),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], name="fk_operators_device_id", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_operators_device_id", "operators", ["device_id"])


def downgrade() -> None:
    op.drop_table("operators")
    op.drop_table("alert_events")
    for column in ("detector", "withdrawn", "ended_at", "created_at"):
        op.drop_column("alerts", column)
    op.drop_column("minutes", "alert_since")
    op.drop_column("minutes", "bad_in_a_row")
