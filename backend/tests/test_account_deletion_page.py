"""The public account-deletion page that Google Play requires outside the app (/delete-account)."""

from datetime import timedelta

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.security import now_utc
from app.models import AuditLog, User


def _code(client, otp, identifier: str) -> str:
    r = client.post("/api/v1/auth/otp/request", json={"identifier": identifier})
    assert r.status_code == 200, r.text
    return otp.codes[r.json()["identifier"]]


def _delete(client, identifier: str, code: str):
    return client.post("/api/v1/auth/delete-account", json={"identifier": identifier, "code": code})


def test_the_page_is_public_and_cannot_be_framed(client):
    r = client.get("/delete-account")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["x-frame-options"] == "DENY"
    assert "Delete your CapitUp account" in r.text and "/auth/delete-account" in r.text


def test_deleting_from_the_web_closes_the_account_like_the_app(client, otp, login):
    session = login("9876543210")
    code = _code(client, otp, "98765 43210")

    r = _delete(client, "98765 43210", code)

    assert r.status_code == 200, r.text
    assert r.json() == {"status": "scheduled", "days_until_erased": 7}
    # Signed out everywhere: the access token no longer works and the refresh token is revoked.
    assert client.get("/api/v1/me", headers=session["headers"]).status_code == 401
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})
    assert r.status_code == 401
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.phone == "+919876543210"))
        assert user.deletion_requested_at is not None
        logs = db.scalars(
            select(AuditLog).where(AuditLog.user_id == user.id, AuditLog.action == "account_deletion_requested")
        ).all()
        assert len(logs) == 1 and logs[0].meta.get("source") == "web"


def test_no_account_is_created_or_revealed_without_the_code(client, otp):
    _code(client, otp, "9123456780")

    r = _delete(client, "9123456780", "000000" if otp.codes["+919123456780"] != "000000" else "111111")
    assert r.status_code == 400 and r.json()["error"]["code"] == "otp_invalid"

    r = _delete(client, "9123456780", otp.codes["+919123456780"])
    assert r.status_code == 404 and r.json()["error"]["code"] == "account_not_found"
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.phone == "+919123456780")) is None


def test_a_wrong_code_leaves_the_account_alone(client, otp, login):
    session = login("9876543210")
    real = _code(client, otp, "9876543210")

    r = _delete(client, "9876543210", "111111" if real != "111111" else "222222")

    assert r.status_code == 400 and r.json()["error"]["code"] == "otp_invalid"
    assert client.get("/api/v1/me", headers=session["headers"]).status_code == 200


def test_the_code_is_single_use(client, otp, login):
    login("9876543210")
    code = _code(client, otp, "9876543210")
    assert _delete(client, "9876543210", code).status_code == 200

    # The same code can neither delete again nor sign in (which would cancel the deletion).
    assert _delete(client, "9876543210", code).json()["error"]["code"] == "otp_invalid"
    r = client.post("/api/v1/auth/otp/verify", json={"identifier": "9876543210", "code": code, "consent": True})
    assert r.status_code == 400


def test_asking_again_keeps_the_first_date(client, otp, login):
    login("9876543210")
    assert _delete(client, "9876543210", _code(client, otp, "9876543210")).status_code == 200
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.phone == "+919876543210"))
        user.deletion_requested_at = now_utc() - timedelta(days=3)
        db.commit()

    r = _delete(client, "9876543210", _code(client, otp, "9876543210"))

    assert r.status_code == 200 and r.json()["days_until_erased"] == 4


def test_works_with_the_login_email(client, otp):
    code = _code(client, otp, "asha@example.com")
    r = client.post("/api/v1/auth/otp/verify", json={"identifier": "asha@example.com", "code": code, "consent": True})
    assert r.status_code == 200

    r = _delete(client, "Asha@Example.com", _code(client, otp, "asha@example.com"))

    assert r.status_code == 200 and r.json()["days_until_erased"] == 7
