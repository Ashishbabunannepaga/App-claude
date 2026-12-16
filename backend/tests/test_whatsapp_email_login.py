"""Login codes by WhatsApp (mobile numbers) and email (the fallback), and adding a verified email to an account."""

import smtplib

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.services import otp_sender
from app.services.otp_sender import ChannelOtpSender, EmailOtpSender, WhatsAppOtpSender, channel_for

# ---- which channel -------------------------------------------------------------------------------------------


def test_otp_request_says_which_channel(client, otp):
    r = client.post("/api/v1/auth/otp/request", json={"identifier": "9876543210"})
    assert r.status_code == 200 and r.json()["channel"] == "whatsapp"
    r = client.post("/api/v1/auth/otp/request", json={"identifier": "Asha@Example.com"})
    assert r.status_code == 200
    assert r.json() | {"expires_in": 0, "resend_after": 0} == {
        "identifier": "asha@example.com",
        "channel": "email",
        "expires_in": 0,
        "resend_after": 0,
    }
    assert set(otp.codes) == {"+919876543210", "asha@example.com"}


def test_email_login_works_end_to_end(client, otp):
    client.post("/api/v1/auth/otp/request", json={"identifier": "asha@example.com"})
    r = client.post(
        "/api/v1/auth/otp/verify",
        json={"identifier": "asha@example.com", "code": otp.codes["asha@example.com"], "consent": True},
    )
    assert r.status_code == 200 and r.json()["user"]["email"] == "asha@example.com"


def test_channel_sender_routes_by_identifier(monkeypatch):
    sent = []

    class Fake:
        def __init__(self, channel):
            self.channel = channel

        def send(self, identifier, code):
            sent.append((self.channel, identifier, code))

    monkeypatch.setattr(otp_sender, "_whatsapp_sender", lambda: Fake("whatsapp"))
    monkeypatch.setattr(otp_sender, "_email_sender", lambda: Fake("email"))
    ChannelOtpSender().send("+919876543210", "111111")
    ChannelOtpSender().send("asha@example.com", "222222")
    assert sent == [("whatsapp", "+919876543210", "111111"), ("email", "asha@example.com", "222222")]
    assert channel_for("+919876543210") == "whatsapp" and channel_for("a@b.co") == "email"


# ---- WhatsApp (Meta Cloud API) -------------------------------------------------------------------------------


def _whatsapp() -> WhatsAppOtpSender:
    return WhatsAppOtpSender("10987654321", "secret-token", "capitup_login_code", "en", "v27.0")


def test_whatsapp_sends_the_authentication_template(monkeypatch):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, headers, json))
        return httpx.Response(200, json={"messages": [{"id": "wamid.x"}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(otp_sender.httpx, "post", fake_post)
    _whatsapp().send("+919876543210", "123456")

    url, headers, body = calls[0]
    assert url == "https://graph.facebook.com/v27.0/10987654321/messages"
    assert headers == {"Authorization": "Bearer secret-token"}
    assert body["to"] == "919876543210" and body["type"] == "template"
    template = body["template"]
    assert template["name"] == "capitup_login_code" and template["language"] == {"code": "en"}
    # The code goes in the body and in the copy-code button (Meta's authentication-template payload).
    assert template["components"] == [
        {"type": "body", "parameters": [{"type": "text", "text": "123456"}]},
        {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "123456"}]},
    ]


def test_template_language_defaults_to_the_approved_template():
    # Meta matches the language code exactly: our capitup_login_code template is approved as "en", so "en_US"
    # would make every send fail with "template does not exist in en_US".
    assert Settings.model_fields["whatsapp_template_language"].default == "en"


def test_store_review_login_sends_nothing(client, monkeypatch):
    # Play and App Store reviewers sign in with a fixed number and code; no WhatsApp message may go out for it.
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "review_login_identifier", "+910000000001")
    monkeypatch.setattr(get_settings(), "review_login_code", "246810")

    class Refuse:
        def send(self, identifier, code):
            raise AssertionError("the review login must not send a code")

    from app.services import auth_service

    monkeypatch.setattr(auth_service, "get_otp_sender", lambda: Refuse())
    r = client.post("/api/v1/auth/otp/request", json={"identifier": "+910000000001"})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/auth/otp/verify", json={"identifier": "+910000000001", "code": "246810", "consent": True})
    assert r.status_code == 200, r.text


def test_whatsapp_refusal_is_a_friendly_error_without_the_number(monkeypatch, caplog):
    def fake_post(url, headers, json, timeout):
        return httpx.Response(
            400,
            json={"error": {"code": 132001, "type": "OAuthException", "message": "Template name does not exist"}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(otp_sender.httpx, "post", fake_post)
    with pytest.raises(AppError) as err:
        _whatsapp().send("+919876543210", "123456")
    assert err.value.code == "otp_send_failed" and err.value.status_code == 503
    assert "email" in err.value.message  # the app offers the email fallback
    assert "132001" in caplog.text
    assert "9876543210" not in caplog.text and "123456" not in caplog.text


def test_whatsapp_network_error(monkeypatch):
    def fake_post(url, headers, json, timeout):
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(otp_sender.httpx, "post", fake_post)
    with pytest.raises(AppError, match="WhatsApp"):
        _whatsapp().send("+919876543210", "123456")


def test_whatsapp_failure_reaches_the_app(client, monkeypatch):
    def failing():
        raise AppError("otp_send_failed", "We couldn't send the code on WhatsApp.", 503)

    class Sender:
        def send(self, identifier, code):
            failing()

    from app.services import auth_service

    monkeypatch.setattr(auth_service, "get_otp_sender", lambda: Sender())
    r = client.post("/api/v1/auth/otp/request", json={"identifier": "9876543210"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "otp_send_failed"


# ---- email (SMTP) -------------------------------------------------------------------------------------------


class FakeSmtp:
    instances: list["FakeSmtp"] = []

    def __init__(self, host, port, timeout):
        self.host, self.port, self.timeout = host, port, timeout
        self.tls = False
        self.login_as = None
        self.sent = []
        FakeSmtp.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.tls = True

    def login(self, user, password):
        self.login_as = (user, password)

    def send_message(self, msg):
        self.sent.append(msg)


def _email(security="starttls") -> EmailOtpSender:
    return EmailOtpSender("smtp.example.com", 587, "mailer", "pw", security, "CapitUp <no-reply@capitupindia.com>", 5)


def test_email_sends_the_code_over_starttls(monkeypatch):
    FakeSmtp.instances = []
    monkeypatch.setattr(otp_sender.smtplib, "SMTP", FakeSmtp)
    _email().send("asha@example.com", "654321")

    smtp = FakeSmtp.instances[0]
    assert (smtp.host, smtp.port, smtp.tls, smtp.login_as) == ("smtp.example.com", 587, True, ("mailer", "pw"))
    msg = smtp.sent[0]
    assert msg["To"] == "asha@example.com" and msg["From"] == "CapitUp <no-reply@capitupindia.com>"
    assert "654321" in msg["Subject"] and "654321" in msg.get_content() and "5 minutes" in msg.get_content()


def test_email_over_implicit_ssl(monkeypatch):
    FakeSmtp.instances = []
    monkeypatch.setattr(otp_sender.smtplib, "SMTP_SSL", FakeSmtp)
    _email("ssl").send("asha@example.com", "654321")
    assert FakeSmtp.instances[0].tls is False and len(FakeSmtp.instances[0].sent) == 1


def test_email_failure_is_a_friendly_error(monkeypatch):
    def refuse(*a, **k):
        raise smtplib.SMTPConnectError(421, "busy")

    monkeypatch.setattr(otp_sender.smtplib, "SMTP", refuse)
    with pytest.raises(AppError) as err:
        _email().send("asha@example.com", "654321")
    assert err.value.code == "otp_send_failed" and err.value.status_code == 503


# ---- production configuration -------------------------------------------------------------------------------

LIVE = dict(
    env="production",
    jwt_secret="x" * 40,
    otp_hmac_secret="real",
    storage_backend="s3",
    tasks_eager=False,
    ai_provider="claude",
    embedding_provider="openai",
    push_sender="fcm",
    rate_limit_backend="redis",
    whatsapp_sender="meta",
    whatsapp_phone_number_id="1",
    whatsapp_access_token="t",
    whatsapp_template_name="login",
    email_sender="smtp",
    smtp_host="smtp.example.com",
)


@pytest.mark.parametrize(
    "override, problem",
    [
        ({"whatsapp_sender": "console"}, "WHATSAPP_SENDER=meta"),
        ({"whatsapp_access_token": None}, "WHATSAPP_ACCESS_TOKEN"),
        ({"email_sender": "console"}, "EMAIL_SENDER=smtp"),
        ({"smtp_host": None}, "SMTP_HOST"),
        ({"smtp_security": "none"}, "SMTP_SECURITY"),
    ],
)
def test_production_needs_live_whatsapp_and_email(override, problem):
    with pytest.raises(ValueError, match=problem):
        Settings(**(LIVE | override))


# ---- adding a verified email to an account ------------------------------------------------------------------


def test_added_email_signs_in_to_the_same_account(client, otp, login):
    session = login("9876543210")
    auth = session["headers"]
    r = client.post("/api/v1/me/email/request", json={"email": "Asha@Example.com"}, headers=auth)
    assert r.status_code == 200 and r.json()["email"] == "asha@example.com"

    code = otp.codes["asha@example.com"]
    r = client.post("/api/v1/me/email/verify", json={"email": "asha@example.com", "code": code}, headers=auth)
    assert r.status_code == 200
    assert r.json()["email"] == "asha@example.com" and r.json()["phone"] == "+919876543210"

    # The email fallback now opens the phone account, not a new one.
    client.post("/api/v1/auth/otp/request", json={"identifier": "asha@example.com"})
    r = client.post(
        "/api/v1/auth/otp/verify", json={"identifier": "asha@example.com", "code": otp.codes["asha@example.com"]}
    )
    assert r.status_code == 200
    assert r.json()["is_new_user"] is False and r.json()["user"]["id"] == session["user"]["id"]

    # However the user types it at login, it is the same address.
    r = client.post("/api/v1/auth/otp/request", json={"identifier": "  ASHA@example.COM "})
    assert r.json()["identifier"] == "asha@example.com"
    r = client.post(
        "/api/v1/auth/otp/verify", json={"identifier": "ASHA@example.com", "code": otp.codes["asha@example.com"]}
    )
    assert r.status_code == 200 and r.json()["user"]["id"] == session["user"]["id"]


def test_profile_update_cannot_set_the_login_email(client, auth):
    # Only a code sent to the address can put it on an account; otherwise someone could claim another person's email
    # and receive their email logins.
    r = client.patch("/api/v1/me", json={"full_name": "Asha", "email": "victim@example.com"}, headers=auth)
    assert r.status_code in (200, 422)
    assert client.get("/api/v1/me", headers=auth).json()["email"] is None


def test_wrong_code_or_other_email_does_not_add_it(client, otp, auth):
    client.post("/api/v1/me/email/request", json={"email": "asha@example.com"}, headers=auth)
    code = otp.codes["asha@example.com"]
    wrong = "000000" if code != "000000" else "111111"
    r = client.post("/api/v1/me/email/verify", json={"email": "asha@example.com", "code": wrong}, headers=auth)
    assert r.status_code == 400 and r.json()["error"]["code"] == "otp_invalid"
    # The code is bound to the address it was sent to.
    r = client.post("/api/v1/me/email/verify", json={"email": "someone@example.com", "code": code}, headers=auth)
    assert r.status_code == 400
    assert client.get("/api/v1/me", headers=auth).json()["email"] is None


def test_a_code_for_adding_an_email_cannot_sign_in(client, otp, auth):
    client.post("/api/v1/me/email/request", json={"email": "asha@example.com"}, headers=auth)
    r = client.post(
        "/api/v1/auth/otp/verify",
        json={"identifier": "asha@example.com", "code": otp.codes["asha@example.com"], "consent": True},
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "otp_invalid"


def test_another_users_code_cannot_add_the_email(client, otp, login):
    first = login("9876543210")["headers"]
    second = login("9876543211")["headers"]
    client.post("/api/v1/me/email/request", json={"email": "asha@example.com"}, headers=first)
    code = otp.codes["asha@example.com"]
    r = client.post("/api/v1/me/email/verify", json={"email": "asha@example.com", "code": code}, headers=second)
    assert r.status_code == 400


def test_an_email_with_its_own_account_is_refused(client, otp, login):
    # Someone who already used the email fallback before adding the email to their phone account.
    client.post("/api/v1/auth/otp/request", json={"identifier": "asha@example.com"})
    client.post(
        "/api/v1/auth/otp/verify",
        json={"identifier": "asha@example.com", "code": otp.codes["asha@example.com"], "consent": True},
    )
    auth = login("9876543210")["headers"]
    client.post("/api/v1/me/email/request", json={"email": "asha@example.com"}, headers=auth)
    code = otp.codes["asha@example.com"]
    r = client.post("/api/v1/me/email/verify", json={"email": "asha@example.com", "code": code}, headers=auth)
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_in_use"


def test_email_request_validation(client, auth):
    r = client.post("/api/v1/me/email/request", json={"email": "9876543210"}, headers=auth)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_identifier"
    assert client.post("/api/v1/me/email/request", json={"email": "a@b.co"}).status_code == 401
