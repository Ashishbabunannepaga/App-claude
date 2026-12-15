"""WhatsApp OTP (with SMS fallback) and the opt-in AI consent: no cloud AI call happens without it."""

import httpx
import pytest

from app.ai.consent_guard import AIConsentRequired, assert_cloud_ai_allowed, cloud_ai_blocked
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import AppError
from app.models import AuditLog, Document, Policy, PolicyChunk, User
from app.services import auth_service
from app.services.otp_sender import FallbackOtpSender, Msg91OtpSender, WhatsAppOtpSender, get_otp_sender
from tests.conftest import make_pdf

# ---- WhatsApp OTP ----------------------------------------------------------------------------------------


def _wa() -> WhatsAppOtpSender:
    return WhatsAppOtpSender("tok", "1234567890", "capitup_login_otp", "en", "v21.0")


def test_whatsapp_payload_is_an_authentication_template_with_the_code_in_body_and_button():
    p = _wa().payload("+919876543210", "482913")
    assert p["to"] == "919876543210" and p["type"] == "template"
    assert p["template"]["name"] == "capitup_login_otp"
    body, button = p["template"]["components"]
    assert body["parameters"][0]["text"] == "482913"
    assert button["sub_type"] == "url" and button["parameters"][0]["text"] == "482913"


def test_whatsapp_send_posts_to_the_cloud_api_and_reports_the_channel(monkeypatch):
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, auth=headers["Authorization"], json=json)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    assert _wa().send("+919876543210", "111222") == "whatsapp"
    assert seen["url"] == "https://graph.facebook.com/v21.0/1234567890/messages"
    assert seen["auth"] == "Bearer tok"


def test_whatsapp_failure_falls_back_to_sms_with_the_same_code(monkeypatch):
    calls = []

    def fake_post(url, headers=None, json=None, params=None, timeout=None):
        calls.append(url)
        if "facebook" in url:
            return httpx.Response(400, request=httpx.Request("POST", url))
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    sender = FallbackOtpSender(_wa(), Msg91OtpSender("k", "t"))
    assert sender.send("+919876543210", "333444") == "sms"
    assert "facebook" in calls[0] and "facebook" not in calls[1]


def test_whatsapp_rejects_email_and_does_not_fall_back(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("no request for an email identifier"))
    with pytest.raises(AppError) as e:
        FallbackOtpSender(_wa(), Msg91OtpSender("k", "t")).send("a@example.test", "1")
    assert e.value.code == "email_login_unavailable"


def test_get_otp_sender_builds_whatsapp_with_sms_fallback(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "otp_sender", "whatsapp")
    monkeypatch.setattr(s, "whatsapp_access_token", "tok")
    monkeypatch.setattr(s, "whatsapp_phone_number_id", "123")
    monkeypatch.setattr(s, "msg91_auth_key", "k")
    monkeypatch.setattr(s, "msg91_template_id", "t")
    assert isinstance(get_otp_sender(), FallbackOtpSender)
    monkeypatch.setattr(s, "otp_fallback_sms", False)
    assert isinstance(get_otp_sender(), WhatsAppOtpSender)
    monkeypatch.setattr(s, "whatsapp_access_token", None)
    with pytest.raises(RuntimeError):
        get_otp_sender()


def test_otp_request_tells_the_app_which_channel_was_used(client, monkeypatch):
    class WaSender:
        channel = "whatsapp"

        def send(self, identifier, code):
            return "whatsapp"

    monkeypatch.setattr(auth_service, "get_otp_sender", lambda: WaSender())
    r = client.post("/api/v1/auth/otp/request", json={"identifier": "9876543210"})
    assert r.status_code == 200 and r.json()["channel"] == "whatsapp"


# ---- AI consent ------------------------------------------------------------------------------------------


@pytest.fixture
def cloud_spy(monkeypatch):
    """Count every call that could reach a cloud model: the gateway, the embedder, and vision OCR."""
    from app.ai import gateway as gw
    from app.processing import pipeline, text_extraction
    from app.services import qa_service

    calls: list[str] = []
    for name in ("extract_policy", "summarise", "answer_question"):
        real = getattr(gw.AIGateway, name)

        def wrapper(self, *a, _real=real, _name=name, **k):
            calls.append(_name)
            return _real(self, *a, **k)

        monkeypatch.setattr(gw.AIGateway, name, wrapper)

    class CountingEmbedder:
        def embed(self, texts):
            calls.append("embed")
            return [[0.0] * get_settings().embedding_dim for _ in texts]

        def embed_query(self, text):
            calls.append("embed_query")
            return [0.0] * get_settings().embedding_dim

    monkeypatch.setattr(pipeline, "get_embedder", lambda: CountingEmbedder())
    monkeypatch.setattr(qa_service, "get_embedder", lambda: CountingEmbedder())
    monkeypatch.setattr(text_extraction, "_vision_ocr", lambda *a, **k: calls.append("vision") or "")
    return calls


def _upload(client, headers) -> dict:
    r = client.post("/api/v1/documents", files={"file": ("p.pdf", make_pdf(), "application/pdf")}, headers=headers)
    assert r.status_code == 201, r.text
    return client.get(f"/api/v1/documents/{r.json()['id']}", headers=headers).json()


def test_new_accounts_start_without_ai_consent(client, login):
    me = client.get("/api/v1/me", headers=login(ai=False)["headers"]).json()
    assert me["ai_consent"] is False and me["ai_consent_at"] is None


def test_upload_without_consent_makes_zero_cloud_ai_calls_and_keeps_no_chunks(client, login, cloud_spy):
    h = login(ai=False)["headers"]
    doc = _upload(client, h)
    assert doc["status"] == "extracted" and doc["policy_id"]
    assert cloud_spy == []
    with SessionLocal() as db:
        assert db.query(PolicyChunk).filter(PolicyChunk.policy_id == doc["policy_id"]).count() == 0
        assert db.get(Policy, doc["policy_id"]).ai_analysed_at is None
    policy = client.get(f"/api/v1/policies/{doc['policy_id']}", headers=h).json()
    assert policy["ai_analysed_at"] is None and policy["insurer"]  # the local reading still found the basics


def test_summary_and_ask_need_consent(client, login, cloud_spy):
    h = login(ai=False)["headers"]
    pid = _upload(client, h)["policy_id"]
    for r in (
        client.get(f"/api/v1/policies/{pid}/summary", headers=h),
        client.post(f"/api/v1/policies/{pid}/ask", json={"question": "Is maternity covered?"}, headers=h),
        client.post(f"/api/v1/policies/{pid}/analyse", headers=h),
    ):
        assert r.status_code == 403 and r.json()["error"]["code"] == "ai_consent_required"
    assert cloud_spy == []


def test_consent_then_analyse_runs_ai_and_is_audited(client, login, cloud_spy):
    h = login(ai=False)["headers"]
    pid = _upload(client, h)["policy_id"]
    me = client.patch("/api/v1/me", json={"ai_consent": True}, headers=h).json()
    assert me["ai_consent"] is True and me["ai_consent_at"]
    r = client.post(f"/api/v1/policies/{pid}/analyse", headers=h)
    assert r.status_code == 200 and r.json()["status"] in ("processing", "ready")
    assert "extract_policy" in cloud_spy and "embed" in cloud_spy
    assert client.get(f"/api/v1/policies/{pid}", headers=h).json()["ai_analysed_at"]
    assert client.post(f"/api/v1/policies/{pid}/ask", json={"question": "Room rent?"}, headers=h).status_code == 200
    with SessionLocal() as db:
        actions = {a.action for a in db.query(AuditLog).all()}
        assert {"ai_consent_granted", "policy_ai_analysis"} <= actions


def test_withdrawing_consent_stops_ai_again(client, login, cloud_spy):
    body = login()
    h = body["headers"]
    pid = _upload(client, h)["policy_id"]
    assert client.patch("/api/v1/me", json={"ai_consent": False}, headers=h).json()["ai_consent"] is False
    cloud_spy.clear()
    r = client.post(f"/api/v1/policies/{pid}/ask", json={"question": "Is room rent capped?"}, headers=h)
    assert r.status_code == 403
    _upload(client, h)
    assert cloud_spy == []
    with SessionLocal() as db:
        user = db.query(User).filter(User.id == body["user"]["id"]).one()
        assert user.ai_consent_withdrawn_at is not None
        assert db.query(AuditLog).filter(AuditLog.action == "ai_consent_withdrawn").count() == 1


def test_the_guard_blocks_cloud_calls_inside_a_blocked_block():
    from app.ai.gateway import get_ai_gateway

    assert_cloud_ai_allowed()
    with cloud_ai_blocked():
        with pytest.raises(AIConsentRequired):
            get_ai_gateway().extract_policy("Policy text")
        with pytest.raises(AIConsentRequired):
            assert_cloud_ai_allowed()
    assert_cloud_ai_allowed()


def test_document_rows_exist_for_unconsented_uploads(client, login):
    h = login(ai=False)["headers"]
    doc = _upload(client, h)
    with SessionLocal() as db:
        assert db.get(Document, doc["id"]) is not None
