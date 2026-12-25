"""current step of a running analysis"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.add_column("analyses", sa.Column("stage", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("analyses", "stage")
