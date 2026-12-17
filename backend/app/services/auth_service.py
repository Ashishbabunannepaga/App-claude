import hmac
import re
from datetime import timedelta

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, Unauthorized
from app.core.rate_limit import limiter
from app.core.security import (
    create_access_token,
    generate_otp,
    hash_otp,
    hash_token,
    new_refresh_token,
    now_utc,
)
from app.models import OtpChallenge, RefreshToken, User
from app.services.account_service import DELETION_GRACE_DAYS
from app.services.audit import audit
from app.services.contact_consent import set_contact_consent
from app.services.gmc import link_user_at_login
from app.services.otp_sender import get_otp_sender

_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def normalise_identifier(raw: str) -> str:
    raw = raw.strip()
    if "@" in raw:
        try:
            return validate_email(raw, check_deliverability=False).normalized.lower()
        except EmailNotValidError as exc:
            raise AppError("invalid_identifier", "Enter a valid email address") from exc
    digits = re.sub(r"[\s\-()]", "", raw)
    if re.fullmatch(r"[6-9]\d{9}", digits):  # Indian mobile without country code
        digits = "+91" + digits
    elif re.fullmatch(r"91[6-9]\d{9}", digits):
        digits = "+" + digits
    if not _E164.match(digits):
        raise AppError("invalid_identifier", "Enter a valid mobile number")
    return digits


def _is_review_login(identifier: str) -> bool:
    s = get_settings()
    return bool(s.review_login_identifier and s.review_login_code and identifier == s.review_login_identifier)


def request_otp(db: Session, raw_identifier: str, ip: str | None) -> OtpChallenge:
    s = get_settings()
    identifier = normalise_identifier(raw_identifier)
    limiter.hit(f"otp:ip:{ip}", limit=20, window_seconds=3600)
    limiter.hit(f"otp:id:{identifier}", limit=s.otp_max_requests_per_hour, window_seconds=3600)

    last = db.scalar(
        select(OtpChallenge).where(OtpChallenge.identifier == identifier).order_by(OtpChallenge.created_at.desc())
    )
    if last and (now_utc() - last.created_at).total_seconds() < s.otp_resend_cooldown_seconds:
        raise AppError("otp_cooldown", "Please wait before requesting another code", 429)

    code = s.review_login_code if _is_review_login(identifier) else generate_otp()
    challenge = OtpChallenge(
        identifier=identifier,
        code_hash=hash_otp(identifier, code),
        expires_at=now_utc() + timedelta(seconds=s.otp_ttl_seconds),
    )
    db.add(challenge)
    db.commit()
    if not _is_review_login(identifier):
        get_otp_sender().send(identifier, code)
    return challenge


def verify_otp(
    db: Session, raw_identifier: str, code: str, consent: bool, ip: str | None, contact_consent: bool = False
) -> tuple[User, bool]:
    identifier = normalise_identifier(raw_identifier)
    _consume_login_code(db, identifier, code, ip)
    return sign_in(db, identifier, consent, ip, contact_consent=contact_consent)


def _consume_login_code(db: Session, identifier: str, code: str, ip: str | None) -> None:
    """Check a login code for an already normalised identifier and mark it used, or raise `otp_invalid`."""
    s = get_settings()
    limiter.hit(f"otp-verify:ip:{ip}", limit=60, window_seconds=3600)
    challenge = db.scalar(
        select(OtpChallenge)
        .where(OtpChallenge.identifier == identifier, OtpChallenge.consumed_at.is_(None))
        .order_by(OtpChallenge.created_at.desc())
        .with_for_update()
    )
    invalid = AppError("otp_invalid", "Invalid or expired code", 400)
    if challenge is None or challenge.expires_at < now_utc() or challenge.attempts >= s.otp_max_attempts:
        raise invalid
    challenge.attempts += 1
    if not hmac.compare_digest(challenge.code_hash, hash_otp(identifier, code)):
        db.commit()
        raise invalid
    challenge.consumed_at = now_utc()


def delete_account_from_web(db: Session, raw_identifier: str, code: str, ip: str | None) -> int:
    """The public deletion page (Play requires one outside the app): delete the account behind a mobile number or
    email once its login code is confirmed. Same effect as Delete account in the app: disabled and signed out
    everywhere now, erased after the grace period. Signs nobody in and never creates an account.
    Returns the days left until the data is erased."""
    identifier = normalise_identifier(raw_identifier)
    _consume_login_code(db, identifier, code, ip)
    field = User.email if "@" in identifier else User.phone
    user = db.scalar(select(User).where(field == identifier))
    if user is None:
        db.commit()  # the code is used up either way
        raise AppError("account_not_found", "No CapitUp account uses this mobile number or email", 404)
    if user.deletion_requested_at is None:  # asking twice keeps the first date
        user.deletion_requested_at = now_utc()
        audit(db, "account_deletion_requested", user.id, ip=ip, source="web")
    revoke_all(db, user.id)
    db.commit()
    elapsed = (now_utc() - user.deletion_requested_at).days
    return max(DELETION_GRACE_DAYS - elapsed, 0)


def _email_link_identifier(user: User) -> str:
    # Its own namespace, bound to the signed-in user: a code for adding an email can't sign anyone in.
    return f"email-link:{user.id}"


def _email_link_hash(user: User, email: str, code: str) -> str:
    return hash_otp(f"{_email_link_identifier(user)}:{email}", code)


def _normalise_email(raw: str) -> str:
    if "@" not in raw:
        raise AppError("invalid_identifier", "Enter a valid email address")
    return normalise_identifier(raw)


def request_email_link(db: Session, user: User, raw_email: str, ip: str | None) -> str:
    """Email a code to an address the signed-in user wants on their account (for the email login fallback)."""
    s = get_settings()
    email = _normalise_email(raw_email)
    if email == user.email:
        raise AppError("email_unchanged", "This email is already on your account")
    limiter.hit(f"email-link:user:{user.id}", limit=s.otp_max_requests_per_hour, window_seconds=3600)
    limiter.hit(f"otp:id:{email}", limit=s.otp_max_requests_per_hour, window_seconds=3600)  # one inbox, all codes

    key = _email_link_identifier(user)
    last = db.scalar(
        select(OtpChallenge).where(OtpChallenge.identifier == key).order_by(OtpChallenge.created_at.desc())
    )
    if last and (now_utc() - last.created_at).total_seconds() < s.otp_resend_cooldown_seconds:
        raise AppError("otp_cooldown", "Please wait before requesting another code", 429)

    code = generate_otp()
    db.add(
        OtpChallenge(
            identifier=key,
            code_hash=_email_link_hash(user, email, code),
            expires_at=now_utc() + timedelta(seconds=s.otp_ttl_seconds),
        )
    )
    db.commit()
    get_otp_sender().send(email, code)
    return email


def verify_email_link(db: Session, user: User, raw_email: str, code: str, ip: str | None) -> User:
    """Put a verified email on the account, so the email login fallback opens this same account."""
    s = get_settings()
    email = _normalise_email(raw_email)
    limiter.hit(f"email-link-verify:user:{user.id}", limit=60, window_seconds=3600)
    challenge = db.scalar(
        select(OtpChallenge)
        .where(OtpChallenge.identifier == _email_link_identifier(user), OtpChallenge.consumed_at.is_(None))
        .order_by(OtpChallenge.created_at.desc())
        .with_for_update()
    )
    invalid = AppError("otp_invalid", "Invalid or expired code", 400)
    if challenge is None or challenge.expires_at < now_utc() or challenge.attempts >= s.otp_max_attempts:
        raise invalid
    challenge.attempts += 1
    if not hmac.compare_digest(challenge.code_hash, _email_link_hash(user, email, code)):
        db.commit()
        raise invalid
    challenge.consumed_at = now_utc()
    if db.scalar(select(User.id).where(User.email == email, User.id != user.id)) is not None:
        db.commit()
        raise AppError(
            "email_in_use",
            "This email already has its own CapitUp account. Sign in with it, or use a different email.",
            409,
        )
    replaced = user.email is not None
    user.email = email
    audit(db, "email_changed" if replaced else "email_added", user.id, ip=ip)
    link_user_at_login(db, user, email)  # employer records imported by email
    db.commit()
    return user


def sign_in(
    db: Session, identifier: str, consent: bool, ip: str | None, *, contact_consent: bool = False, method: str = "otp"
) -> tuple[User, bool]:
    """The user for a verified phone number or email, creating the profile on first sign-in.

    Commits (or rolls back when consent is missing).
    """
    s = get_settings()
    field = User.email if "@" in identifier else User.phone
    user = db.scalar(select(User).where(field == identifier))
    is_new = user is None
    if is_new:
        if not consent:
            db.rollback()
            raise AppError("consent_required", "Please accept the privacy notice and terms to continue")
        user = User(consent_at=now_utc(), consent_version=s.privacy_policy_version)
        if "@" in identifier:
            user.email = identifier
        else:
            user.phone = identifier
        db.add(user)
        db.flush()
        if contact_consent:
            set_contact_consent(db, user, True, ip=ip, source="signup")
    elif user.deletion_requested_at is not None:
        user.deletion_requested_at = None  # logging in during the grace period cancels deletion
        audit(db, "account_deletion_cancelled", user.id, ip=ip)
    link_user_at_login(db, user, identifier)  # employee who signs up after their employer's import
    audit(db, "login", user.id, ip=ip, new_user=is_new, method=method)
    db.commit()
    return user, is_new


def issue_tokens(db: Session, user: User) -> tuple[str, str]:
    refresh = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(refresh),
            expires_at=now_utc() + timedelta(days=get_settings().refresh_token_ttl_days),
        )
    )
    db.commit()
    return create_access_token(user.id), refresh


def rotate_refresh_token(db: Session, refresh: str) -> tuple[User, str, str]:
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh)).with_for_update())
    if token is None:
        raise Unauthorized("Invalid session")
    if token.revoked_at is not None:
        # Reuse of a rotated token: assume theft, revoke every session of this user.
        revoke_all(db, token.user_id)
        audit(db, "refresh_token_reuse", token.user_id)
        db.commit()
        raise Unauthorized("Session expired. Please log in again.")
    if token.expires_at < now_utc():
        raise Unauthorized("Session expired. Please log in again.")
    token.revoked_at = now_utc()
    user = db.get(User, token.user_id)
    access, new_refresh = issue_tokens(db, user)
    return user, access, new_refresh


def revoke(db: Session, refresh: str) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == hash_token(refresh), RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now_utc())
    )
    db.commit()


def revoke_all(db: Session, user_id) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now_utc())
    )
