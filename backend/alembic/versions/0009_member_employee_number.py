"""Keep the employee's own number apart from the roster key

dhAIrya identifies each insured person with "<employee number>_<UHID or relation and name>_<company id>". The whole
key stays in employee_id (one row per person); the number a person knows goes in employee_number.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-30 00:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("members", "employee_id", type_=sa.String(200), existing_type=sa.String(60), existing_nullable=False)
    op.add_column("members", sa.Column("employee_number", sa.String(60)))
    op.create_index("ix_members_org_number", "members", ["organisation_id", "employee_number"])


def downgrade() -> None:
    op.drop_index("ix_members_org_number", "members")
    op.drop_column("members", "employee_number")
    op.alter_column("members", "employee_id", type_=sa.String(60), existing_type=sa.String(200), existing_nullable=False)
