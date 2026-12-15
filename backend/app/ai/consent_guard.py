"""Belt-and-braces guard: no AI or embedding provider call for a user who has not given AI consent.

Endpoints check consent up front (app/services/ai_consent.require_ai_consent). On top of that, code that works on a
user's document without that consent runs inside `cloud_ai_blocked()`, and every outbound AI path (the gateway,
cloud embedders, vision OCR) calls `assert_cloud_ai_allowed()`. A missed check then fails closed instead of
sending the user's policy to a provider. Scripts and tests outside such a block are unaffected.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from app.core.errors import AppError

_allowed: ContextVar[bool] = ContextVar("cloud_ai_allowed", default=True)


class AIConsentRequired(AppError):
    def __init__(self) -> None:
        super().__init__(
            "ai_consent_required",
            "Turn on AI analysis in the app to use this. Your policies stay private until then.",
            403,
        )


def cloud_ai_allowed() -> bool:
    return _allowed.get()


def assert_cloud_ai_allowed() -> None:
    if not _allowed.get():
        raise AIConsentRequired()


@contextmanager
def cloud_ai_blocked(blocked: bool = True) -> Iterator[None]:
    token = _allowed.set(not blocked)
    try:
        yield
    finally:
        _allowed.reset(token)
