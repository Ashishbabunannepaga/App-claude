from fastapi import APIRouter, Request

from app.api.deps import DB, CurrentUser, client_ip
from app.core.config import get_settings
from app.core.security import now_utc
from app.schemas.auth import EmailLinkRequest, EmailLinkRequestOut, EmailLinkVerify
from app.schemas.user import UserOut, UserUpdate
from app.services import auth_service
from app.services.ai_consent import set_ai_consent
from app.services.audit import audit
from app.services.auth_service import revoke_all
from app.services.contact_consent import set_contact_consent

router = APIRouter(prefix="/me", tags=["profile"])


@router.get("", response_model=UserOut)
def get_me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("", response_model=UserOut)
def update_me(body: UserUpdate, user: CurrentUser, db: DB, request: Request) -> UserOut:
    if body.preferred_language is None and "preferred_language" in body.model_fields_set:
        body.preferred_language = "en"
    changes = body.model_dump(exclude_unset=True)
    contact = changes.pop("contact_consent", None)
    if contact is not None:
        set_contact_consent(db, user, contact, ip=client_ip(request), source="profile")
    ai = changes.pop("ai_consent", None)
    if ai is not None:
        set_ai_consent(db, user, ai, ip=client_ip(request), source="profile")
    for field, value in changes.items():
        setattr(user, field, value)
    db.commit()
    return UserOut.model_validate(user)


@router.post("/email/request", response_model=EmailLinkRequestOut)
def request_email_link(body: EmailLinkRequest, user: CurrentUser, db: DB, request: Request) -> EmailLinkRequestOut:
    """Email a code to an address the user wants on their account, so they can also sign in with it."""
    email = auth_service.request_email_link(db, user, body.email, client_ip(request))
    s = get_settings()
    return EmailLinkRequestOut(email=email, expires_in=s.otp_ttl_seconds, resend_after=s.otp_resend_cooldown_seconds)


@router.post("/email/verify", response_model=UserOut)
def verify_email_link(body: EmailLinkVerify, user: CurrentUser, db: DB, request: Request) -> UserOut:
    return UserOut.model_validate(auth_service.verify_email_link(db, user, body.email, body.code, client_ip(request)))


@router.delete("", status_code=202)
def delete_me(user: CurrentUser, request: Request, db: DB) -> dict:
    """Disable now; data is purged by `purge_deleted_accounts` after the grace period.

    TODO(Week 8): require OTP re-confirmation from the app before calling this.
    """
    user.deletion_requested_at = now_utc()
    revoke_all(db, user.id)
    audit(db, "account_deletion_requested", user.id, ip=client_ip(request))
    db.commit()
    return {"status": "scheduled", "grace_period_days": 7}


@router.get("/export")
def export_my_data(user: CurrentUser, db: DB, request: Request) -> dict:
    """DPDP right of access: everything we hold about the user, except document files
    (downloadable individually via signed URLs)."""
    from sqlalchemy import select

    from app.models import FamilyMember, Notification, Policy, QaMessage, RewardEvent
    from app.services.policy_service import to_out

    audit(db, "data_exported", user.id, ip=client_ip(request))
    db.commit()
    policies = db.scalars(select(Policy).where(Policy.user_id == user.id)).all()
    return {
        "profile": UserOut.model_validate(user).model_dump(mode="json"),
        "family": [
            {"relation": m.relation, "full_name": m.full_name, "date_of_birth": m.date_of_birth}
            for m in db.scalars(select(FamilyMember).where(FamilyMember.user_id == user.id))
        ],
        "policies": [to_out(p).model_dump(mode="json") for p in policies],
        "questions": [
            {"policy_id": str(q.policy_id), "question": q.question, "answer": q.answer, "asked_at": q.created_at}
            for q in db.scalars(select(QaMessage).where(QaMessage.user_id == user.id))
        ],
        "notifications": [
            {"title": n.title, "body": n.body, "created_at": n.created_at}
            for n in db.scalars(select(Notification).where(Notification.user_id == user.id))
        ],
        "rewards": [
            {"kind": r.kind, "coins": r.coins, "created_at": r.created_at}
            for r in db.scalars(select(RewardEvent).where(RewardEvent.user_id == user.id))
        ],
    }
