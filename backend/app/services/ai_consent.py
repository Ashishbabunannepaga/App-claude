"""The optional "let CapitUp AI read my policies" consent.

Separate from the privacy/terms consent: sending a policy to an AI provider (Claude, OpenAI or Gemini, outside
India's borders) is its own purpose, so it is asked for on its own, can be withdrawn at any time, and every change
is audited. Without it: uploads get a basic on-server reading, and analysis, summaries and Ask AI are refused.
"""

from sqlalchemy.orm import Session

from app.ai.consent_guard import AIConsentRequired
from app.core.config import get_settings
from app.core.security import now_utc
from app.models import User
from app.services.audit import audit


def set_ai_consent(db: Session, user: User, granted: bool, *, ip: str | None = None, source: str = "app") -> bool:
    """Grant or withdraw. Returns True if anything changed. The caller commits."""
    if granted and user.ai_consent_at is None:
        user.ai_consent_at = now_utc()
        user.ai_consent_version = get_settings().ai_consent_version
        user.ai_consent_withdrawn_at = None
        audit(db, "ai_consent_granted", user.id, ip=ip, source=source, version=user.ai_consent_version)
        return True
    if not granted and user.ai_consent_at is not None:
        user.ai_consent_at = None
        user.ai_consent_withdrawn_at = now_utc()
        audit(db, "ai_consent_withdrawn", user.id, ip=ip, source=source)
        return True
    return False


def require_ai_consent(user: User) -> None:
    if not user.ai_consent:
        raise AIConsentRequired()
