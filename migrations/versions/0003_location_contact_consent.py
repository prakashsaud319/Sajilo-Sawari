"""Opt-in location updates and per-ride phone sharing consent."""
from alembic import op
import sqlalchemy as sa

revision = "0003_location_contact"
down_revision = "0002_trip_extras"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("driver_profiles", sa.Column("share_location", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("rides", sa.Column("passenger_share_phone", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("rides", sa.Column("driver_share_phone", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("rides", "driver_share_phone")
    op.drop_column("rides", "passenger_share_phone")
    op.drop_column("driver_profiles", "share_location")
