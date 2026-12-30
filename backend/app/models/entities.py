import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.core.config import get_settings
from app.core.db import Base


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PolicyType(str, enum.Enum):
    health = "health"
    life = "life"
    motor = "motor"
    other = "other"


class PolicyKind(str, enum.Enum):
    group = "group"
    retail = "retail"


class DocumentStatus(str, enum.Enum):
    uploaded = "uploaded"
    processing = "processing"
    extracted = "extracted"
    failed = "failed"


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("org_role IS NULL OR organisation_id IS NOT NULL", name="ck_users_org_role_requires_org"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    phone: Mapped[str | None] = mapped_column(String(20), unique=True)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    full_name: Mapped[str | None] = mapped_column(String(120))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    city: Mapped[str | None] = mapped_column(String(80))
    state: Mapped[str | None] = mapped_column(String(80))
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_version: Mapped[str | None] = mapped_column(String(20))
    # Separate, optional consent for CapitUp's team to contact the user about their policies
    # (renewals, better cover). Never bundled with the privacy/terms consent above.
    contact_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    contact_consent_version: Mapped[str | None] = mapped_column(String(20))
    contact_consent_withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Separate, optional consent to let an AI provider read the user's policies (analysis, summaries, Ask AI).
    # NULL = never send anything of this user's to an AI or embedding provider (app/services/ai_consent.py).
    ai_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_consent_version: Mapped[str | None] = mapped_column(String(20))
    ai_consent_withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notify_renewals: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    notify_processing: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    preferred_language: Mapped[str] = mapped_column(String(5), default="en", server_default="en")
    # Group (GMC) tenancy. NULL organisation = retail user (the original behaviour).
    organisation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organisations.id", ondelete="SET NULL"), index=True
    )
    org_role: Mapped[str | None] = mapped_column(String(20))  # employee | hr_admin | broker_ops

    @validates("organisation_id")
    def _clear_role_without_org(self, _key: str, value: uuid.UUID | None) -> uuid.UUID | None:
        if value is None:
            self.org_role = None  # a role never outlives the organisation it was granted in
        return value

    @property
    def contact_consent(self) -> bool:
        return self.contact_consent_at is not None

    @property
    def ai_consent(self) -> bool:
        return self.ai_consent_at is not None


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"

    id: Mapped[uuid.UUID] = _uuid_pk()
    identifier: Mapped[str] = mapped_column(String(320), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


policy_members = Table(
    "policy_members",
    Base.metadata,
    Column("policy_id", ForeignKey("policies.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", ForeignKey("family_members.id", ondelete="CASCADE"), primary_key=True),
)


class FamilyMember(TimestampMixin, Base):
    __tablename__ = "family_members"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    relation: Mapped[str] = mapped_column(String(20))  # self, spouse, child, parent, other
    full_name: Mapped[str] = mapped_column(String(120))
    date_of_birth: Mapped[date | None] = mapped_column(Date)


class Document(TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("user_id", "sha256", name="uq_documents_user_sha256"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    storage_key: Mapped[str] = mapped_column(String(300))
    original_filename: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[DocumentStatus] = mapped_column(String(20), default=DocumentStatus.uploaded)
    error_code: Mapped[str | None] = mapped_column(String(50))
    page_count: Mapped[int | None] = mapped_column(Integer)
    extraction_method: Mapped[str | None] = mapped_column(String(20))  # text | ocr
    extracted_text: Mapped[str | None] = mapped_column(Text)

    policy: Mapped["Policy | None"] = relationship(back_populates="document", uselist=False)


class Policy(TimestampMixin, Base):
    __tablename__ = "policies"
    __table_args__ = (CheckConstraint("policy_kind IN ('group', 'retail')", name="ck_policies_policy_kind"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), unique=True)
    policy_type: Mapped[PolicyType] = mapped_column(String(20), default=PolicyType.other)
    insurer: Mapped[str | None] = mapped_column(String(120))
    plan_name: Mapped[str | None] = mapped_column(String(200))
    policy_number: Mapped[str | None] = mapped_column(String(80))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, index=True)
    premium: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    sum_insured: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    payment_frequency: Mapped[str | None] = mapped_column(String(20))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | manual
    extraction_confidence: Mapped[float | None] = mapped_column(Float)
    field_confidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    summary: Mapped[dict | None] = mapped_column(JSONB)
    renewal_status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    # CapitUp ops check of a low-confidence reading (opted-in clients only): correct | needs_client_check
    review_outcome: Mapped[str | None] = mapped_column(String(20))
    review_note: Mapped[str | None] = mapped_column(String(500))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Group (GMC) cover materialised for an employee; retail rows keep the defaults / NULLs.
    policy_kind: Mapped[str] = mapped_column(String(10), default=PolicyKind.retail.value, server_default="retail")
    master_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("master_policies.id", ondelete="SET NULL"), index=True
    )
    tpa_name: Mapped[str | None] = mapped_column(String(120))
    room_rent_limit: Mapped[str | None] = mapped_column(String(120))
    room_rent_pct_si: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    room_rent_cap_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    copay_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    sub_limits: Mapped[dict | None] = mapped_column(JSONB)
    waiting_periods: Mapped[dict | None] = mapped_column(JSONB)
    # When the full AI reading ran (with the user's AI consent). NULL = basic on-server reading only.
    ai_analysed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    document: Mapped[Document | None] = relationship(back_populates="policy")
    members: Mapped[list[FamilyMember]] = relationship(secondary=policy_members, lazy="selectin")
    nominees: Mapped[list["Nominee"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="Nominee.created_at"
    )


class PolicyChunk(Base):
    __tablename__ = "policy_chunks"

    id: Mapped[uuid.UUID] = _uuid_pk()
    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policies.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(get_settings().embedding_dim))


class QaMessage(Base):
    __tablename__ = "qa_messages"

    id: Mapped[uuid.UUID] = _uuid_pk()
    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policies.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    answerable: Mapped[bool] = mapped_column(Boolean)
    confidence: Mapped[str] = mapped_column(String(10))
    citations: Mapped[list] = mapped_column(JSONB, default=list)
    provider: Mapped[str | None] = mapped_column(String(20))
    related_clauses: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    organisation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeviceToken(Base):
    __tablename__ = "device_tokens"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(512), unique=True)
    platform: Mapped[str] = mapped_column(String(10))  # android | ios
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("policies.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30))  # renewal | processing_done | processing_failed
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(300))
    deep_link: Mapped[str | None] = mapped_column(String(200))
    dedupe_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SupportRequest(Base):
    __tablename__ = "support_requests"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    category: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Nominee(TimestampMixin, Base):
    __tablename__ = "nominees"

    id: Mapped[uuid.UUID] = _uuid_pk()
    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policies.id", ondelete="CASCADE"), index=True)
    family_member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_members.id", ondelete="SET NULL"))
    full_name: Mapped[str] = mapped_column(String(120))
    relation: Mapped[str] = mapped_column(String(20))
    share_percent: Mapped[int] = mapped_column(Integer)
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    phone: Mapped[str | None] = mapped_column(String(20))
    appointee_name: Mapped[str | None] = mapped_column(String(120))  # required when the nominee is a minor


class PolicyClause(Base):
    __tablename__ = "policy_clauses"

    id: Mapped[uuid.UUID] = _uuid_pk()
    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policies.id", ondelete="CASCADE"), index=True)
    clause_type: Mapped[str] = mapped_column(String(20), index=True)
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    title: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(200))
    order: Mapped[int] = mapped_column(Integer)


class RewardEvent(Base):
    """Coin ledger. One row per earned reward; (user, kind, ref) is unique so rewards are never doubled."""

    __tablename__ = "reward_events"
    __table_args__ = (UniqueConstraint("user_id", "kind", "ref", name="uq_reward_event"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    ref: Mapped[str] = mapped_column(String(64), default="")
    coins: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---- Group mediclaim (GMC): employer-side source of truth ----------------------------------------
# Every query on the four tenant tables goes through app.api.tenancy.scoped (see docs/GMC-ARCHITECTURE.md 3.2).


class Organisation(TimestampMixin, Base):
    __tablename__ = "organisations"
    __table_args__ = (UniqueConstraint("code", name="uq_organisations_code"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    corporate_group: Mapped[str | None] = mapped_column(String(200))
    gst_number: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    source_system: Mapped[str | None] = mapped_column(String(20))
    source_ref: Mapped[str | None] = mapped_column(String(64))


class MasterPolicy(TimestampMixin, Base):
    __tablename__ = "master_policies"
    __table_args__ = (
        UniqueConstraint("organisation_id", "policy_number", "start_date", name="uq_master_policy_org_number_start"),
        UniqueConstraint("id", "organisation_id", name="uq_master_policies_id_org"),  # target of certificates' FK
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    organisation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organisations.id", ondelete="CASCADE"), index=True)
    policy_number: Mapped[str] = mapped_column(String(80))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    policy_name: Mapped[str | None] = mapped_column(String(200))
    insurer: Mapped[str] = mapped_column(String(120))
    tpa_name: Mapped[str | None] = mapped_column(String(120))
    base_sum_insured: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    room_rent_limit: Mapped[str | None] = mapped_column(String(120))
    room_rent_pct_si: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    room_rent_cap_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    copay_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    sub_limits: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    waiting_periods: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    benefits: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    source_system: Mapped[str | None] = mapped_column(String(20))
    source_ref: Mapped[str | None] = mapped_column(String(64))


class Member(TimestampMixin, Base):
    """An insured person within an organisation. Phone, email and UHID are stored encrypted (app.core.crypto)."""

    __tablename__ = "members"
    __table_args__ = (
        UniqueConstraint("organisation_id", "employee_id", name="uq_members_org_employee"),
        Index("ix_members_org_number", "organisation_id", "employee_number"),
        UniqueConstraint("id", "organisation_id", name="uq_members_id_org"),  # target of certificates' FK
        Index(
            "uq_members_org_user",
            "organisation_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    organisation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organisations.id", ondelete="CASCADE"), index=True)
    # The roster key, one per insured person. Where the source's key is not the employee's own number (dhAIrya),
    # the number is in employee_number and the whole family shares it.
    employee_id: Mapped[str] = mapped_column(String(200))
    employee_number: Mapped[str | None] = mapped_column(String(60))
    full_name: Mapped[str] = mapped_column(String(120))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    gender: Mapped[str | None] = mapped_column(String(10))
    email_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    phone_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    uhid_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    email_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    phone_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    link_status: Mapped[str] = mapped_column(String(20), default="unlinked", server_default="unlinked")
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    source_ref: Mapped[str | None] = mapped_column(String(64))

    @property
    def number(self) -> str:
        """What the person calls their employee ID."""
        return self.employee_number or self.employee_id


class Certificate(TimestampMixin, Base):
    """A member's cover under a master policy (dhAIrya ActiveRegistry)."""

    __tablename__ = "certificates"
    __table_args__ = (
        UniqueConstraint("master_policy_id", "member_id", name="uq_certificates_master_member"),
        # A certificate's organisation must equal its master policy's and its member's (no cross-tenant rows).
        ForeignKeyConstraint(
            ["master_policy_id", "organisation_id"],
            ["master_policies.id", "master_policies.organisation_id"],
            ondelete="CASCADE",
            name="fk_certificates_master_policy_org",
        ),
        ForeignKeyConstraint(
            ["member_id", "organisation_id"],
            ["members.id", "members.organisation_id"],
            ondelete="CASCADE",
            name="fk_certificates_member_org",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    organisation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organisations.id", ondelete="CASCADE"), index=True)
    master_policy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("master_policies.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), index=True)
    relation: Mapped[str] = mapped_column(String(20))
    sum_insured: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(20))
    date_of_joining: Mapped[date | None] = mapped_column(Date)
    date_of_exit: Mapped[date | None] = mapped_column(Date)
    policy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("policies.id", ondelete="SET NULL"), unique=True)


class GmcClaimAttempt(Base):
    """One try at "find your company cover". Counted for lockout; holds no typed values (no ID, no birthday)."""

    __tablename__ = "gmc_claim_attempts"
    __table_args__ = (
        Index("ix_gmc_claim_attempts_user_created", "user_id", "created_at"),
        Index("ix_gmc_claim_attempts_member_created", "member_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    organisation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organisations.id", ondelete="SET NULL"))
    member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
