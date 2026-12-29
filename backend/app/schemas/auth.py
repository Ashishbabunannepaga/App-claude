from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.user import UserOut


class OtpRequest(BaseModel):
    identifier: str = Field(min_length=5, max_length=320, description="Mobile number or email")


class OtpRequestOut(BaseModel):
    identifier: str
    channel: Literal["whatsapp", "email"] = Field(description="Where the code was sent: WhatsApp for a mobile number")
    expires_in: int
    resend_after: int


class OtpVerify(BaseModel):
    identifier: str = Field(min_length=5, max_length=320)
    code: str = Field(pattern=r"^\d{6}$")
    consent: bool = Field(False, description="User accepted privacy notice & terms (required for new users)")
    contact_consent: bool = Field(False, description="Optional, separate: CapitUp may contact me (new users only)")


class WebDeletionRequest(BaseModel):
    identifier: str = Field(min_length=5, max_length=320, description="Mobile number or email of the account")
    code: str = Field(pattern=r"^\d{6}$", description="Login code from POST /auth/otp/request")


class WebDeletionOut(BaseModel):
    status: Literal["scheduled"] = "scheduled"
    days_until_erased: int


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class AuthOut(TokenPair):
    user: UserOut
    is_new_user: bool


class EmailLinkRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, description="Email to add to the signed-in account")


class EmailLinkRequestOut(BaseModel):
    email: str
    expires_in: int
    resend_after: int


class EmailLinkVerify(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    code: str = Field(pattern=r"^\d{6}$")
