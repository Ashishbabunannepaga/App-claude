"""group mediclaim (GMC): organisations, master policies, members, certificates, tenancy columns

Additive and reversible. Nothing here rewrites or backfills existing rows: new NOT NULL column
policies.policy_kind has a server default, so existing policies read 'retail'.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _id() -> sa.Column:
    return sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True)


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "organisations",
        _id(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("corporate_group", sa.String(200)),
        sa.Column("gst_number", sa.String(20)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("source_system", sa.String(20)),
        sa.Column("source_ref", sa.String(64)),
        *_stamps(),
        sa.UniqueConstraint("code", name="uq_organisations_code"),
    )
    op.create_table(
        "master_policies",
        _id(),
        sa.Column(
            "organisation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("policy_number", sa.String(80), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("policy_name", sa.String(200)),
        sa.Column("insurer", sa.String(120), nullable=False),
        sa.Column("tpa_name", sa.String(120)),
        sa.Column("base_sum_insured", sa.Numeric(16, 2)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("room_rent_limit", sa.String(120)),
        sa.Column("room_rent_pct_si", sa.Numeric(5, 2)),
        sa.Column("room_rent_cap_amount", sa.Numeric(12, 2)),
        sa.Column("copay_pct", sa.Numeric(5, 2)),
        sa.Column("sub_limits", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("waiting_periods", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("benefits", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("source_system", sa.String(20)),
        sa.Column("source_ref", sa.String(64)),
        *_stamps(),
        sa.UniqueConstraint("organisation_id", "policy_number", "start_date", name="uq_master_policy_org_number_start"),
        sa.UniqueConstraint("id", "organisation_id", name="uq_master_policies_id_org"),
    )
    op.create_index("ix_master_policies_organisation_id", "master_policies", ["organisation_id"])
    op.create_index("ix_master_policies_end_date", "master_policies", ["end_date"])

    op.create_table(
        "members",
        _id(),
        sa.Column(
            "organisation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("employee_id", sa.String(60), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("date_of_birth", sa.Date()),
        sa.Column("gender", sa.String(10)),
        sa.Column("email_enc", sa.LargeBinary()),
        sa.Column("phone_enc", sa.LargeBinary()),
        sa.Column("uhid_enc", sa.LargeBinary()),
        sa.Column("email_hash", sa.String(64)),
        sa.Column("phone_hash", sa.String(64)),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("link_status", sa.String(20), nullable=False, server_default="unlinked"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("source_ref", sa.String(64)),
        *_stamps(),
        sa.UniqueConstraint("organisation_id", "employee_id", name="uq_members_org_employee"),
        sa.UniqueConstraint("id", "organisation_id", name="uq_members_id_org"),
    )
    op.create_index(
        "uq_members_org_user",
        "members",
        ["organisation_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.create_index("ix_members_organisation_id", "members", ["organisation_id"])
    op.create_index("ix_members_email_hash", "members", ["email_hash"])
    op.create_index("ix_members_phone_hash", "members", ["phone_hash"])
    op.create_index("ix_members_user_id", "members", ["user_id"])

    op.create_table(
        "certificates",
        _id(),
        sa.Column(
            "organisation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "master_policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("master_policies.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("member_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relation", sa.String(20), nullable=False),
        sa.Column("sum_insured", sa.Numeric(16, 2), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("date_of_joining", sa.Date()),
        sa.Column("date_of_exit", sa.Date()),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("policies.id", ondelete="SET NULL")),
        *_stamps(),
        sa.UniqueConstraint("master_policy_id", "member_id", name="uq_certificates_master_member"),
        sa.UniqueConstraint("policy_id", name="uq_certificates_policy_id"),
        sa.ForeignKeyConstraint(
            ["master_policy_id", "organisation_id"],
            ["master_policies.id", "master_policies.organisation_id"],
            ondelete="CASCADE",
            name="fk_certificates_master_policy_org",
        ),
        sa.ForeignKeyConstraint(
            ["member_id", "organisation_id"],
            ["members.id", "members.organisation_id"],
            ondelete="CASCADE",
            name="fk_certificates_member_org",
        ),
    )
    op.create_index("ix_certificates_organisation_id", "certificates", ["organisation_id"])
    op.create_index("ix_certificates_master_policy_id", "certificates", ["master_policy_id"])
    op.create_index("ix_certificates_member_id", "certificates", ["member_id"])

    op.add_column(
        "users",
        sa.Column("organisation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organisations.id", ondelete="SET NULL")),
    )
    op.add_column("users", sa.Column("org_role", sa.String(20)))
    op.create_index("ix_users_organisation_id", "users", ["organisation_id"])
    # org_role is brand new (all NULL), so existing rows cannot violate this.
    op.create_check_constraint(
        "ck_users_org_role_requires_org", "users", "org_role IS NULL OR organisation_id IS NOT NULL"
    )

    op.add_column("policies", sa.Column("policy_kind", sa.String(10), nullable=False, server_default="retail"))
    op.create_check_constraint("ck_policies_policy_kind", "policies", "policy_kind IN ('group', 'retail')")
    op.add_column(
        "policies",
        sa.Column("master_policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("master_policies.id", ondelete="SET NULL")),
    )
    op.create_index("ix_policies_master_policy_id", "policies", ["master_policy_id"])
    op.add_column("policies", sa.Column("tpa_name", sa.String(120)))
    op.add_column("policies", sa.Column("room_rent_limit", sa.String(120)))
    op.add_column("policies", sa.Column("room_rent_pct_si", sa.Numeric(5, 2)))
    op.add_column("policies", sa.Column("room_rent_cap_amount", sa.Numeric(12, 2)))
    op.add_column("policies", sa.Column("copay_pct", sa.Numeric(5, 2)))
    op.add_column("policies", sa.Column("sub_limits", postgresql.JSONB()))
    op.add_column("policies", sa.Column("waiting_periods", postgresql.JSONB()))

    op.add_column("audit_logs", sa.Column("organisation_id", postgresql.UUID(as_uuid=True)))
    op.create_index("ix_audit_logs_organisation_id", "audit_logs", ["organisation_id"])


def downgrade() -> None:
    # LOSSY and therefore guarded: dropping these tables destroys employer rosters and the group policies built
    # from them. Refuse rather than silently delete; empty the GMC data deliberately first if you really mean it.
    conn = op.get_bind()
    for table, where in (("members", ""), ("certificates", ""), ("policies", " WHERE policy_kind = 'group'")):
        if conn.execute(sa.text(f"SELECT 1 FROM {table}{where} LIMIT 1")).first() is not None:  # noqa: S608
            raise RuntimeError(
                f"Refusing to downgrade 0007: table {table} holds group (GMC) data that the downgrade would destroy. "
                "Export or delete it first."
            )
    op.drop_index("ix_audit_logs_organisation_id", table_name="audit_logs")
    op.drop_column("audit_logs", "organisation_id")

    for col in (
        "waiting_periods",
        "sub_limits",
        "copay_pct",
        "room_rent_cap_amount",
        "room_rent_pct_si",
        "room_rent_limit",
        "tpa_name",
    ):
        op.drop_column("policies", col)
    op.drop_index("ix_policies_master_policy_id", table_name="policies")
    op.drop_column("policies", "master_policy_id")  # drops its FK with it
    op.drop_constraint("ck_policies_policy_kind", "policies", type_="check")
    op.drop_column("policies", "policy_kind")

    op.drop_constraint("ck_users_org_role_requires_org", "users", type_="check")
    op.drop_index("ix_users_organisation_id", table_name="users")
    op.drop_column("users", "org_role")
    op.drop_column("users", "organisation_id")

    op.drop_table("certificates")
    op.drop_table("members")
    op.drop_table("master_policies")
    op.drop_table("organisations")
