"""Group (GMC) helpers shared by the importer and the login hook: coverage parsing, linking members to users,
and materialising the employee-facing `Policy` row. No plaintext personal data is logged or returned from here."""

import re
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.crypto import normalise_email, normalise_phone, pii_hash
from app.models import Certificate, FamilyMember, MasterPolicy, Member, Organisation, Policy, User
from app.services.audit import audit

ACTIVE_CERT_STATUSES = {"NEW", "ACTIVE", "REACTIVATED"}
RELATIONS = ("self", "spouse", "child", "parent", "other")


# ---- source vocabulary -> Capitup vocabulary -----------------------------------------------------


def map_relation(raw: str | None) -> str:
    v = (raw or "").strip().lower()
    if not v:
        return "other"
    if re.search(r"\b(self|employee|emp|primary|member)\b", v):
        return "self"
    if re.search(r"spouse|wife|husband|partner", v):
        return "spouse"
    if re.search(r"son|daughter|child|kid", v):
        return "child"
    if re.search(r"father|mother|parent|in[- ]?law", v):
        return "parent"
    return "other"


def _key(k: str) -> str:
    return re.sub(r"[^a-z0-9]", "", k.lower())


def _num(value) -> Decimal | None:
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _months(value) -> int | None:
    if isinstance(value, int | float):
        return int(value)
    m = re.search(r"(\d+)\s*(month|year|day)?", str(value or ""), re.I)
    if not m:
        return None
    n = int(m.group(1))
    unit = (m.group(2) or "month").lower()
    return n * 12 if unit == "year" else 0 if unit == "day" else n


def extract_coverage(benefits: dict | None, rules: list[tuple[str, object]] | None = None) -> dict:
    """Best-effort structured coverage from dhAIrya `benefitsJson` (+ PolicyRule key/values).

    Returns only fields it could read; anything else stays in the raw `benefits`. Never guesses.
    """
    flat: dict[str, object] = {}
    for k, v in (benefits or {}).items():
        flat[_key(str(k))] = v
    for k, v in rules or []:
        flat.setdefault(_key(str(k)), v)
    out: dict = {}

    room = next((flat[k] for k in ("roomrentlimit", "roomrent", "roomrentcap") if flat.get(k) not in (None, "")), None)
    if room is not None:
        text = str(room)[:120]
        out["room_rent_limit"] = text
        pct = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        cap = re.search(r"(?:rs\.?|inr|₹)\s*([\d,]+)|([\d,]+)\s*(?:/|per)\s*day", text, re.I)
        if pct:
            out["room_rent_pct_si"] = Decimal(pct.group(1))
        if cap:
            amount = _num(cap.group(1) or cap.group(2))
            if amount:
                out["room_rent_cap_amount"] = amount
        elif isinstance(room, int | float) and room > 100:
            out["room_rent_cap_amount"] = _num(room)

    copay = next(
        (flat[k] for k in ("copayment", "copay", "copaypercentage", "copaypct") if flat.get(k) not in (None, "")), None
    )
    if copay is not None:
        pct = re.search(r"(\d+(?:\.\d+)?)\s*%?", str(copay))
        if pct and 0 <= Decimal(pct.group(1)) <= 100:
            out["copay_pct"] = Decimal(pct.group(1))
        elif re.search(r"\b(nil|no|none|waived)\b", str(copay), re.I):
            out["copay_pct"] = Decimal(0)

    sub = flat.get("sublimits")
    if isinstance(sub, dict) and sub:
        out["sub_limits"] = sub
    waiting: dict = {}
    for src, dst in (
        ("first30daysWaiting", "initial_days"),
        ("pedwaiting", "ped_months"),
        ("maternitywaiting", "maternity_months"),
    ):
        raw = flat.get(_key(src))
        if raw in (None, ""):
            continue
        if re.search(r"waived|nil|none|no waiting", str(raw), re.I):
            waiting[dst] = 0
        elif dst == "initial_days":
            m = re.search(r"(\d+)", str(raw))
            if m:
                waiting[dst] = int(m.group(1))
        else:
            months = _months(raw)
            if months is not None:
                waiting[dst] = months
    if isinstance(flat.get("waitingperiods"), dict):
        waiting = {**flat["waitingperiods"], **waiting}
    if waiting:
        out["waiting_periods"] = waiting
    return out


# ---- linking --------------------------------------------------------------------------------------


def link_member(db: Session, member: Member, phone: str | None, email: str | None) -> str:
    """Try to attach a member to an existing Capitup user by normalised phone, then email.

    Returns a reason code: linked | already_linked | unlinked | ambiguous | user_in_other_org.
    `phone` / `email` are plaintext, in memory only. Never re-points a linked member or a user of another organisation.
    """
    if member.link_status == "linked" and member.user_id is not None:
        return "already_linked"
    found: dict[uuid.UUID, User] = {}
    p, e = normalise_phone(phone), normalise_email(email)
    by_phone = db.scalar(select(User).where(User.phone == p)) if p else None
    by_email = db.scalar(select(User).where(User.email == e)) if e else None
    for u in (by_phone, by_email):
        if u is not None:
            found[u.id] = u
    if not found:
        member.link_status = "unlinked"
        return "unlinked"
    if len(found) > 1:
        member.link_status = "ambiguous"
        return "ambiguous"
    user = next(iter(found.values()))
    return _attach(db, member, user)


def _attach(db: Session, member: Member, user: User) -> str:
    if user.organisation_id not in (None, member.organisation_id):
        member.link_status = "ambiguous"
        return "user_in_other_org"
    # The partial unique index uq_members_org_user is the arbiter if two links race for one user.
    try:
        with db.begin_nested():
            member.user_id = user.id
            member.link_status = "linked"
            db.flush()
    except IntegrityError:
        member.user_id = None
        member.link_status = "ambiguous"
        return "ambiguous"
    if user.organisation_id is None:
        user.organisation_id = member.organisation_id
        user.org_role = "employee"  # never inherit a role held elsewhere or left over from before
    return "linked"


def _employees(db: Session, members: list[Member]) -> set[uuid.UUID]:
    """Which of these roster entries are the employee themself rather than a relative."""
    return set(
        db.scalars(
            select(Certificate.member_id).where(
                Certificate.member_id.in_([m.id for m in members]), Certificate.relation == "self"
            )
        )
    )


def work_links(db: Session, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[str, str]]:
    """Company name and employee number of each of these accounts that has claimed company cover."""
    if not user_ids:
        return {}
    rows = db.execute(
        select(Member, Organisation.name)
        .join(Organisation, Organisation.id == Member.organisation_id)
        .where(Member.user_id.in_(user_ids))
    )
    return {member.user_id: (company, member.number) for member, company in rows}


def linked_numbers(db: Session, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, str | None]:
    if not user_ids:
        return {}
    return dict(db.execute(select(User.id, User.phone).where(User.id.in_(user_ids))).all())


def release_member_link(db: Session, member: Member) -> bool:
    """Take a roster entry back from an account: its copies of the company cover go with it."""
    user = db.get(User, member.user_id) if member.user_id else None
    if user is None:
        return False
    for cert in db.scalars(select(Certificate).where(Certificate.member_id == member.id)):
        policy = db.get(Policy, cert.policy_id) if cert.policy_id else None
        cert.policy_id = None
        db.flush()
        if policy is not None and policy.user_id == user.id:
            db.delete(policy)
    member.user_id = None
    member.link_status = "unlinked"
    if user.organisation_id == member.organisation_id and user.org_role == "employee":
        user.organisation_id = None
        user.org_role = None
    audit(db, "gmc_link_released", user.id, entity="member", entity_id=member.id)
    return True


def link_user_at_login(db: Session, user: User, identifier: str) -> None:
    """A user who signs up after the import: match the verified phone/email against member hashes."""
    if user.deletion_requested_at is not None:
        return
    p, e = normalise_phone(identifier) if "@" not in identifier else None, normalise_email(identifier)
    column, digest = (Member.email_hash, pii_hash(e)) if "@" in identifier else (Member.phone_hash, pii_hash(p))
    if digest is None:
        return
    members = db.scalars(select(Member).where(column == digest)).all()
    # Families are often listed under the employee's own phone or e-mail: then it is the employee signing in.
    if len(members) > 1 and len({(m.organisation_id, m.number) for m in members}) == 1:
        selves = _employees(db, members)
        if len(selves) == 1:
            members = [m for m in members if m.id in selves]
    members = [m for m in members if m.user_id is None]
    if len(members) != 1:
        for m in members:
            m.link_status = "ambiguous"
        return
    if _attach(db, members[0], user) == "linked":
        materialise_member_policies(db, members[0])


# ---- employee-facing Policy -----------------------------------------------------------------------


def _family_member(db: Session, user: User, member: Member, relation: str) -> FamilyMember:
    fm = db.scalar(
        select(FamilyMember).where(
            FamilyMember.user_id == user.id,
            FamilyMember.relation == relation,
            FamilyMember.full_name == member.full_name,
        )
    )
    if fm is None:
        fm = FamilyMember(
            user_id=user.id, relation=relation, full_name=member.full_name, date_of_birth=member.date_of_birth
        )
        db.add(fm)
        db.flush()
    return fm


def materialise_member_policies(db: Session, member: Member, today: date | None = None) -> int:
    """Create or update the user's `Policy` (kind=group) for each certificate of a linked member. Returns changes."""
    if member.user_id is None:
        return 0
    changed = 0
    certs = db.scalars(select(Certificate).where(Certificate.member_id == member.id)).all()
    for cert in certs:
        mp = db.get(MasterPolicy, cert.master_policy_id)
        policy = db.get(Policy, cert.policy_id) if cert.policy_id else None
        if policy is None and cert.status not in ACTIVE_CERT_STATUSES:
            continue
        details: dict = {}
        if mp.room_rent_limit:
            details["room_rent_limit"] = mp.room_rent_limit
        if mp.copay_pct is not None:
            details["co_payment"] = "No co-payment" if mp.copay_pct == 0 else f"{float(mp.copay_pct):g}% co-payment"
        ped = (mp.waiting_periods or {}).get("ped_months")
        if ped is not None:
            details["ped_waiting_period"] = "No waiting period" if ped == 0 else f"{ped} months"
        end = mp.end_date
        if cert.status not in ACTIVE_CERT_STATUSES and cert.date_of_exit and cert.date_of_exit < end:
            end = cert.date_of_exit  # cover ended with the employee's exit
        values = dict(
            user_id=member.user_id,
            policy_kind="group",
            master_policy_id=mp.id,
            source="gmc",
            verified=True,
            policy_type="health",
            insurer=mp.insurer,
            plan_name=mp.policy_name,
            policy_number=mp.policy_number,
            start_date=mp.start_date,
            end_date=end,
            sum_insured=cert.sum_insured,
            tpa_name=mp.tpa_name,
            room_rent_limit=mp.room_rent_limit,
            room_rent_pct_si=mp.room_rent_pct_si,
            room_rent_cap_amount=mp.room_rent_cap_amount,
            copay_pct=mp.copay_pct,
            sub_limits=mp.sub_limits or None,
            waiting_periods=mp.waiting_periods or None,
        )
        if policy is None:
            policy = Policy(**values, details=details)
            db.add(policy)
            db.flush()
            cert.policy_id = policy.id
            changed += 1
        else:
            dirty = False
            for k, v in values.items():
                if getattr(policy, k) != v:
                    setattr(policy, k, v)
                    dirty = True
            merged = {**(policy.details or {}), **details}
            if merged != (policy.details or {}):
                policy.details = merged
                dirty = True
            changed += int(dirty)
        user = db.get(User, member.user_id)
        fm = _family_member(db, user, member, cert.relation)
        if fm not in policy.members:
            policy.members.append(fm)
    return changed
