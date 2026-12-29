from fastapi import APIRouter, Request

from app.api.deps import DB, client_ip
from app.core.config import get_settings
from app.schemas.auth import (
    AuthOut,
    OtpRequest,
    OtpRequestOut,
    OtpVerify,
    RefreshRequest,
    TokenPair,
    WebDeletionOut,
    WebDeletionRequest,
)
from app.schemas.user import UserOut
from app.services import auth_service
from app.services.otp_sender import channel_for

router = APIRouter(prefix="/auth", tags=["auth"])


def _expires_in() -> int:
    return get_settings().access_token_ttl_minutes * 60


@router.post("/otp/request", response_model=OtpRequestOut)
def request_otp(body: OtpRequest, request: Request, db: DB) -> OtpRequestOut:
    challenge = auth_service.request_otp(db, body.identifier, client_ip(request))
    s = get_settings()
    return OtpRequestOut(
        identifier=challenge.identifier,
        channel=channel_for(challenge.identifier),
        expires_in=s.otp_ttl_seconds,
        resend_after=s.otp_resend_cooldown_seconds,
    )


@router.post("/delete-account", response_model=WebDeletionOut)
def delete_account(body: WebDeletionRequest, request: Request, db: DB) -> WebDeletionOut:
    """Used by the public /delete-account page: confirm the login code, then schedule the account's deletion."""
    days = auth_service.delete_account_from_web(db, body.identifier, body.code, client_ip(request))
    return WebDeletionOut(days_until_erased=days)


@router.post("/otp/verify", response_model=AuthOut)
def verify_otp(body: OtpVerify, request: Request, db: DB) -> AuthOut:
    user, is_new = auth_service.verify_otp(
        db, body.identifier, body.code, body.consent, client_ip(request), contact_consent=body.contact_consent
    )
    access, refresh = auth_service.issue_tokens(db, user)
    return AuthOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=_expires_in(),
        user=UserOut.model_validate(user),
        is_new_user=is_new,
    )


@router.post("/refresh", response_model=TokenPair)
def refresh(body: RefreshRequest, db: DB) -> TokenPair:
    _, access, new_refresh = auth_service.rotate_refresh_token(db, body.refresh_token)
    return TokenPair(access_token=access, refresh_token=new_refresh, expires_in=_expires_in())


@router.post("/logout", status_code=204)
def logout(body: RefreshRequest, db: DB) -> None:
    auth_service.revoke(db, body.refresh_token)
