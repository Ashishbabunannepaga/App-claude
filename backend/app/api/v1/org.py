"""Group (GMC) read-only views: an employee's own certificates, HR's view of their organisation, staff access.

All tenant queries go through `scoped` (app/api/tenancy.py). The organisation always comes from the caller's account
(or, for staff, an explicit path id that is audited), never from a query string or body.
"""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.deps import DB, client_ip
from app.api.tenancy import AdminOrgScope, EmployeeScope, HrScope, scoped
from app.api.v1.admin import Admin, mask_phone
from app.core.crypto import PiiDecryptError, decrypt_pii, mask_email
from app.core.errors import NotFound
from app.models import Certificate, MasterPolicy, Member, Organisation
from app.services.audit import audit
from app.services.gmc import linked_numbers

router = APIRouter(tags=["organisation"])


class CertificateOut(BaseModel):
    id: uuid.UUID
    master_policy_id: uuid.UUID
    policy_name: str | None
    insurer: str
    relation: str
    sum_insured: Decimal
    status: str
    start_date: date
    end_date: date
    policy_id: uuid.UUID | None


class MasterPolicyOut(BaseModel):
    id: uuid.UUID
    policy_number: str
    policy_name: str | None
    insurer: str
    tpa_name: str | None
    start_date: date
    end_date: date
    base_sum_insured: Decimal | None
    status: str
    room_rent_limit: str | None
    copay_pct: Decimal | None
    sub_limits: dict
    waiting_periods: dict


class MemberOut(BaseModel):
    id: uuid.UUID
    employee_id: str
    full_name: str
    gender: str | None
    phone_masked: str | None
    email_masked: str | None
    status: str
    linked: bool
    app_phone_masked: str | None = None


def _safe(blob: bytes | None) -> str | None:
    try:
        return decrypt_pii(blob)
    except PiiDecryptError:
        return None


def _member_out(m: Member, app_phone: str | None = None) -> MemberOut:
    return MemberOut(
        app_phone_masked=mask_phone(app_phone),
        id=m.id,
        employee_id=m.number,
        full_name=m.full_name,
        gender=m.gender,
        phone_masked=mask_phone(_safe(m.phone_enc)),
        email_masked=mask_email(_safe(m.email_enc)),
        status=m.status,
        linked=m.user_id is not None,
    )


# ---- Employee: only their own certificates ---------------------------------------------------


@router.get("/org/certificates", response_model=list[CertificateOut])
def my_certificates(scope: EmployeeScope, db: DB) -> list[CertificateOut]:
    own = scoped(select(Member.id), Member, scope).where(Member.user_id == scope.user.id)
    rows = db.execute(
        scoped(
            select(Certificate, MasterPolicy).join(
                MasterPolicy,
                (MasterPolicy.id == Certificate.master_policy_id)
                & (MasterPolicy.organisation_id == scope.organisation_id),
            ),
            Certificate,
            scope,
        )
        .where(Certificate.member_id.in_(own))
        .order_by(MasterPolicy.end_date.desc())
    ).all()
    return [
        CertificateOut(
            id=c.id,
            master_policy_id=mp.id,
            policy_name=mp.policy_name,
            insurer=mp.insurer,
            relation=c.relation,
            sum_insured=c.sum_insured,
            status=c.status,
            start_date=mp.start_date,
            end_date=mp.end_date,
            policy_id=c.policy_id,
        )
        for c, mp in rows
    ]


# ---- HR: read-only view of their own organisation --------------------------------------------


@router.get("/org/master-policies", response_model=list[MasterPolicyOut])
def list_master_policies(scope: HrScope, db: DB) -> list[MasterPolicy]:
    return list(db.scalars(scoped(select(MasterPolicy), MasterPolicy, scope).order_by(MasterPolicy.end_date.desc())))


@router.get("/org/master-policies/{master_policy_id}", response_model=MasterPolicyOut)
def get_master_policy(master_policy_id: uuid.UUID, scope: HrScope, db: DB) -> MasterPolicy:
    mp = db.scalar(scoped(select(MasterPolicy).where(MasterPolicy.id == master_policy_id), MasterPolicy, scope))
    if mp is None:
        raise NotFound("Policy")
    audit(db, "org_read", scope.user.id, entity="master_policy", entity_id=mp.id, organisation_id=scope.organisation_id)
    db.commit()
    return mp


@router.get("/org/members", response_model=list[MemberOut])
def list_members(scope: HrScope, db: DB) -> list[MemberOut]:
    members = db.scalars(
        scoped(select(Member), Member, scope).order_by(
            func.coalesce(Member.employee_number, Member.employee_id), Member.full_name
        )
    ).all()
    audit(db, "org_read", scope.user.id, entity="members", organisation_id=scope.organisation_id, count=len(members))
    db.commit()
    return [_member_out(m) for m in members]


@router.get("/org/members/{member_id}", response_model=MemberOut)
def get_member(member_id: uuid.UUID, scope: HrScope, db: DB) -> MemberOut:
    m = db.scalar(scoped(select(Member).where(Member.id == member_id), Member, scope))
    if m is None:
        raise NotFound("Member")
    audit(db, "org_read", scope.user.id, entity="member", entity_id=m.id, organisation_id=scope.organisation_id)
    db.commit()
    return _member_out(m)


# ---- Staff (X-Admin-Token): explicit organisation, always audited -----------------------------


@router.get("/admin/organisations/{organisation_id}/members", dependencies=[Admin], response_model=list[MemberOut])
def admin_org_members(organisation_id: uuid.UUID, db: DB, request: Request) -> list[MemberOut]:
    if db.get(Organisation, organisation_id) is None:
        raise NotFound("Organisation")
    scope = AdminOrgScope(organisation_id)
    members = db.scalars(
        scoped(select(Member), Member, scope).order_by(
            func.coalesce(Member.employee_number, Member.employee_id), Member.full_name
        )
    ).all()
    audit(
        db,
        "org_read",
        None,
        entity="members",
        ip=client_ip(request),
        organisation_id=organisation_id,
        count=len(members),
        actor="admin_token",
    )
    db.commit()
    # Staff also see the number each person signs in with: the roster often has none. Never shown to the employer.
    numbers = linked_numbers(db, [m.user_id for m in members if m.user_id])
    return [_member_out(m, numbers.get(m.user_id)) for m in members]
