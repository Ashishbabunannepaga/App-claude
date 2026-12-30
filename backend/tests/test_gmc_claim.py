"""Fetch your company (GMC) cover: search, claim, lockouts, e-cards and the analysis. Synthetic data only."""

from datetime import date

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.crypto import encrypt_pii, normalise_phone, pii_hash
from app.core.db import SessionLocal
from app.models import AuditLog, GmcClaimAttempt, MasterPolicy, Member, Organisation, Policy, User
from tests.gmc_world import build_world, make_cert

DOB = date(1990, 5, 17)
CLAIMANT_PHONE = "9811111111"


@pytest.fixture
def world():
    return build_world()


def _member(org, employee_id, name, dob=DOB, phone=None, uhid="UHID-SYN-0001", status="active"):
    with SessionLocal() as db:
        m = Member(
            organisation_id=org.id,
            employee_id=employee_id,
            full_name=name,
            date_of_birth=dob,
            phone_enc=encrypt_pii(normalise_phone(phone)),
            phone_hash=pii_hash(normalise_phone(phone)),
            uhid_enc=encrypt_pii(uhid),
            status=status,
        )
        db.add(m)
        db.flush()
        mp = db.scalars(select(MasterPolicy).where(MasterPolicy.organisation_id == org.id)).first()
        make_cert(db, org, mp, m)
        db.commit()
        db.refresh(m)
        db.expunge(m)
        return m


@pytest.fixture
def claimant(login, world):
    """Signs in before the roster entry exists, so nothing is linked at login."""
    return login(CLAIMANT_PHONE, ai=False)


def _claim(client, h, org, emp="Z9", dob=DOB):
    return client.post(
        "/api/v1/gmc/claim",
        json={"organisation_id": str(org.id), "employee_id": emp, "date_of_birth": dob.isoformat()},
        headers=h,
    )


# ---- company search --------------------------------------------------------------------------------------


def test_company_search_needs_three_letters_and_lists_active_companies_only(client, world, claimant):
    h = claimant["headers"]
    assert client.get("/api/v1/gmc/companies?q=ac", headers=h).json() == []
    assert [c["name"] for c in client.get("/api/v1/gmc/companies?q=acm", headers=h).json()] == ["Acme Ltd"]
    with SessionLocal() as db:
        db.get(Organisation, world.org_b.id).status = "inactive"
        db.commit()
    assert client.get("/api/v1/gmc/companies?q=Beta", headers=h).json() == []
    assert client.get("/api/v1/gmc/companies?q=%25%25%25", headers=h).json() == []  # wildcards are literal
    assert client.get("/api/v1/gmc/companies?q=acm").status_code == 401


# ---- the claim -------------------------------------------------------------------------------------------


def test_matching_details_link_the_cover_and_create_the_group_policy(client, world, claimant):
    _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    r = _claim(client, h, world.org_a, emp=" z9 ")  # spaces and case don't matter
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["organisation_name"] == "Acme Ltd" and len(body["policy_ids"]) == 1
    status = client.get("/api/v1/gmc/status", headers=h).json()
    assert status["linked"] and status["organisation_name"] == "Acme Ltd"
    policy = client.get(f"/api/v1/policies/{body['policy_ids'][0]}", headers=h).json()
    assert policy["policy_kind"] == "group" and policy["insurer"] == "Test Insurer"
    with SessionLocal() as db:
        user = db.query(User).filter(User.id == claimant["user"]["id"]).one()
        assert user.organisation_id == world.org_a.id and user.org_role == "employee"
        assert db.query(AuditLog).filter(AuditLog.action == "gmc_claimed").count() == 1


def test_claiming_twice_is_harmless(client, world, claimant):
    _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    first = _claim(client, h, world.org_a).json()
    again = _claim(client, h, world.org_a)
    assert again.status_code == 200 and again.json()["policy_ids"] == first["policy_ids"]
    with SessionLocal() as db:
        assert db.query(Policy).filter(Policy.user_id == claimant["user"]["id"]).count() == 1


def test_every_mismatch_gives_the_same_answer(client, world, claimant, login):
    _member(world.org_a, "Z9", "Zoya Fake")
    _member(world.org_a, "P1", "Pia Fake", phone="9822222222")  # on the roster with another mobile
    other = login("9833333333", ai=False)["headers"]
    _member(world.org_a, "T1", "Tara Fake")
    assert _claim(client, other, world.org_a, emp="T1").status_code == 200  # T1 now belongs to someone else

    h = claimant["headers"]
    with SessionLocal() as db:
        unknown_org = Organisation(code="GONE", name="Gone Ltd", status="inactive")
        db.add(unknown_org)
        db.commit()
        db.refresh(unknown_org)
    answers = [
        _claim(client, h, unknown_org),  # company not active
        _claim(client, h, world.org_a, emp="NOPE"),  # no such employee
        _claim(client, h, world.org_a, dob=date(1991, 5, 17)),  # wrong birthday
        _claim(client, h, world.org_a, emp="P1"),  # roster mobile differs from the verified one
    ]
    bodies = {(r.status_code, r.text) for r in answers}
    assert len(bodies) == 1, bodies
    status, text = bodies.pop()
    assert status == 400 and "gmc_claim_no_match" in text
    # a cover already claimed by another account looks the same, from a fresh account
    h2 = login("9844444444", ai=False)["headers"]
    taken = _claim(client, h2, world.org_a, emp="T1", dob=DOB)
    assert (taken.status_code, taken.text) == (status, text)


def test_phone_check_can_be_switched_off(client, world, claimant, monkeypatch):
    _member(world.org_a, "P1", "Pia Fake", phone="9822222222")
    monkeypatch.setattr(get_settings(), "gmc_claim_phone_check", "off")
    assert _claim(client, claimant["headers"], world.org_a, emp="P1").status_code == 200


def test_a_roster_entry_with_the_same_mobile_matches(client, world, claimant):
    _member(world.org_a, "S1", "Sam Fake", phone=CLAIMANT_PHONE)
    assert _claim(client, claimant["headers"], world.org_a, emp="S1").status_code == 200


def test_five_failures_lock_the_account_for_a_day_even_with_correct_details(client, world, claimant):
    _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    codes = [_claim(client, h, world.org_a, emp=f"BAD{i}").status_code for i in range(5)]
    assert codes == [400, 400, 400, 400, 429]
    locked = _claim(client, h, world.org_a)
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "gmc_claim_locked"
    status = client.get("/api/v1/gmc/status", headers=h).json()
    assert status["locked"] and status["attempts_left"] == 0 and not status["linked"]


def test_ten_failures_on_one_roster_entry_lock_it_across_accounts(client, world, claimant, login):
    _member(world.org_a, "Z9", "Zoya Fake")
    for n in range(5):
        h = login(f"98555555{n:02d}", ai=False)["headers"]
        for _ in range(2):
            assert _claim(client, h, world.org_a, dob=date(1980, 1, 1)).status_code == 400
    r = _claim(client, claimant["headers"], world.org_a)
    assert r.status_code == 400 and r.json()["error"]["code"] == "gmc_claim_no_match"
    with SessionLocal() as db:
        assert db.query(Member).filter(Member.employee_id == "Z9").one().user_id is None
        reasons = [a.reason for a in db.query(GmcClaimAttempt).all()]
        assert reasons.count("member_locked") == 1


def test_attempts_store_no_typed_details(client, world, claimant):
    _claim(client, claimant["headers"], world.org_a, emp="SECRET-ID-123")
    with SessionLocal() as db:
        attempt = db.query(GmcClaimAttempt).one()
        cols = {c.name: getattr(attempt, c.name) for c in GmcClaimAttempt.__table__.columns}
        assert "SECRET" not in repr(cols)
        assert "SECRET" not in repr([a.meta for a in db.query(AuditLog).all()])


def test_an_account_in_another_company_cannot_claim(client, world):
    _member(world.org_a, "Z9", "Zoya Fake")
    r = _claim(client, world.h["emp_b1"], world.org_a)
    assert r.status_code == 409 and r.json()["error"]["code"] == "gmc_other_company"


def test_another_companys_employee_id_does_not_match(client, world, claimant):
    r = _claim(client, claimant["headers"], world.org_a, emp="B1")  # B1 exists, but in Beta
    assert r.status_code == 400


# ---- e-cards, analysis, read-only --------------------------------------------------------------------------


def test_ecards_show_only_your_own_cover(client, world, claimant):
    _member(world.org_a, "Z9", "Zoya Fake", uhid="UHID-SYN-7777")
    h = claimant["headers"]
    assert client.get("/api/v1/gmc/ecards", headers=h).json() == []
    _claim(client, h, world.org_a)
    cards = client.get("/api/v1/gmc/ecards", headers=h).json()
    assert len(cards) == 1
    card = cards[0]
    assert card["member_name"] == "Zoya Fake" and card["uhid"] == "UHID-SYN-7777"
    assert card["organisation_name"] == "Acme Ltd" and card["policy_number"] == "GMC/001"
    assert not any("url" in k or "file" in k for k in card)  # no wording or document goes out with the card
    names = {c["member_name"] for c in client.get("/api/v1/gmc/ecards", headers=world.h["emp_a2"]).json()}
    assert names == {"Arun Fake"}
    assert client.get("/api/v1/gmc/ecards", headers=world.h["retail"]).json() == []
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "gmc_ecard_viewed").count() >= 1


def test_analysis_is_rule_based_and_tenant_scoped(client, world, claimant):
    _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    pid = _claim(client, h, world.org_a).json()["policy_ids"][0]
    a = client.get(f"/api/v1/gmc/policies/{pid}/analysis", headers=h)
    assert a.status_code == 200, a.text
    body = a.json()
    assert body["organisation_name"] == "Acme Ltd" and body["ai_available"] is False
    assert any(f["label"] == "Sum insured" for f in body["facts"]) and body["disclaimer"]
    for other in ("emp_a2", "emp_b1", "retail"):
        assert client.get(f"/api/v1/gmc/policies/{pid}/analysis", headers=world.h[other]).status_code == 404
    with SessionLocal() as db:
        a2 = db.query(Policy).filter(Policy.user_id == world.emp_a2.id).one().id
    assert client.get(f"/api/v1/gmc/policies/{a2}/analysis", headers=h).status_code == 404


def test_group_cover_is_read_only_and_has_no_document(client, world, claimant):
    _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    pid = _claim(client, h, world.org_a).json()["policy_ids"][0]
    assert client.get(f"/api/v1/policies/{pid}", headers=h).json()["document_id"] is None
    for r in (
        client.patch(f"/api/v1/policies/{pid}", json={"insurer": "Changed"}, headers=h),
        client.post(f"/api/v1/policies/{pid}/confirm", json={}, headers=h),
        client.delete(f"/api/v1/policies/{pid}", headers=h),
    ):
        assert r.status_code == 409 and r.json()["error"]["code"] == "group_policy_read_only"


def test_feature_flags_are_off_until_the_integrations_exist(client, claimant):
    flags = client.get("/api/v1/features", headers=claimant["headers"]).json()
    assert flags["gmc_claim"] is True
    assert not (flags["gmail_import"] or flags["digilocker"] or flags["email_forward_import"])


def test_two_accounts_racing_for_one_employee_only_one_wins(client, world, claimant, login):
    """Both claims arrive together with the right details: the row lock lets exactly one account take it."""
    import threading
    import uuid

    from app.core.errors import AppError
    from app.services.gmc_claim import claim_cover

    _member(world.org_a, "R1", "Ravi Fake")
    rival = login("9844444444", ai=False)
    user_ids = [uuid.UUID(claimant["user"]["id"]), uuid.UUID(rival["user"]["id"])]
    gate = threading.Barrier(2)
    results: list[str] = []

    def attempt(uid):
        with SessionLocal() as db:
            user = db.get(User, uid)
            gate.wait()
            try:
                claim_cover(db, user, world.org_a.id, "R1", DOB, ip=None)
                results.append("won")
            except AppError as e:
                results.append(e.code)

    threads = [threading.Thread(target=attempt, args=(u,)) for u in user_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(results) == ["gmc_claim_no_match", "won"]


def test_ask_answers_a_company_cover_from_its_terms(client, world, claimant):
    """The wording stays with the employer, so a company cover has no document text. Ask must still answer from
    the terms that apply to the member, and say where the answer came from."""
    _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    pid = _claim(client, h, world.org_a).json()["policy_ids"][0]
    client.patch("/api/v1/me", json={"ai_consent": True}, headers=h)
    r = client.post(f"/api/v1/policies/{pid}/ask", json={"question": "What is the sum insured?"}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answerable"] is True and "Sum insured" in body["answer"]
    assert body["citations"][0]["section"] == "Your employer's policy details" and body["citations"][0]["page"] is None
    nothing = client.post(f"/api/v1/policies/{pid}/ask", json={"question": "Is bariatric surgery paid?"}, headers=h)
    assert nothing.json()["answerable"] is False


# ---- a family listed under one employee number -----------------------------------------------------------


def _family(org):
    with SessionLocal() as db:
        mp = db.scalars(select(MasterPolicy).where(MasterPolicy.organisation_id == org.id)).first()
        ids = {}
        for key, name, dob, relation in (
            ("Z9_U1_T1", "Zed Self", DOB, "self"),
            ("Z9_U2_T1", "Zed Spouse", date(1992, 1, 2), "spouse"),
            ("Z9_U3_T1", "Zed Twin", DOB, "child"),
        ):
            m = Member(organisation_id=org.id, employee_id=key, employee_number="Z9", full_name=name, date_of_birth=dob)
            db.add(m)
            db.flush()
            make_cert(db, org, mp, m, relation=relation)
            ids[relation] = m.id
        db.commit()
    return ids


@pytest.mark.parametrize("dob,who", [(DOB, "self"), (date(1992, 1, 2), "spouse")])
def test_the_date_of_birth_says_which_family_member_is_claiming(client, world, claimant, dob, who):
    ids = _family(world.org_a)
    r = _claim(client, claimant["headers"], world.org_a, dob=dob)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        linked = db.scalars(select(Member.id).where(Member.user_id == claimant["user"]["id"])).all()
    assert linked == [ids[who]]  # same birthday as the employee: the employee wins


@pytest.mark.parametrize("employee_phone,status", [(CLAIMANT_PHONE, 200), ("9822222222", 400)])
def test_a_relative_without_a_mobile_is_checked_against_the_employees(client, world, claimant, employee_phone, status):
    ids = _family(world.org_a)
    with SessionLocal() as db:
        db.get(Member, ids["self"]).phone_hash = pii_hash(normalise_phone(employee_phone))
        db.commit()
    r = _claim(client, claimant["headers"], world.org_a, dob=date(1992, 1, 2))
    assert (r.status_code == 200) == (status == 200), r.text


# ---- the claimed number as a retail lead -----------------------------------------------------------------

LEADS = "l" * 40


@pytest.fixture
def lead(client, monkeypatch, claimant):
    monkeypatch.setattr(get_settings(), "leads_api_token", LEADS)

    def _get():
        r = client.get("/api/v1/partner/leads", params={"limit": 200}, headers={"X-Leads-Token": LEADS})
        return next((i for i in r.json()["items"] if i["app_user_id"] == claimant["user"]["id"]), None)

    return _get


def _own_policy(client, h):
    body = {"policy_type": "motor", "insurer": "Made-up General", "end_date": "2027-06-30"}
    assert client.post("/api/v1/policies", json=body, headers=h).status_code == 201


def test_a_claimed_number_becomes_a_lead_only_with_consent_and_never_for_company_cover(client, world, claimant, lead):
    _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    assert _claim(client, h, world.org_a).status_code == 200
    assert lead() is None  # company cover alone, no consent
    _own_policy(client, h)
    assert lead() is None  # a personal policy, still no consent
    assert client.patch("/api/v1/me", json={"contact_consent": True}, headers=h).status_code == 200
    got = lead()
    assert got["phone"].endswith(CLAIMANT_PHONE) and got["employer"] == "Acme Ltd" and got["employee_id"] == "Z9"
    assert [p["insurer"] for p in got["policies"]] == ["Made-up General"]  # never the company's policy
    assert client.patch("/api/v1/me", json={"contact_consent": False}, headers=h).status_code == 200
    gone = lead()
    assert gone["status"] == "withdrawn" and gone["phone"] is None and gone["employer"] is None


def test_admin_can_release_a_wrong_claim(client, world, claimant, monkeypatch):
    member = _member(world.org_a, "Z9", "Zoya Fake")
    h = claimant["headers"]
    assert _claim(client, h, world.org_a).status_code == 200
    monkeypatch.setattr(get_settings(), "admin_api_token", "a" * 40)
    url = f"/api/v1/admin/organisations/{world.org_a.id}/members/{member.id}/release"
    other = f"/api/v1/admin/organisations/{world.org_b.id}/members/{member.id}/release"
    assert client.post(url, headers={"X-Admin-Token": "wrong"}).status_code == 403
    assert client.post(other, headers={"X-Admin-Token": "a" * 40}).status_code == 404
    assert client.post(url, headers={"X-Admin-Token": "a" * 40}).json() == {"released": True}
    with SessionLocal() as db:
        assert db.get(Member, member.id).user_id is None
        assert (
            not db.query(Policy).filter(Policy.user_id == claimant["user"]["id"], Policy.policy_kind == "group").count()
        )
    assert client.get("/api/v1/gmc/status", headers=h).json()["linked"] is False
    assert _claim(client, h, world.org_a).status_code == 200  # the entry is free to claim again


def test_staff_see_the_claimants_number_masked_and_the_employer_does_not(client, world, claimant, monkeypatch):
    _member(world.org_a, "Z9", "Zoya Fake")
    assert _claim(client, claimant["headers"], world.org_a).status_code == 200
    monkeypatch.setattr(get_settings(), "admin_api_token", "a" * 40)
    url = f"/api/v1/admin/organisations/{world.org_a.id}/members"
    rows = client.get(url, headers={"X-Admin-Token": "a" * 40}).json()
    mine = next(r for r in rows if r["employee_id"] == "Z9")
    assert mine["app_phone_masked"].endswith(CLAIMANT_PHONE[-2:]) and CLAIMANT_PHONE not in mine["app_phone_masked"]
    assert all(r["app_phone_masked"] is None for r in rows if not r["linked"])
