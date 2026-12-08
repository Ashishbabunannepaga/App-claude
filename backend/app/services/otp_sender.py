import logging
from abc import ABC, abstractmethod

import httpx

from app.core.config import get_settings
from app.core.errors import AppError

log = logging.getLogger(__name__)


class OtpSender(ABC):
    channel = "sms"

    @abstractmethod
    def send(self, identifier: str, code: str) -> str | None:
        """Deliver the code. Returns the channel it went out on ("whatsapp" | "sms" | "console")."""


class ConsoleOtpSender(OtpSender):
    """DEV ONLY — prints the OTP to the server log. Refused in production by config."""

    channel = "console"

    def send(self, identifier: str, code: str) -> str:
        log.warning("DEV OTP for %s: %s", identifier, code)
        return self.channel


class Msg91OtpSender(OtpSender):
    """SMS via MSG91 Flow API using a DLT-approved template with an `otp` variable.

    Needs MSG91_AUTH_KEY and MSG91_TEMPLATE_ID. Not exercised by automated tests (requires a live account).
    """

    url = "https://control.msg91.com/api/v5/flow"

    def __init__(self, auth_key: str, template_id: str):
        self.auth_key, self.template_id = auth_key, template_id

    def send(self, identifier: str, code: str) -> str:
        if "@" in identifier:
            raise AppError(
                "email_login_unavailable", "Email login is not available yet. Please use your mobile number."
            )
        try:
            resp = httpx.post(
                self.url,
                headers={"authkey": self.auth_key, "content-type": "application/json"},
                json={
                    "template_id": self.template_id,
                    "recipients": [{"mobiles": identifier.lstrip("+"), "otp": code}],
                },
                timeout=10,
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            log.error("MSG91 send failed: %s", type(exc).__name__)
            raise AppError("otp_send_failed", "Couldn't send the code. Please try again.", 503) from exc
        return self.channel


class WhatsAppOtpSender(OtpSender):
    """Login code over WhatsApp (Meta WhatsApp Cloud API), using an approved AUTHENTICATION template.

    Authentication templates carry the code in the body and in a one-tap "copy code" button, so the code is passed
    twice. Meta prices authentication conversations well below DLT SMS in India, and delivery shows read receipts.
    Needs WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID. Not exercised against Meta by tests (needs a live
    business account); tests check the request we build.
    """

    channel = "whatsapp"

    def __init__(self, token: str, phone_number_id: str, template: str, language: str, api_version: str):
        self.token, self.template, self.language = token, template, language
        self.url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"

    def payload(self, identifier: str, code: str) -> dict:
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": identifier.lstrip("+"),
            "type": "template",
            "template": {
                "name": self.template,
                "language": {"code": self.language},
                "components": [
                    {"type": "body", "parameters": [{"type": "text", "text": code}]},
                    {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": code}]},
                ],
            },
        }

    def send(self, identifier: str, code: str) -> str:
        if "@" in identifier:
            raise AppError(
                "email_login_unavailable", "Email login is not available yet. Please use your mobile number."
            )
        try:
            resp = httpx.post(
                self.url,
                headers={"Authorization": f"Bearer {self.token}", "content-type": "application/json"},
                json=self.payload(identifier, code),
                timeout=10,
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            # Never log the response body: Meta echoes the recipient number in error details.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            log.error("WhatsApp OTP send failed: %s %s", type(exc).__name__, status)
            raise AppError("otp_send_failed", "Couldn't send the code. Please try again.", 503) from exc
        return self.channel


class FallbackOtpSender(OtpSender):
    """Try WhatsApp first; if it fails (not on WhatsApp, template paused, API down), send the same code by SMS."""

    def __init__(self, primary: OtpSender, fallback: OtpSender):
        self.primary, self.fallback = primary, fallback

    def send(self, identifier: str, code: str) -> str | None:
        try:
            return self.primary.send(identifier, code)
        except AppError as exc:
            if exc.code != "otp_send_failed":
                raise
            log.warning("OTP falling back from %s to %s", self.primary.channel, self.fallback.channel)
            return self.fallback.send(identifier, code)


def get_otp_sender() -> OtpSender:
    s = get_settings()
    msg91 = Msg91OtpSender(s.msg91_auth_key, s.msg91_template_id) if s.msg91_auth_key and s.msg91_template_id else None
    if s.otp_sender == "msg91":
        if msg91 is None:
            raise RuntimeError("MSG91_AUTH_KEY and MSG91_TEMPLATE_ID are required")
        return msg91
    if s.otp_sender == "whatsapp":
        if not (s.whatsapp_access_token and s.whatsapp_phone_number_id):
            raise RuntimeError("WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID are required")
        wa = WhatsAppOtpSender(
            s.whatsapp_access_token,
            s.whatsapp_phone_number_id,
            s.whatsapp_otp_template,
            s.whatsapp_template_language,
            s.whatsapp_api_version,
        )
        return FallbackOtpSender(wa, msg91) if (msg91 and s.otp_fallback_sms) else wa
    return ConsoleOtpSender()
