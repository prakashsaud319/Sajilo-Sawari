"""Initial local-first marketplace schema."""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("language", sa.String(5), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("phone"))
    op.create_index("ix_accounts_phone", "accounts", ["phone"], unique=True)

    op.create_table("otp_codes",
        sa.Column("phone", sa.String(20), primary_key=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))

    op.create_table("driver_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("vehicle_type", sa.String(40), nullable=False),
        sa.Column("city", sa.String(40), nullable=False),
        sa.Column("plate_number", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("online", sa.Boolean(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id"))
    op.create_index("ix_driver_profiles_account_id", "driver_profiles", ["account_id"], unique=True)

    op.create_table("rides",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("passenger_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("driver_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=True),
        sa.Column("city", sa.String(40), nullable=False),
        sa.Column("pickup", sa.String(160), nullable=False),
        sa.Column("destination", sa.String(160), nullable=False),
        sa.Column("pickup_latitude", sa.Float(), nullable=True),
        sa.Column("pickup_longitude", sa.Float(), nullable=True),
        sa.Column("share_pin", sa.Boolean(), nullable=False),
        sa.Column("distance_km", sa.Float(), nullable=False),
        sa.Column("ride_type", sa.String(20), nullable=False),
        sa.Column("seats", sa.Integer(), nullable=False),
        sa.Column("fare_npr", sa.Integer(), nullable=False),
        sa.Column("payment_method", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("trip_code_hash", sa.String(64), nullable=False),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_rides_passenger_id", "rides", ["passenger_id"])
    op.create_index("ix_rides_driver_id", "rides", ["driver_id"])
    op.create_index("ix_rides_status", "rides", ["status"])

def downgrade() -> None:
    op.drop_index("ix_rides_status", table_name="rides")
    op.drop_index("ix_rides_driver_id", table_name="rides")
    op.drop_index("ix_rides_passenger_id", table_name="rides")
    op.drop_table("rides")
    op.drop_index("ix_driver_profiles_account_id", table_name="driver_profiles")
    op.drop_table("driver_profiles")
    op.drop_table("otp_codes")
    op.drop_index("ix_accounts_phone", table_name="accounts")
    op.drop_table("accounts")
