"""Revocable sessions, OTP rate limits and payment records."""
from alembic import op
import sqlalchemy as sa


revision = "0004_security_payment"
down_revision = "0003_location_contact"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rides", sa.Column("trip_code_attempts", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "login_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_login_sessions_account_id", "login_sessions", ["account_id"])
    op.create_index("ix_login_sessions_expires_at", "login_sessions", ["expires_at"])
    op.create_table(
        "auth_rate_buckets",
        sa.Column("bucket_key", sa.String(64), primary_key=True),
        sa.Column("window_started", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_auth_rate_buckets_window_started", "auth_rate_buckets", ["window_started"])
    op.create_table(
        "payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ride_id", sa.String(36), sa.ForeignKey("rides.id"), nullable=False),
        sa.Column("passenger_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False, server_default="khalti"),
        sa.Column("purchase_order_id", sa.String(64), nullable=False, unique=True),
        sa.Column("pidx", sa.String(64), nullable=True, unique=True),
        sa.Column("payment_url", sa.String(1000), nullable=True),
        sa.Column("amount_paisa", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="initiated"),
        sa.Column("transaction_id", sa.String(100), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_payments_ride_id", "payments", ["ride_id"])
    op.create_index("ix_payments_passenger_id", "payments", ["passenger_id"])
    op.create_index("ix_payments_status", "payments", ["status"])


def downgrade() -> None:
    op.drop_index("ix_payments_status", table_name="payments")
    op.drop_index("ix_payments_passenger_id", table_name="payments")
    op.drop_index("ix_payments_ride_id", table_name="payments")
    op.drop_table("payments")
    op.drop_index("ix_auth_rate_buckets_window_started", table_name="auth_rate_buckets")
    op.drop_table("auth_rate_buckets")
    op.drop_index("ix_login_sessions_expires_at", table_name="login_sessions")
    op.drop_index("ix_login_sessions_account_id", table_name="login_sessions")
    op.drop_table("login_sessions")
    op.drop_column("rides", "trip_code_attempts")
