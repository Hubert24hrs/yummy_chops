"""Rider withdrawals: the bank account to pay into

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-24 12:00:00

- rider_payouts.bank_name, account_number, account_name: copied from the rider's bank account when they ask for a
  withdrawal, so finance sees where to pay it (NULL on requests made before this).

Downgrade drops the three columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("rider_payouts", sa.Column("bank_name", sa.String(length=80), nullable=True))
    op.add_column("rider_payouts", sa.Column("account_number", sa.String(length=10), nullable=True))
    op.add_column("rider_payouts", sa.Column("account_name", sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column("rider_payouts", "account_name")
    op.drop_column("rider_payouts", "account_number")
    op.drop_column("rider_payouts", "bank_name")
