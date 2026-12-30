"""Employee self-service for group (GMC) cover: find the company, claim the cover, e-cards, the analysis.

"Fetch your GMC policy within CapitUp": the employee picks their company, types their employee ID and date of
birth, and when those match the roster imported from dhAIrya, the cover is linked to their account.

Anti-enumeration: every mismatch (unknown company, unknown ID, wrong birthday, number not on the roster, cover
already claimed by someone else) gives the same answer, so the form can't be used to find out who works where.
Lockout: failures are counted in the database per account and per roster entry (see Settings.gmc_claim_*).
Nothing typed is stored: attempts hold only ids, a reason code and the time.
"""

import logging
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import PiiDecryptError, decrypt_pii, normalise_phone, pii_hash
from app.core.errors import AppError, NotFound
from app.core.security import now_utc
from app.models import Certificate, GmcClaimAttempt, MasterPolicy, Member, Organisation, Policy, User
from app.services import ecard_files
from app.services import insights as insights_service
from app.services.audit import audit
from app.services.gmc import ACTIVE_CERT_STATUSES, _attach, _employees, materialise_member_policies
from app.services.health_check import health_check
from app.services.notification_service import notify
from app.services.policy_service import days_to_expiry, get_owned_policy, policy_status

log = logging.getLogger(__name__)

NO_MATCH_MESSAGE = (
    "We couldn't match these details with your company's records. Check your employee ID and date of birth, "
    "or ask your HR team to confirm what they shared with CapitUp."
)
LOCKED_MESSAGE = "Too many tries. For your security, please try again after 24 hours or ask your HR team."
MIN_QUERY = 3
MAX_COMPANIES = 8


def normalise_employee_id(raw: str) -> str:
    return re.sub(r"\s+", "", raw or "").upper()


# ---- company autocomplete ---------------------------------------------------------------------------


def search_companies(db: Session, query: str) -> list[Organisation]:
    """Active client companies whose name contains the query (3+ characters). Never lists the whole client book."""
    q = re.sub(r"\s+", " ", query or "").strip()
    if len(q) < MIN_QUERY:
        return []
    like = "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
    starts = func.lower(Organisation.name).like(q.lower() + "%")
    return list(
        db.scalars(
            select(Organisation)
            .where(Organisation.status == "active", Organisation.name.ilike(like, escape="\\"))
            .order_by(starts.desc(), Organisation.name)
            .limit(MAX_COMPANIES)
        )
    )


# ---- claim --------------------------------------------------------------------------------------------


def _failures_since(db: Session, column, value: uuid.UUID) -> int:
    since = now_utc() - timedelta(hours=get_settings().gmc_claim_lock_hours)
    return db.scalar(
        select(func.count())
        .select_from(GmcClaimAttempt)
        .where(column == value, GmcClaimAttempt.success.is_(False), GmcClaimAttempt.created_at >= since)
    )


def attempts_left(db: Session, user: User) -> int:
    used = _failures_since(db, GmcClaimAttempt.user_id, user.id)
    return max(0, get_settings().gmc_claim_max_failures_per_user - used)


def _fail(
    db: Session, user: User, reason: str, ip: str | None, org: Organisation | None = None, member: Member | None = None
) -> AppError:
    db.add(
        GmcClaimAttempt(
            user_id=user.id,
            organisation_id=org.id if org else None,
            member_id=member.id if member else None,
            success=False,
            reason=reason,
        )
    )
    audit(db, "gmc_claim_failed", user.id, ip=ip, organisation_id=org.id if org else None, reason=reason)
    db.commit()
    left = attempts_left(db, user)
    if left == 0:
        return AppError("gmc_claim_locked", LOCKED_MESSAGE, 429)
    return AppError("gmc_claim_no_match", NO_MATCH_MESSAGE, 400)


def _phone_matches(member: Member, user: User) -> bool:
    if get_settings().gmc_claim_phone_check == "off" or member.phone_hash is None:
        return True
    return user.phone is not None and pii_hash(normalise_phone(user.phone)) == member.phone_hash


def claim_cover(
    db: Session, user: User, organisation_id: uuid.UUID, employee_id: str, date_of_birth: date, ip: str | None
) -> tuple[Organisation, list[uuid.UUID]]:
    """Link the roster entry to this account and materialise its cover. Raises the generic error on any mismatch."""
    s = get_settings()
    if attempts_left(db, user) == 0:
        audit(db, "gmc_claim_locked", user.id, ip=ip)
        db.commit()
        raise AppError("gmc_claim_locked", LOCKED_MESSAGE, 429)

    org = db.get(Organisation, organisation_id)
    if org is None or org.status != "active":
        raise _fail(db, user, "unknown_company", ip)
    if user.organisation_id is not None and user.organisation_id != org.id:
        # About the caller's own account only, so it leaks nothing about the company they typed.
        raise AppError(
            "gmc_other_company",
            "Your account is already linked to another company's cover. Contact CapitUp support to move it.",
            409,
        )
    emp = normalise_employee_id(employee_id)
    # A family can share one employee number: the date of birth says which of them this is.
    family = list(
        db.scalars(
            select(Member)
            .where(
                Member.organisation_id == org.id,
                func.upper(
                    func.regexp_replace(func.coalesce(Member.employee_number, Member.employee_id), r"\s+", "", "g")
                )
                == emp,
            )
            .order_by(Member.employee_id)
            # Row lock: two accounts claiming one roster entry at the same moment are served one after the other,
            # so the second sees the first's link and gets the generic answer instead of silently taking it over.
            .with_for_update()
        )
    )
    if not family:
        raise _fail(db, user, "unknown_employee", ip, org)
    selves = _employees(db, family)
    # Wrong guesses count against the employee number as a whole, however many relatives it has.
    head = next((m for m in family if m.id in selves), family[0])
    if _failures_since(db, GmcClaimAttempt.member_id, head.id) >= s.gmc_claim_max_failures_per_member:
        raise _fail(db, user, "member_locked", ip, org, head)
    active = [m for m in family if m.status == "active" and m.date_of_birth is not None]
    if not active:
        raise _fail(db, user, "member_inactive", ip, org, head)
    born = [m for m in active if m.date_of_birth == date_of_birth]
    if not born:
        raise _fail(db, user, "dob_mismatch", ip, org, head)
    # A relative listed without a mobile is checked against the employee's, so they are not open to any number.
    born = [m for m in born if _phone_matches(m if m.phone_hash else head, user)]
    if not born:
        raise _fail(db, user, "phone_mismatch", ip, org, head)
    for narrower in (lambda m: m.user_id == user.id, lambda m: m.id in selves):
        born = [m for m in born if narrower(m)] or born
    if len(born) > 1:  # twins, say: HR has to sort out which is which
        raise _fail(db, user, "ambiguous_member", ip, org, head)
    member = born[0]
    if member.user_id is not None and member.user_id != user.id:
        audit(db, "gmc_claim_conflict", user.id, entity="member", entity_id=member.id, organisation_id=org.id)
        raise _fail(db, user, "claimed_by_other", ip, org, member)

    if member.user_id != user.id:
        other = db.scalar(select(Member.id).where(Member.organisation_id == org.id, Member.user_id == user.id))
        if other is not None:  # this account already holds another roster entry in this company
            raise _fail(db, user, "account_has_member", ip, org, member)
        if _attach(db, member, user) != "linked":
            raise _fail(db, user, "link_failed", ip, org, member)
    materialise_member_policies(db, member)
    db.add(GmcClaimAttempt(user_id=user.id, organisation_id=org.id, member_id=member.id, success=True, reason="ok"))
    audit(db, "gmc_claimed", user.id, entity="member", entity_id=member.id, ip=ip, organisation_id=org.id)
    db.flush()
    policy_ids = list(
        db.scalars(
            select(Certificate.policy_id).where(Certificate.member_id == member.id, Certificate.policy_id.is_not(None))
        )
    )
    db.commit()
    try:
        notify(
            db,
            user.id,
            kind="gmc_linked",
            title="Your company health cover is here",
            body=f"{org.name}'s group health policy is now in your CapitUp app, with your e-card.",
            dedupe_key=f"gmc_linked:{member.id}",
            deep_link="/group/cover",
        )
    except Exception:  # noqa: BLE001 - a failed push never undoes the claim
        db.rollback()
    return org, policy_ids


def cover_status(db: Session, user: User) -> dict:
    org = db.get(Organisation, user.organisation_id) if user.organisation_id else None
    policies = list(
        db.scalars(
            select(Policy.id)
            .where(Policy.user_id == user.id, Policy.policy_kind == "group")
            .order_by(Policy.end_date.desc().nulls_last())
        )
    )
    left = attempts_left(db, user)
    return {
        "linked": bool(policies),
        "organisation_name": org.name if org else None,
        "policy_ids": policies,
        "attempts_left": left,
        "locked": left == 0,
    }


# ---- e-cards ------------------------------------------------------------------------------------------


def _decrypt(blob: bytes | None) -> str | None:
    try:
        return decrypt_pii(blob)
    except PiiDecryptError:
        return None


def ecard_pdf(db: Session, user: User, certificate_id: uuid.UUID) -> bytes:
    """The insurer's PDF for one of the account's own active cards. Everything used to find it is our own data."""
    row = db.execute(
        select(Certificate, MasterPolicy, Member, Organisation)
        .join(
            MasterPolicy,
            (MasterPolicy.id == Certificate.master_policy_id)
            & (MasterPolicy.organisation_id == Certificate.organisation_id),
        )
        .join(Member, (Member.id == Certificate.member_id) & (Member.organisation_id == Certificate.organisation_id))
        .join(Organisation, Organisation.id == Certificate.organisation_id)
        .where(
            Certificate.id == certificate_id,
            Member.user_id == user.id,
            Member.organisation_id == user.organisation_id,
        )
    ).first()
    missing = AppError("ecard_not_found", "Your insurer's e-card isn't available yet.", 404)
    source = ecard_files.get_source()
    if row is None or source is None:
        raise missing
    cert, mp, member, org = row
    if cert.status not in ACTIVE_CERT_STATUSES or not mp.start_date <= date.today() <= mp.end_date:
        raise missing
    try:
        data = ecard_files.find_pdf(
            source,
            company_id=org.source_ref if org.source_system == "dhairya" else None,
            company_name=org.name,
            policy_number=mp.policy_number,
            names=ecard_files.file_names(member.number),
        )
    except Exception as exc:  # noqa: BLE001 - storage is someone else's service
        log.error("e-card storage failed: %s", type(exc).__name__)  # type only: messages can carry keys
        raise AppError("ecard_unavailable", "Couldn't get your e-card just now. Please try again.", 503) from None
    if data is None:
        raise missing
    audit(db, "gmc_ecard_downloaded", user.id, "certificate", cert.id, organisation_id=user.organisation_id)
    db.commit()
    return data


def ecards(db: Session, user: User) -> list[dict]:
    """Health e-cards for the account's own roster entries: what a hospital desk asks for at admission."""
    rows = db.execute(
        select(Certificate, MasterPolicy, Member, Organisation)
        .join(
            MasterPolicy,
            (MasterPolicy.id == Certificate.master_policy_id)
            & (MasterPolicy.organisation_id == Certificate.organisation_id),
        )
        .join(Member, (Member.id == Certificate.member_id) & (Member.organisation_id == Certificate.organisation_id))
        .join(Organisation, Organisation.id == Certificate.organisation_id)
        .where(Member.user_id == user.id, Member.organisation_id == user.organisation_id)
        .order_by(MasterPolicy.end_date.desc(), Certificate.relation)
    ).all()
    today = date.today()
    cards = []
    for cert, mp, member, org in rows:
        active = cert.status in ACTIVE_CERT_STATUSES and mp.start_date <= today <= mp.end_date
        cards.append(
            {
                "id": cert.id,
                "policy_id": cert.policy_id,
                "member_name": member.full_name,
                "relation": cert.relation,
                "date_of_birth": member.date_of_birth,
                "gender": member.gender,
                "employee_id": member.number,
                "uhid": _decrypt(member.uhid_enc),
                "organisation_name": org.name,
                "insurer": mp.insurer,
                "tpa_name": mp.tpa_name,
                "policy_number": mp.policy_number,
                "policy_name": mp.policy_name,
                "valid_from": mp.start_date,
                "valid_to": mp.end_date,
                "sum_insured": cert.sum_insured,
                "status": "active" if active else ("expired" if mp.end_date < today else "inactive"),
            }
        )
    if cards:
        audit(db, "gmc_ecard_viewed", user.id, organisation_id=user.organisation_id, count=len(cards))
        db.commit()
    return cards


# ---- analysis -----------------------------------------------------------------------------------------


def _inr(amount: Decimal | float | None) -> str | None:
    if amount is None:
        return None
    value = float(amount)
    if value >= 1_00_00_000:
        return f"₹{value / 1_00_00_000:g} crore"
    if value >= 1_00_000:
        return f"₹{value / 1_00_000:g} lakh"
    return f"₹{value:,.0f}"


def _months_text(months: int | None) -> str | None:
    if months is None:
        return None
    if months == 0:
        return "No waiting period"
    return f"{months // 12} years" if months % 12 == 0 and months >= 12 else f"{months} months"


def cover_facts(policy: Policy) -> list[tuple[str, str]]:
    """The terms of a company cover that apply to the member, as label and plain-language value."""
    waits = policy.waiting_periods or {}
    facts = [
        ("Sum insured", _inr(policy.sum_insured)),
        ("Insurer", policy.insurer),
        ("TPA (handles your claims)", policy.tpa_name),
        ("Room rent", policy.room_rent_limit),
        (
            "Co-payment",
            None
            if policy.copay_pct is None
            else ("None" if policy.copay_pct == 0 else f"{float(policy.copay_pct):g}% of each claim is paid by you"),
        ),
        (
            "First 30 days",
            None
            if waits.get("initial_days") is None
            else ("No waiting period" if waits["initial_days"] == 0 else f"{waits['initial_days']} days waiting"),
        ),
        ("Pre-existing diseases", _months_text(waits.get("ped_months"))),
        ("Maternity waiting", _months_text(waits.get("maternity_months"))),
    ]
    return [(k, v) for k, v in facts if v]


def cover_sub_limits(policy: Policy) -> list[dict]:
    sub_limits = []
    for name, value in (policy.sub_limits or {}).items():
        amount = value.get("amount") if isinstance(value, dict) else value
        text = _inr(Decimal(str(amount))) if isinstance(amount, int | float | Decimal) else str(amount)
        sub_limits.append({"label": str(name).replace("_", " ").capitalize(), "value": text})
    return sub_limits


def cover_analysis(db: Session, user: User, policy_id: uuid.UUID) -> dict:
    """Plain-language, rule-based analysis of one company cover. No AI call: Ask AI is a separate, opt-in step."""
    policy = get_owned_policy(db, user.id, policy_id)
    if policy.policy_kind != "group":
        raise NotFound("Policy")
    mp = db.get(MasterPolicy, policy.master_policy_id) if policy.master_policy_id else None
    org = db.get(Organisation, mp.organisation_id) if mp else None
    gaps = [
        g for g in insights_service.consolidated(db, user.id)["gaps"] if g.get("policy_id") in (None, str(policy.id))
    ]
    return {
        "policy_id": policy.id,
        "organisation_name": org.name if org else None,
        "plan_name": policy.plan_name,
        "policy_number": policy.policy_number,
        "valid_from": policy.start_date,
        "valid_to": policy.end_date,
        "status": policy_status(policy),
        "days_to_expiry": days_to_expiry(policy),
        "covered_members": [{"name": m.full_name, "relation": m.relation} for m in policy.members],
        "facts": [{"label": k, "value": v} for k, v in cover_facts(policy)],
        "sub_limits": cover_sub_limits(policy),
        "health": health_check(policy),
        "gaps": gaps,
        "ai_available": user.ai_consent,
        "notes": [
            "This cover is arranged by your employer. It usually ends when you leave the company.",
            "The policy wording stays with your employer; CapitUp shows you the terms that apply to you.",
        ],
        "disclaimer": insights_service.DISCLAIMER,
    }
