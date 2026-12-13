"""Trip chat, ratings and saved places."""
from alembic import op
import sqlalchemy as sa

revision = "0002_trip_extras"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("trip_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ride_id", sa.String(36), sa.ForeignKey("rides.id"), nullable=False),
        sa.Column("sender_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("body", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_trip_messages_ride_id", "trip_messages", ["ride_id"])
    op.create_index("ix_trip_messages_sender_id", "trip_messages", ["sender_id"])

    op.create_table("ride_ratings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ride_id", sa.String(36), sa.ForeignKey("rides.id"), nullable=False),
        sa.Column("passenger_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("driver_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("stars", sa.Integer(), nullable=False),
        sa.Column("comment", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("ride_id"))
    op.create_index("ix_ride_ratings_ride_id", "ride_ratings", ["ride_id"], unique=True)
    op.create_index("ix_ride_ratings_passenger_id", "ride_ratings", ["passenger_id"])
    op.create_index("ix_ride_ratings_driver_id", "ride_ratings", ["driver_id"])

    op.create_table("saved_places",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("label", sa.String(40), nullable=False),
        sa.Column("landmark", sa.String(160), nullable=False),
        sa.Column("city", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_saved_places_account_id", "saved_places", ["account_id"])


def downgrade() -> None:
    op.drop_index("ix_saved_places_account_id", table_name="saved_places")
    op.drop_table("saved_places")
    op.drop_index("ix_ride_ratings_driver_id", table_name="ride_ratings")
    op.drop_index("ix_ride_ratings_passenger_id", table_name="ride_ratings")
    op.drop_index("ix_ride_ratings_ride_id", table_name="ride_ratings")
    op.drop_table("ride_ratings")
    op.drop_index("ix_trip_messages_sender_id", table_name="trip_messages")
    op.drop_index("ix_trip_messages_ride_id", table_name="trip_messages")
    op.drop_table("trip_messages")
