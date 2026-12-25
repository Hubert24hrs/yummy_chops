"""Refunds the payment provider stopped at

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-25 12:00:00

- refund_records.status may be 'needs_attention': Paystack could not send the money back because it needs the customer's
  bank details. The refund is still owed, and finance sees it.

The wallet's and the cash columns and tables (0002) stay: they are history, and nothing writes to them any more
(ADR-0038).

Downgrade puts such refunds back to 'processing', which is how the version before kept them.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = "status IN ('requested','approved','processing','succeeded','failed','rejected')"
NOW = "status IN ('requested','approved','processing','needs_attention','succeeded','failed','rejected')"


def upgrade() -> None:
    op.drop_constraint("ck_refund_status", "refund_records", type_="check")
    op.create_check_constraint("ck_refund_status", "refund_records", NOW)


def downgrade() -> None:
    op.execute("UPDATE refund_records SET status = 'processing' WHERE status = 'needs_attention'")
    op.drop_constraint("ck_refund_status", "refund_records", type_="check")
    op.create_check_constraint("ck_refund_status", "refund_records", BEFORE)
