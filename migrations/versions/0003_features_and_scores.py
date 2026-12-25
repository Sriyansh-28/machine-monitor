"""The features and score of each minute"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("minutes", sa.Column("features", postgresql.ARRAY(sa.Double)))
    op.add_column("minutes", sa.Column("score", sa.Double))


def downgrade() -> None:
    op.drop_column("minutes", "score")
    op.drop_column("minutes", "features")
