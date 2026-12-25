"""Refunds with a reason and parts, and the daily check of the books

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-25 16:00:00

- refund_records: the reason in a word (`reason_code`), which parts of the payment go back (`parts`) and which things of the
  order they are for (`lines`), what the shop and the rider are paid all the same (`shop_kobo`, `rider_kobo`), who asked and who
  decided by name, the payment provider's own words apart from our team's note (`provider_note`), the support ticket that
  led to it (`ticket_id`), when it was sent and to which account, when it stopped (`stopped_at`), when the provider was last
  asked about it (`asked_at`), and the numbers that attempts before had at the provider (`former_numbers`). `order_id` may
  be empty: a payment without an order can be given back too.
- refund_records.status may be 'called_off': the money went back another way (the customer's bank took it) before the
  refund was sent.
- payment_records.received_kobo: what arrived, when it is not what we asked for (flagged payments).
- check_runs: each comparison of our books with the payment provider's list.
- indexes for the refunds page and for a payment's refunds and events.

Refunds from before stay as they are: without parts they are booked and shown as one amount. Downgrade calls refunds that
were called off rejected, the state for "nothing was sent" that the version before knows.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = "status IN ('requested','approved','processing','needs_attention','succeeded','failed','rejected')"
NOW = (
    "status IN ('requested','approved','processing','needs_attention','succeeded','failed','rejected',"
    "'called_off')"
)
JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
MOMENT = sa.DateTime(timezone=True)


def upgrade() -> None:
    for column in (
        sa.Column("reason_code", sa.String(40)),
        sa.Column("parts", JSON),
        sa.Column("lines", JSON),
        sa.Column("shop_kobo", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("rider_kobo", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("requested_by_name", sa.String(120)),
        sa.Column("decided_by_name", sa.String(120)),
        sa.Column("provider_note", sa.Text()),
        sa.Column("ticket_id", sa.String(64)),
        sa.Column("sent_at", MOMENT),
        sa.Column("sent_to", sa.String(120)),
        sa.Column("stopped_at", MOMENT),
        sa.Column("asked_at", MOMENT),
        sa.Column("former_numbers", JSON),
    ):
        op.add_column("refund_records", column)
    op.alter_column("refund_records", "order_id", existing_type=sa.String(64), nullable=True)
    op.drop_constraint("ck_refund_status", "refund_records", type_="check")
    op.create_check_constraint("ck_refund_status", "refund_records", NOW)
    # Those that are with the provider now were sent when they were decided.
    op.execute(
        "UPDATE refund_records SET sent_at = decided_at WHERE status IN ('processing','needs_attention','failed')"
    )
    op.execute("UPDATE refund_records SET stopped_at = decided_at WHERE status IN ('needs_attention','failed')")
    op.create_index("ix_refund_records_payment_id", "refund_records", ["payment_id"])
    op.create_index("ix_refund_records_ticket_id", "refund_records", ["ticket_id"])
    op.create_index("ix_refund_records_status_created", "refund_records", ["status", "created_at"])
    op.create_index("ix_payment_events_payment_id", "payment_events", ["payment_id"])
    op.add_column("payment_records", sa.Column("received_kobo", sa.BigInteger()))
    op.create_table(
        "check_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("period_start", MOMENT, nullable=False),
        sa.Column("period_end", MOMENT, nullable=False),
        sa.Column("started_at", MOMENT, nullable=False),
        sa.Column("finished_at", MOMENT),
        sa.Column("checked", sa.Integer(), nullable=False),
        sa.Column("changed", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("differences", sa.Integer(), nullable=False),
        sa.Column("details", JSON, nullable=False),
    )
    op.create_index("ix_check_runs_kind_started", "check_runs", ["kind", "started_at"])


def downgrade() -> None:
    op.drop_table("check_runs")
    op.drop_column("payment_records", "received_kobo")
    op.drop_index("ix_payment_events_payment_id", table_name="payment_events")
    op.drop_index("ix_refund_records_status_created", table_name="refund_records")
    op.drop_index("ix_refund_records_ticket_id", table_name="refund_records")
    op.drop_index("ix_refund_records_payment_id", table_name="refund_records")
    op.execute("UPDATE refund_records SET status = 'rejected' WHERE status = 'called_off'")
    op.drop_constraint("ck_refund_status", "refund_records", type_="check")
    op.create_check_constraint("ck_refund_status", "refund_records", BEFORE)
    op.execute("UPDATE refund_records SET order_id = 'payment:' || payment_id WHERE order_id IS NULL")
    op.alter_column("refund_records", "order_id", existing_type=sa.String(64), nullable=False)
    for name in (
        "former_numbers",
        "asked_at",
        "stopped_at",
        "sent_to",
        "sent_at",
        "ticket_id",
        "provider_note",
        "decided_by_name",
        "requested_by_name",
        "rider_kobo",
        "shop_kobo",
        "lines",
        "parts",
        "reason_code",
    ):
        op.drop_column("refund_records", name)
