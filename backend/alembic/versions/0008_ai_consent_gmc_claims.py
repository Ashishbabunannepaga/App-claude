"""AI-processing consent, per-policy AI analysis marker, and "find your company cover" claim attempts

Additive and reversible. No backfill: existing users have no AI consent until they give it in the app, so from
this release nothing of theirs reaches an AI provider without that consent.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("ai_consent_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("ai_consent_version", sa.String(20)))
    op.add_column("users", sa.Column("ai_consent_withdrawn_at", sa.DateTime(timezone=True)))
    op.add_column("policies", sa.Column("ai_analysed_at", sa.DateTime(timezone=True)))
    op.create_table(
        "gmc_claim_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "organisation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organisations.id", ondelete="SET NULL"),
        ),
        sa.Column("member_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("members.id", ondelete="SET NULL")),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_gmc_claim_attempts_user_created", "gmc_claim_attempts", ["user_id", "created_at"])
    op.create_index("ix_gmc_claim_attempts_member_created", "gmc_claim_attempts", ["member_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_gmc_claim_attempts_member_created", table_name="gmc_claim_attempts")
    op.drop_index("ix_gmc_claim_attempts_user_created", table_name="gmc_claim_attempts")
    op.drop_table("gmc_claim_attempts")
    op.drop_column("policies", "ai_analysed_at")
    op.drop_column("users", "ai_consent_withdrawn_at")
    op.drop_column("users", "ai_consent_version")
    op.drop_column("users", "ai_consent_at")
