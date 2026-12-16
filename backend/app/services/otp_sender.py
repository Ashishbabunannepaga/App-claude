"""Delivery of one-time login codes: WhatsApp for mobile numbers, email for email addresses (the fallback).

There is no SMS path. The app lets the user switch to email when the WhatsApp message doesn't arrive: the Cloud
API accepts a send even for a number that isn't on WhatsApp and reports that later by webhook, so a failed send
can't be detected here in time to fall back automatically.
"""

import logging
import smtplib
from abc import ABC, abstractmethod
from email.message import EmailMessage
from typing import Literal

import httpx

from app.core.config import get_settings
from app.core.errors import AppError

log = logging.getLogger(__name__)

Channel = Literal["whatsapp", "email"]


def channel_for(identifier: str) -> Channel:
    """The channel a normalised identifier's code goes to."""
    return "email" if "@" in identifier else "whatsapp"


def _send_failed(channel: Channel) -> AppError:
    if channel == "whatsapp":
        return AppError(
            "otp_send_failed", "We couldn't send the code on WhatsApp. Try again, or get the code by email.", 503
        )
    return AppError("otp_send_failed", "We couldn't email the code. Please try again.", 503)


class OtpSender(ABC):
    @abstractmethod
    def send(self, identifier: str, code: str) -> None: ...


class ConsoleOtpSender(OtpSender):
    """DEV ONLY — prints the OTP to the server log. Refused in production by config."""

    def __init__(self, channel: Channel):
        self.channel = channel

    def send(self, identifier: str, code: str) -> None:
        log.warning("DEV OTP (%s) for %s: %s", self.channel, identifier, code)


class WhatsAppOtpSender(OtpSender):
    """WhatsApp via Meta's Cloud API, using an approved AUTHENTICATION template with a copy-code button.

    The code goes in twice: the body's {{1}} and the button's URL parameter (Meta's documented payload).
    Not exercised against Meta by automated tests (requires a live WhatsApp Business account).
    """

    def __init__(self, phone_number_id: str, access_token: str, template: str, language: str, api_version: str):
        self.url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
        self.access_token, self.template, self.language = access_token, template, language

    def payload(self, phone_e164: str, code: str) -> dict:
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone_e164.lstrip("+"),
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

    def send(self, identifier: str, code: str) -> None:
        try:
            resp = httpx.post(
                self.url,
                headers={"Authorization": f"Bearer {self.access_token}"},
                json=self.payload(identifier, code),
                timeout=10,
            )
        except httpx.HTTPError as exc:
            log.error("WhatsApp send failed: %s", type(exc).__name__)
            raise _send_failed("whatsapp") from exc
        if resp.is_error:
            # Meta's error code and title only: never the number or the code.
            try:
                err = resp.json().get("error", {})
            except ValueError:
                err = {}
            log.error("WhatsApp send refused: HTTP %s code=%s %s", resp.status_code, err.get("code"), err.get("type"))
            raise _send_failed("whatsapp")


class EmailOtpSender(OtpSender):
    """Email over SMTP (any provider: Google Workspace, Zoho, SES SMTP, Resend SMTP...)."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str | None,
        password: str | None,
        security: Literal["starttls", "ssl", "none"],
        sender: str,
        ttl_minutes: int,
    ):
        self.host, self.port, self.username, self.password = host, port, username, password
        self.security, self.sender, self.ttl_minutes = security, sender, ttl_minutes

    def message(self, to: str, code: str) -> EmailMessage:
        msg = EmailMessage()
        msg["From"], msg["To"] = self.sender, to
        msg["Subject"] = f"{code} is your CapitUp code"
        msg.set_content(
            f"Your CapitUp code is {code}.\n\n"
            f"It expires in {self.ttl_minutes} minutes. "
            "Don't share it with anyone: CapitUp will never ask you for it.\n\n"
            "If you didn't ask for this code, you can ignore this email.\n"
        )
        return msg

    def send(self, identifier: str, code: str) -> None:
        try:
            if self.security == "ssl":
                smtp = smtplib.SMTP_SSL(self.host, self.port, timeout=10)
            else:
                smtp = smtplib.SMTP(self.host, self.port, timeout=10)
            with smtp:
                if self.security == "starttls":
                    smtp.starttls()
                if self.username:
                    smtp.login(self.username, self.password or "")
                smtp.send_message(self.message(identifier, code))
        except (smtplib.SMTPException, OSError) as exc:
            log.error("Email send failed: %s", type(exc).__name__)
            raise _send_failed("email") from exc


def _whatsapp_sender() -> OtpSender:
    s = get_settings()
    if s.whatsapp_sender == "meta":
        if not (s.whatsapp_phone_number_id and s.whatsapp_access_token and s.whatsapp_template_name):
            raise RuntimeError(
                "WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN and WHATSAPP_TEMPLATE_NAME are required"
            )
        return WhatsAppOtpSender(
            s.whatsapp_phone_number_id,
            s.whatsapp_access_token,
            s.whatsapp_template_name,
            s.whatsapp_template_language,
            s.whatsapp_api_version,
        )
    return ConsoleOtpSender("whatsapp")


def _email_sender() -> OtpSender:
    s = get_settings()
    if s.email_sender == "smtp":
        if not s.smtp_host:
            raise RuntimeError("SMTP_HOST is required")
        return EmailOtpSender(
            s.smtp_host,
            s.smtp_port,
            s.smtp_username,
            s.smtp_password,
            s.smtp_security,
            s.email_from,
            max(1, s.otp_ttl_seconds // 60),
        )
    return ConsoleOtpSender("email")


class ChannelOtpSender(OtpSender):
    """Sends each code on its identifier's channel: WhatsApp for a mobile number, email for an address."""

    def send(self, identifier: str, code: str) -> None:
        sender = _email_sender() if channel_for(identifier) == "email" else _whatsapp_sender()
        sender.send(identifier, code)


def get_otp_sender() -> OtpSender:
    return ChannelOtpSender()
