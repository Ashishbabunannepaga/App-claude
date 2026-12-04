from datetime import date, timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.db import SessionLocal
from app.core.security import now_utc
from app.models import Organisation, Policy, User
from tests.gmc_world import (
    build_world,
    make_cert,
    make_group_policy,
    make_master,
    make_member,
    make_org,
    make_user,
)
from tests.test_gmc_crypto import PROD


def test_leads_feed_ignores_employer_provided_cover(client, monkeypatch):
    from app.core.config import get_settings

    token = "l" * 40
    monkeypatch.setattr(get_settings(), "leads_api_token", token)
    with SessionLocal() as db:
        org = make_org(db, "ACME", "Acme Ltd")
        user = make_user(db, "+919222222222", org, "employee", contact_consent_at=now_utc())
        mp = make_master(db, org)
        make_group_policy(db, user, mp)
        db.commit()
    r = client.get("/api/v1/partner/leads", headers={"X-Leads-Token": token}).json()
    assert r["items"][0]["policies"] == []
    # and a retail policy still shows
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.phone == "+919222222222"))
        db.add(
            Policy(
                user_id=u.id,
                policy_type="motor",
                verified=True,
                end_date=date.today() + timedelta(days=40),
                insurer="R",
            )
        )
        db.commit()
    r = client.get("/api/v1/partner/leads", headers={"X-Leads-Token": token}).json()
    assert len(r["items"][0]["policies"]) == 1


def test_inactive_organisation_is_rejected(client):
    w = build_world()
    with SessionLocal() as db:
        db.get(Organisation, w.org_a.id).status = "inactive"
        db.commit()
    assert client.get("/api/v1/org/certificates", headers=w.h["emp_a1"]).status_code == 403
    assert client.get("/api/v1/org/members", headers=w.h["hr_a"]).status_code == 403
    assert client.get("/api/v1/org/members", headers=w.h["hr_b"]).status_code == 200


def test_org_role_requires_organisation_check():
    with SessionLocal() as db:
        db.add(User(phone="+919333333333"))
        db.flush()
        db.execute(text("UPDATE users SET org_role = 'hr_admin' WHERE phone = '+919333333333'"))
        with pytest.raises(IntegrityError):
            db.flush()
            db.commit()


def test_certificate_cannot_mix_organisations():
    w = build_world()
    with SessionLocal() as db:
        with pytest.raises(IntegrityError):
            # org A's member under org B's master policy, labelled as org B
            make_cert(db, w.org_b, w.mp_b, w.m_a1)
            db.commit()
        db.rollback()
        with pytest.raises(IntegrityError):
            make_cert(db, w.org_a, w.mp_b, make_member(db, w.org_a, "A9", "Fake Nine"))
            db.commit()


def test_one_user_cannot_be_two_members_of_an_organisation():
    w = build_world()
    with SessionLocal() as db:
        with pytest.raises(IntegrityError):
            make_member(db, w.org_a, "A7", "Fake Seven", user=w.emp_a1)
            db.commit()


def test_staging_refuses_dev_pii_keys_and_prod_needs_distinct_keys():
    good = dict(pii_encryption_key=Fernet.generate_key().decode(), pii_hmac_key="h" * 40)
    with pytest.raises(ValueError, match="PII_ENCRYPTION_KEY"):
        Settings(env="staging", pii_hmac_key="h" * 40)
    with pytest.raises(ValueError, match="PII_HMAC_KEY"):
        Settings(env="staging", pii_encryption_key=good["pii_encryption_key"])
    assert Settings(env="staging", **good).env == "staging"
    with pytest.raises(ValueError, match="all be different"):
        Settings(**{**PROD, "jwt_secret": "h" * 40}, **good)
    assert Settings(**PROD, **good).env == "production"
