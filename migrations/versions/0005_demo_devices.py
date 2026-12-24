"""Demo devices expire and have a limit"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("devices", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.add_column("devices", sa.Column("readings_left", sa.Integer))
    op.create_index("ix_devices_expires_at", "devices", ["expires_at"])


def downgrade() -> None:
    op.drop_column("devices", "readings_left")
    op.drop_column("devices", "expires_at")
