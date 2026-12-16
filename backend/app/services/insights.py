"""Portfolio-level coverage insights (rules-based, product-neutral).

Insights describe gaps in what the user already has. They never name, rank or recommend an
insurer or product — that would be regulated advice (IRDAI) and needs a licensed structure first.
"""

import uuid
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import FamilyMember, MasterPolicy, Organisation, Policy
from app.services.health_check import health_check
from app.services.policy_service import days_to_expiry, policy_status

SEVERITY_ORDER = {"high": 0, "medium": 1, "info": 2}
DISCLAIMER = (
    "These insights are based only on the policies you have added. They are for your understanding and are "
    "not a recommendation to buy any insurance product."
)


@dataclass
class Insight:
    id: str
    severity: str  # high | medium | info
    category: str  # gap | renewal | nominee | review | policy_health
    title: str
    detail: str
    action_label: str | None = None
    action_link: str | None = None
    policy_id: str | None = None


def _lakh(amount: Decimal) -> str:
    value = float(amount)
    return f"₹{value / 1e7:g} crore" if value >= 1e7 else f"₹{value / 1e5:g} lakh"


def portfolio_insights(db: Session, user_id: uuid.UUID) -> list[dict]:
    policies = db.scalars(select(Policy).where(Policy.user_id == user_id)).all()
    family = db.scalars(select(FamilyMember).where(FamilyMember.user_id == user_id)).all()
    verified = [p for p in policies if p.verified]
    live = [p for p in verified if policy_status(p) != "expired"]
    health = [p for p in live if p.policy_type == "health"]
    life = [p for p in live if p.policy_type == "life"]
    out: list[Insight] = []

    # Renewals first: they are time-critical.
    for p in verified:
        days = days_to_expiry(p)
        if p.renewal_status != "pending" or days is None:
            continue
        if days < 0:
            out.append(
                Insight(
                    f"expired:{p.id}",
                    "high",
                    "renewal",
                    f"{p.insurer or 'A'} {p.policy_type} policy has expired",
                    "You may not be covered. If you renewed it, mark it as renewed and add the new document.",
                    "View policy",
                    f"/policy/{p.id}",
                    str(p.id),
                )
            )
        elif days <= 30:
            out.append(
                Insight(
                    f"renewal:{p.id}",
                    "high",
                    "renewal",
                    f"{p.insurer or 'A'} {p.policy_type} policy expires in {days} days",
                    "Renew before the end date to avoid a break in cover and keep any no-claim bonus.",
                    "Renewal details",
                    f"/policy/{p.id}",
                    str(p.id),
                )
            )

    if not health:
        out.append(
            Insight(
                "gap:no-health",
                "high",
                "gap",
                "No health insurance found",
                "Hospital bills are the most common financial shock. Add your health policy if you have one, "
                "including any cover from your employer.",
                "Add policy",
                "/add",
            )
        )
    else:
        total = sum((p.sum_insured or Decimal(0) for p in health), Decimal(0))
        covered = {m.id for p in health for m in p.members}
        people = max(len(family), len(covered), 1)
        if total and people >= 3 and total < Decimal(1_000_000):
            out.append(
                Insight(
                    "gap:low-health-cover",
                    "medium",
                    "gap",
                    f"{_lakh(total)} health cover for {people} people",
                    "A single serious hospitalisation in a large city can cost more than this. Check whether "
                    "your cover matches your family's needs.",
                )
            )
        uncovered = [m for m in family if m.id not in covered]
        if health and uncovered:
            names = ", ".join(m.full_name for m in uncovered[:3])
            out.append(
                Insight(
                    "gap:uncovered-members",
                    "medium",
                    "gap",
                    f"{len(uncovered)} family member{'s' if len(uncovered) > 1 else ''} not linked to a health policy",
                    f"{names}. Link them to the policy that covers them, or add their policy.",
                    "Open family",
                    "/family",
                )
            )

    dependents = [m for m in family if m.relation in ("spouse", "child", "parent")]
    if dependents and not life:
        out.append(
            Insight(
                "gap:no-life",
                "medium",
                "gap",
                "No life cover found",
                f"{len(dependents)} family member{'s' if len(dependents) > 1 else ''} may depend on your income. "
                "Add your term or life policy if you have one.",
                "Add policy",
                "/add",
            )
        )

    for p in life:
        if not p.nominees:
            out.append(
                Insight(
                    f"nominee:{p.id}",
                    "high",
                    "nominee",
                    f"No nominee recorded for {p.insurer or 'your life policy'}",
                    "Record who the nominee is so your family knows how to claim. Check that it matches the "
                    "insurer's records.",
                    "Add nominee",
                    f"/policy/{p.id}/nominees",
                    str(p.id),
                )
            )
        elif sum(n.share_percent for n in p.nominees) != 100:
            out.append(
                Insight(
                    f"nominee-share:{p.id}",
                    "medium",
                    "nominee",
                    f"Nominee shares don't add up to 100% for {p.insurer}",
                    "Update the shares so they match your policy.",
                    "Review nominees",
                    f"/policy/{p.id}/nominees",
                    str(p.id),
                )
            )

    for p in [p for p in live if p.policy_type in ("health", "motor")]:
        check = health_check(p)
        issues = check["attention"] + check["not_covered"]
        if issues:
            first = issues[0]
            out.append(
                Insight(
                    f"health:{p.id}",
                    "info",
                    "policy_health",
                    f"{first['label']} · {p.insurer}",
                    first["detail"],
                    "Policy health",
                    f"/policy/{p.id}/health",
                    str(p.id),
                )
            )

    pending = [p for p in policies if not p.verified]
    if pending:
        out.append(
            Insight(
                "review:pending",
                "info",
                "review",
                f"{len(pending)} {'policy needs' if len(pending) == 1 else 'policies need'} your review",
                "Check the details we read from your documents.",
                "Review",
                f"/policy/{pending[0].id}/verify",
                str(pending[0].id),
            )
        )

    out.sort(key=lambda i: SEVERITY_ORDER[i.severity])
    return [asdict(i) for i in out]


# ---- Consolidated view: retail and group (GMC) policies of one user ---------------------------

TOPUP_PLAN_TYPES = {"topup", "top_up", "top-up", "super_topup", "super-topup", "super_top_up", "supertopup"}
TOPUP_THRESHOLD = Decimal(1_000_000)
GROUP_ENDS_SOON_DAYS = 30
HIGH_COPAY_PCT = Decimal(10)


def _kind(p: Policy) -> str:
    return "group" if p.policy_kind == "group" else "retail"


def _has_topup(p: Policy) -> bool:
    plan_type = str((p.details or {}).get("plan_type") or "").strip().lower().replace(" ", "_")
    return plan_type in TOPUP_PLAN_TYPES


def _first_issue_key(p: Policy) -> str | None:
    check = health_check(p)
    issues = check["attention"] + check["not_covered"]
    return issues[0]["key"] if issues else None


def _low_room_rent(p: Policy) -> bool:
    # Only structured values count: an unparsed (NULL) field never raises a gap.
    if p.room_rent_pct_si is not None and p.room_rent_pct_si <= 1:
        return True
    cap = p.room_rent_cap_amount
    if cap is not None and cap < Decimal(str(get_settings().room_rent_low_threshold)):
        return True
    return any(f["key"] == "room_rent_limit" for f in health_check(p)["attention"])


def _consolidated_gaps(live_health: list[Policy], total_si: Decimal) -> list[Insight]:
    out: list[Insight] = []
    if not live_health:
        return out
    if total_si < TOPUP_THRESHOLD and not any(_has_topup(p) for p in live_health):
        out.append(
            Insight(
                "gap:no-topup",
                "medium",
                "gap",
                f"Health cover of {_lakh(total_si)} and no top-up cover found",
                "None of the health policies you have added is marked as a top-up or super top-up. "
                "Check whether your total cover matches your needs.",
            )
        )
    for p in live_health:
        if _low_room_rent(p):
            out.append(
                Insight(
                    f"gap:low-room-rent:{p.id}",
                    "medium",
                    "gap",
                    f"Room rent is limited · {p.insurer or 'health policy'}",
                    f"{p.room_rent_limit or 'A room-rent limit applies'}. Choosing a costlier room can reduce what "
                    "is paid for the whole bill.",
                    "Policy health",
                    f"/policy/{p.id}/health",
                    str(p.id),
                )
            )
        if p.copay_pct is not None and p.copay_pct >= HIGH_COPAY_PCT:
            out.append(
                Insight(
                    f"gap:high-copay:{p.id}",
                    "info",
                    "gap",
                    f"{float(p.copay_pct):g}% co-payment · {p.insurer or 'health policy'}",
                    "You pay this share of each admissible claim yourself.",
                    "View policy",
                    f"/policy/{p.id}",
                    str(p.id),
                )
            )
        days = days_to_expiry(p)
        if _kind(p) == "group" and days is not None and 0 <= days <= GROUP_ENDS_SOON_DAYS:
            out.append(
                Insight(
                    f"gap:group-ends-soon:{p.id}",
                    "high",
                    "gap",
                    f"Group health cover ends in {days} days",
                    "Check with your employer whether it renews, and what happens to your cover if it does not.",
                    "View policy",
                    f"/policy/{p.id}",
                    str(p.id),
                )
            )
    if all(_kind(p) == "group" for p in live_health):
        out.append(
            Insight(
                "gap:group-only-cover",
                "medium",
                "gap",
                "Your only health cover is through your employer",
                "Group cover usually ends when you leave the job or the employer's policy is not renewed. "
                "Check what continuity or conversion options the policy offers.",
            )
        )
    return out


def consolidated(db: Session, user_id: uuid.UUID, today: date | None = None) -> dict:
    """Retail and group policies of one user in one view. Scoped by Policy.user_id only (no organisation input)."""
    today = today or date.today()
    policies = db.scalars(select(Policy).where(Policy.user_id == user_id)).all()
    org_names = {
        mp_id: name
        for mp_id, name in db.execute(
            select(MasterPolicy.id, Organisation.name)
            .join(Organisation, Organisation.id == MasterPolicy.organisation_id)
            .where(MasterPolicy.id.in_([p.master_policy_id for p in policies if p.master_policy_id]))
        )
    }
    counted = [p for p in policies if p.verified and policy_status(p, today) != "expired"]
    live_health = [p for p in counted if p.policy_type == "health"]
    total_si = sum((p.sum_insured or Decimal(0) for p in live_health), Decimal(0))

    # Reuse the existing rules unchanged; add only the new ones, merged by id and sorted like portfolio_insights.
    merged: dict[str, dict] = {i["id"]: i for i in portfolio_insights(db, user_id)}
    for gap in _consolidated_gaps(live_health, total_si):
        merged[gap.id] = asdict(gap)
    # The room-rent gap repeats a policy's health tip when that tip is its room-rent limit: keep the gap only.
    for p in live_health:
        tip = merged.get(f"health:{p.id}")
        if tip and f"gap:low-room-rent:{p.id}" in merged and _first_issue_key(p) == "room_rent_limit":
            del merged[tip["id"]]
    gaps = sorted(merged.values(), key=lambda i: SEVERITY_ORDER[i["severity"]])

    renewals = sorted(
        (
            {
                "policy_id": str(p.id),
                "end_date": p.end_date,
                "days_to_expiry": days_to_expiry(p, today),
                "kind": _kind(p),
                "expired": days_to_expiry(p, today) < 0,
            }
            for p in policies
            if p.verified and p.end_date
        ),
        key=lambda r: r["end_date"],
    )
    return {
        "as_of": today,
        "totals": {
            "health_sum_insured": float(total_si),
            "policy_count": len(counted),
            "group_count": sum(1 for p in counted if _kind(p) == "group"),
            "retail_count": sum(1 for p in counted if _kind(p) == "retail"),
        },
        "policies": [
            {
                "id": str(p.id),
                "kind": _kind(p),
                "policy_type": p.policy_type,
                "insurer": p.insurer,
                "plan_name": p.plan_name,
                "organisation_name": org_names.get(p.master_policy_id),
                "sum_insured": float(p.sum_insured) if p.sum_insured is not None else None,
                "end_date": p.end_date,
                "days_to_expiry": days_to_expiry(p, today),
                "status": policy_status(p, today),
                "room_rent_limit": p.room_rent_limit,
                "copay_pct": float(p.copay_pct) if p.copay_pct is not None else None,
                "has_topup": _has_topup(p),
                "verified": p.verified,
            }
            for p in sorted(policies, key=lambda p: (p.end_date is None, p.end_date))
        ],
        "gaps": gaps,
        "renewals": renewals,
        "disclaimer": DISCLAIMER,
    }
