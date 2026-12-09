import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Language = Literal["en", "hi", "mr", "ta", "te", "kn", "bn", "gu", "ml"]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    phone: str | None
    email: str | None
    full_name: str | None
    date_of_birth: date | None
    city: str | None
    state: str | None
    notify_renewals: bool
    notify_processing: bool
    preferred_language: str
    contact_consent: bool = False
    contact_consent_at: datetime | None = None
    ai_consent: bool = False
    ai_consent_at: datetime | None = None
    created_at: datetime
    deletion_requested_at: datetime | None


class UserUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=120)
    date_of_birth: date | None = None
    city: str | None = Field(None, max_length=80)
    state: str | None = Field(None, max_length=80)
    notify_renewals: bool | None = None
    notify_processing: bool | None = None
    preferred_language: Language | None = None
    contact_consent: bool | None = Field(
        None, description="Optional: CapitUp's team may contact me about my policies (renewals, better cover)"
    )
    ai_consent: bool | None = Field(
        None, description="Optional: let CapitUp's AI read my policies for analysis, summaries and Ask AI"
    )
