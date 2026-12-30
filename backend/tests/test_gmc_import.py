import json
import logging
import os

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError

from app.core.crypto import decrypt_pii
from app.core.db import SessionLocal
from app.models import AuditLog, Certificate, MasterPolicy, Member, Organisation, Policy, User
from app.scripts.import_dhairya import employee_number, open_source, run_import
from app.scripts.import_dhairya import main as import_main
from app.services.gmc import link_user_at_login
from tests.gmc_world import SOURCE_KEY, make_user, source_encrypt

SRC_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://insure:insure@localhost:5432/insure_test")
SCHEMA = "dhairya_src"

PHONE_1, PHONE_2 = "9000000031", "9000000032"
EMAIL_1, UHID_1, NAME_1 = "sita.fake@example.test", "UHID-FAKE-7781", "Sita Syntheticname"
NAME_2 = "Ravi Syntheticname"

DDL = f"""
CREATE SCHEMA {SCHEMA};
SET search_path = {SCHEMA};
CREATE TABLE "Tenant" (id text PRIMARY KEY, code text UNIQUE, name text, "corporateGroup" text,
  "gstNumber" text, status text);
CREATE TABLE "Policy" (id text PRIMARY KEY, "tenantId" text, "policyNumber" text, "policyName" text, "insurerName" text,
  "tpaName" text, "startDate" timestamp, "endDate" timestamp, status text,
  "baseSumInsured" float8, "benefitsJson" jsonb);
CREATE TABLE "PolicyRule" (id text PRIMARY KEY, "policyId" text, "ruleKey" text, "ruleValue" jsonb,
  "isActive" boolean);
CREATE TABLE "MemberIdentity" (id text PRIMARY KEY, "tenantId" text, "employeeId" text, uhid text, name text,
  dob timestamp, gender text, email text, phone text);
CREATE TABLE "ActiveRegistry" (id text PRIMARY KEY, "tenantId" text, "policyId" text, "identityId" text,
  relationship text, status text, "sumInsured" float8, doj timestamp, dos timestamp);
"""

BENEFITS = {
    "roomRentLimit": "1% of SI for normal room, 2% for ICU",
    "coPayment": "10% co-pay on parents only",
    "pedWaiting": "Waived from day one",
    "first30DaysWaiting": "Waived",
    "maternityWaiting": "9 months",
}


def seed(conn, *, tenant="T1", code="ACME", pii_key=SOURCE_KEY, policy_no="P-1", status="ACTIVE"):
    def run(sql, **p):
        conn.execute(text(sql), p)

    run("INSERT INTO \"Tenant\" VALUES (:i, :c, :n, 'Group', 'GST1', 'active')", i=tenant, c=code, n=f"{code} Ltd")
    run(
        "INSERT INTO \"Policy\" VALUES (:i, :t, :pn, 'Plan', 'Test Insurer', 'TPA', '2026-04-01', '2027-03-31',"
        " 'active', 500000, CAST(:b AS jsonb))",
        i=f"{tenant}-pol",
        t=tenant,
        pn=policy_no,
        b=json.dumps(BENEFITS),
    )
    for ident, emp, name, phone, email, uhid, rel in (
        (f"{tenant}-m1", "E001", NAME_1, PHONE_1, EMAIL_1, UHID_1, "Self"),
        (f"{tenant}-m2", "E002", NAME_2, PHONE_2, None, None, "Employee"),
    ):
        run(
            "INSERT INTO \"MemberIdentity\" VALUES (:i, :t, :e, :u, :n, '1990-01-01', 'F', :em, :ph)",
            i=ident,
            t=tenant,
            e=emp,
            n=name,
            em=email,
            u=source_encrypt(uhid, pii_key) if uhid else None,
            ph=source_encrypt(phone, pii_key),
        )
        run(
            "INSERT INTO \"ActiveRegistry\" VALUES (:i, :t, :p, :m, :r, :s, 300000, '2026-04-01', NULL)",
            i=f"{ident}-reg",
            t=tenant,
            p=f"{tenant}-pol",
            m=ident,
            r=rel,
            s=status,
        )


@pytest.fixture
def source():
    eng = create_engine(SRC_URL)
    with eng.begin() as c:
        c.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        c.exec_driver_sql(DDL)
    with eng.begin() as c:
        c.execute(text(f"SET search_path = {SCHEMA}"))
        seed(c)
    conn = open_source(SRC_URL, search_path=SCHEMA)
    yield conn
    conn.close()
    with eng.begin() as c:
        c.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
    eng.dispose()


def counts(db) -> dict:
    return {
        m.__tablename__: db.scalar(select(func.count()).select_from(m))
        for m in (Organisation, MasterPolicy, Member, Certificate, Policy)
    }


def src_write(sql: str, **p):
    eng = create_engine(SRC_URL)
    with eng.begin() as c:
        c.execute(text(f"SET search_path = {SCHEMA}"))
        c.execute(text(sql), p)
    eng.dispose()


def do_import(source, apply=True, **kw):
    with SessionLocal() as db:
        return run_import(source, db, kw.pop("code", "ACME"), apply=apply, source_key=kw.pop("key", SOURCE_KEY), **kw)


def test_dry_run_writes_nothing(source):
    report = do_import(source, apply=False)
    with SessionLocal() as db:
        assert set(counts(db).values()) == {0}
    d = report.as_dict()
    assert d["mode"] == "dry-run" and d["counts"]["members_new"] == 2 and d["counts"]["certificates_new"] == 2


def test_apply_creates_org_policy_members_certificates(source):
    report = do_import(source)
    with SessionLocal() as db:
        c = counts(db)
        assert (c["organisations"], c["master_policies"], c["members"], c["certificates"]) == (1, 1, 2, 2)
        mp = db.scalar(select(MasterPolicy))
        assert mp.room_rent_pct_si == 1 and mp.copay_pct == 10 and mp.waiting_periods["ped_months"] == 0
        assert mp.waiting_periods["maternity_months"] == 9 and mp.benefits["coPayment"].startswith("10%")
        rel = {c.relation for c in db.scalars(select(Certificate))}
        assert rel == {"self"}  # "Self" and "Employee" both map to self
    assert report.as_dict()["counts"]["users_unlinked"] == 2


def test_apply_twice_is_idempotent(source):
    do_import(source)
    with SessionLocal() as db:
        before = counts(db)
        ids = {r.id for r in db.scalars(select(Member))}
        stamp = {m.id: m.updated_at for m in db.scalars(select(Member))}
    report = do_import(source)
    with SessionLocal() as db:
        assert counts(db) == before
        assert {r.id for r in db.scalars(select(Member))} == ids
        assert {m.id: m.updated_at for m in db.scalars(select(Member))} == stamp  # nothing rewritten
    c = report.as_dict()["counts"]
    assert not [k for k in c if k.endswith("_new") or k.endswith("_updated")], c


def test_changed_source_updates_in_place(source):
    do_import(source)
    src_write('UPDATE "Policy" SET "policyName" = \'Renamed plan\', "tpaName" = \'New TPA\'')
    src_write('UPDATE "ActiveRegistry" SET "sumInsured" = 400000 WHERE id = \'T1-m1-reg\'')
    report = do_import(source)
    with SessionLocal() as db:
        mp = db.scalar(select(MasterPolicy))
        assert mp.policy_name == "Renamed plan" and mp.tpa_name == "New TPA"
        assert counts(db)["master_policies"] == 1
    c = report.as_dict()["counts"]
    assert c["master_policies_updated"] == 1 and c["certificates_updated"] == 1


def test_same_policy_number_different_start_date_creates_new_master_policy(source):
    do_import(source)
    src_write(
        'INSERT INTO "Policy" SELECT \'T1-pol2\', "tenantId", "policyNumber", "policyName", "insurerName", "tpaName",'
        " '2027-04-01', '2028-03-31', status, \"baseSumInsured\", \"benefitsJson\" FROM \"Policy\" WHERE id = 'T1-pol'"
    )
    do_import(source)
    with SessionLocal() as db:
        assert counts(db)["master_policies"] == 2


def test_same_employee_id_in_two_orgs_stays_separate(source):
    src_write("SET LOCAL search_path = " + SCHEMA)  # no-op, keeps helper symmetrical
    eng = create_engine(SRC_URL)
    with eng.begin() as c:
        c.execute(text(f"SET search_path = {SCHEMA}"))
        seed(c, tenant="T2", code="BETA", policy_no="P-2")
    eng.dispose()
    do_import(source)
    do_import(source, code="BETA")
    with SessionLocal() as db:
        assert counts(db)["members"] == 4
        per_org = db.execute(select(Member.organisation_id, func.count()).group_by(Member.organisation_id)).all()
        assert sorted(n for _, n in per_org) == [2, 2]


def test_source_connection_is_read_only(source):
    with pytest.raises(DBAPIError):
        source.execute(text('DELETE FROM "Tenant"'))
    source.rollback()
    with pytest.raises(DBAPIError):
        source.execute(text("INSERT INTO \"Tenant\" VALUES ('x', 'X', 'n', null, null, 'active')"))


def test_missing_source_rows_not_deleted_and_reported(source):
    do_import(source)
    src_write("DELETE FROM \"ActiveRegistry\" WHERE id = 'T1-m2-reg'")
    report = do_import(source)
    with SessionLocal() as db:
        assert counts(db)["certificates"] == 2
    assert len(report.as_dict()["certificates_absent_from_source_refs"]) == 1


def test_terminated_certificate_updates_status(source):
    do_import(source)
    src_write("UPDATE \"ActiveRegistry\" SET status = 'TERMINATED', dos = '2026-09-30' WHERE id = 'T1-m1-reg'")
    report = do_import(source)
    with SessionLocal() as db:
        statuses = sorted(c.status for c in db.scalars(select(Certificate)))
        assert statuses == ["ACTIVE", "TERMINATED"] and counts(db)["certificates"] == 2
    assert report.as_dict()["counts"]["certificates_inactive"] == 1


def test_bad_pii_key_skips_rows_and_exits_nonzero(source, monkeypatch, tmp_path):
    report = do_import(source, key="a-different-wrong-key-xxxxxxxxxxxx")
    assert report.failed and report.as_dict()["skipped"]["pii_decrypt_failed"] == 2
    with SessionLocal() as db:
        assert counts(db)["members"] == 0  # no blank rows imported
    monkeypatch.setenv("DHAIRYA_DATABASE_URL", SRC_URL)
    monkeypatch.setenv("DHAIRYA_SCHEMA", SCHEMA)
    monkeypatch.setenv("DHAIRYA_PII_KEY", "a-different-wrong-key-xxxxxxxxxxxx")
    assert import_main(["--org", "ACME", "--apply"]) == 1
    monkeypatch.setenv("DHAIRYA_PII_KEY", SOURCE_KEY)
    assert import_main(["--org", "ACME", "--report", str(tmp_path / "r.json")]) == 0  # dry run, right key
    assert json.loads((tmp_path / "r.json").read_text())["mode"] == "dry-run"
    assert import_main(["--org", "MISSING"]) == 2


def test_tenant_not_found_raises(source):
    with pytest.raises(LookupError):
        do_import(source, code="NOPE")


# ---- PII ------------------------------------------------------------------------------------------


def test_phone_and_uhid_stored_encrypted(source):
    do_import(source)
    with SessionLocal() as db:
        m = db.scalar(select(Member).where(Member.employee_id == "E001"))
        assert PHONE_1.encode() not in bytes(m.phone_enc) and UHID_1.encode() not in bytes(m.uhid_enc)
        assert decrypt_pii(m.phone_enc) == "+91" + PHONE_1 and decrypt_pii(m.uhid_enc) == UHID_1
        assert decrypt_pii(m.email_enc) == EMAIL_1
        assert len(m.phone_hash) == 64 and PHONE_1 not in m.phone_hash
        raw = db.execute(text("select phone_enc, uhid_enc from members where employee_id = 'E001'")).one()
        assert PHONE_1.encode() not in bytes(raw[0]) and UHID_1.encode() not in bytes(raw[1])


def test_importer_logs_and_report_contain_no_pii(source, caplog):
    caplog.set_level(logging.DEBUG)
    report = do_import(source, key="a-different-wrong-key-xxxxxxxxxxxx")  # also exercises the failure log
    do_import(source)
    blob = json.dumps(report.as_dict()) + caplog.text + json.dumps(do_import(source).as_dict())
    for secret in (PHONE_1, PHONE_2, EMAIL_1, UHID_1, NAME_1, NAME_2, "Syntheticname"):
        assert secret not in blob


def test_audit_meta_has_no_pii_after_linking(source, client):
    do_import(source)
    with SessionLocal() as db:
        make_user(db, "+91" + PHONE_1)
        db.commit()
        dump = json.dumps([[r.meta, r.entity] for r in db.scalars(select(AuditLog))])
    assert PHONE_1 not in dump and EMAIL_1 not in dump


def test_user_deletion_clears_member_link_and_enc_columns(source):
    with SessionLocal() as db:
        user = make_user(db, "+91" + PHONE_1)
        db.commit()
        uid = user.id
    do_import(source)
    from datetime import timedelta

    from app.core.security import now_utc
    from app.services.account_service import purge_deleted_accounts

    with SessionLocal() as db:
        m = db.scalar(select(Member).where(Member.employee_id == "E001"))
        assert m.user_id == uid
        db.get(User, uid).deletion_requested_at = now_utc() - timedelta(days=30)
        db.commit()
        assert purge_deleted_accounts(db) == 1
        db.expire_all()
        m = db.scalar(select(Member).where(Member.employee_id == "E001"))
        assert m is not None and m.user_id is None and m.link_status == "unlinked"
        assert m.phone_enc is None and m.email_enc is None and m.uhid_enc is None and m.phone_hash is None


# ---- Linking --------------------------------------------------------------------------------------


@pytest.mark.parametrize("stored", ["+919000000031"])
def test_link_by_phone_and_policy_materialised(source, stored):
    with SessionLocal() as db:
        user = make_user(db, stored)
        db.commit()
        uid = user.id
    report = do_import(source)
    with SessionLocal() as db:
        u = db.get(User, uid)
        assert u.org_role == "employee" and u.organisation_id is not None
        p = db.scalar(select(Policy).where(Policy.user_id == uid))
        assert p.policy_kind == "group" and p.source == "gmc" and p.verified and p.sum_insured == 300000
        assert p.room_rent_pct_si == 1 and p.details["room_rent_limit"].startswith("1%")
        assert db.scalar(select(Certificate).where(Certificate.policy_id == p.id)) is not None
    assert report.as_dict()["counts"]["users_linked"] == 1
    # second run: no new policy, nothing changed
    do_import(source)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Policy).where(Policy.user_id == uid)) == 1


def test_link_by_email_when_no_phone_user(source):
    with SessionLocal() as db:
        u = User(email=EMAIL_1)
        db.add(u)
        db.commit()
        uid = u.id
    do_import(source)
    with SessionLocal() as db:
        assert db.get(User, uid).org_role == "employee"


@pytest.mark.parametrize("raw", ["+919000000031", "09000000031", "919000000031", "90000 00031", "+91 90000-00031"])
def test_phone_normalisation_variants(raw):
    from app.core.crypto import normalise_phone

    assert normalise_phone(raw) == "+919000000031"


def test_ambiguous_match_not_linked(source):
    with SessionLocal() as db:
        a = make_user(db, "+91" + PHONE_1)
        b = User(email=EMAIL_1)
        db.add(b)
        db.commit()
        ids = (a.id, b.id)
    report = do_import(source)
    with SessionLocal() as db:
        assert all(db.get(User, i).organisation_id is None for i in ids)
        assert db.scalar(select(Member).where(Member.employee_id == "E001")).link_status == "ambiguous"
    assert report.as_dict()["counts"]["users_ambiguous"] == 1


def test_user_in_other_org_not_relinked(source):
    with SessionLocal() as db:
        from tests.gmc_world import make_org

        other = make_org(db, "OTHER", "Other Ltd")
        u = make_user(db, "+91" + PHONE_1, other, "employee")
        db.commit()
        uid, oid = u.id, other.id
    report = do_import(source)
    with SessionLocal() as db:
        assert db.get(User, uid).organisation_id == oid
    assert report.as_dict()["counts"]["users_user_in_other_org"] == 1


def test_late_signup_links_at_login(source, login):
    do_import(source)
    body = login("+91" + PHONE_1)
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.phone == "+91" + PHONE_1))
        assert u.org_role == "employee" and u.organisation_id is not None
        assert db.scalar(select(func.count()).select_from(Policy).where(Policy.user_id == u.id)) == 1
    r = login_client_get(body)
    assert r.status_code == 200 and len(r.json()) == 1


def login_client_get(body):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app).get("/api/v1/org/certificates", headers=body["headers"])


# ---- Hardening ------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["x -c search_path=public", "a;b", "1abc", "a b", "public,other", ""])
def test_schema_option_is_validated(bad):
    if bad == "":
        return  # empty means "not set"
    with pytest.raises(ValueError):
        open_source(SRC_URL, bad)


def test_apply_with_decrypt_failures_commits_nothing(source):
    report = do_import(source, key="a-different-wrong-key-xxxxxxxxxxxx")
    assert report.failed and report.applied is False
    with SessionLocal() as db:
        assert set(counts(db).values()) == {0}  # not even the organisation


def test_org_code_clash_with_different_source_ref_aborts(source):
    from app.scripts.import_dhairya import ImportConflict

    with SessionLocal() as db:
        db.add(Organisation(code="ACME", name="Someone else", source_system="dhairya", source_ref="other-tenant"))
        db.commit()
    with pytest.raises(ImportConflict):
        do_import(source)
    with SessionLocal() as db:
        assert db.scalar(select(Organisation)).name == "Someone else" and counts(db)["members"] == 0


def test_org_without_source_ref_is_adopted_by_code(source):
    with SessionLocal() as db:
        db.add(Organisation(code="ACME", name="Manual entry"))
        db.commit()
    do_import(source)
    with SessionLocal() as db:
        org = db.scalar(select(Organisation))
        assert org.source_ref == "T1" and org.name == "ACME Ltd" and counts(db)["organisations"] == 1


def test_certificates_absent_from_source_are_flagged_inactive(source):
    do_import(source)
    src_write("DELETE FROM \"ActiveRegistry\" WHERE id = 'T1-m2-reg'")
    report = do_import(source)
    with SessionLocal() as db:
        assert sorted(c.status for c in db.scalars(select(Certificate))) == ["ACTIVE", "INACTIVE"]
    assert report.as_dict()["counts"]["certificates_absent_flagged"] == 1
    assert do_import(source).as_dict()["counts"].get("certificates_absent_flagged", 0) == 0  # flagged once


def test_unexpected_error_reports_type_only(source, monkeypatch, caplog):
    from app.scripts import import_dhairya as mod

    def boom(*a, **k):
        raise RuntimeError(f"cannot store {PHONE_1} {EMAIL_1}")

    monkeypatch.setattr(mod, "link_member", boom)
    with pytest.raises(mod.ImportFailed) as exc:
        do_import(source)
    blob = str(exc.value) + caplog.text
    assert "RuntimeError" in blob and PHONE_1 not in blob and EMAIL_1 not in blob
    with SessionLocal() as db:
        assert set(counts(db).values()) == {0}


def test_link_never_inherits_a_stale_hr_role(source):
    from tests.gmc_world import make_org

    with SessionLocal() as db:
        user = make_user(db, "+91" + PHONE_1)
        db.commit()
        uid = user.id
    do_import(source)
    with SessionLocal() as db:
        u = db.get(User, uid)
        assert u.org_role == "employee"
        u.organisation_id = None  # leaving the organisation clears the role (validator), no CHECK violation
        db.commit()
        assert db.get(User, uid).org_role is None
        other = make_org(db, "OTHER2", "Other 2")
        u.organisation_id, u.org_role = other.id, "hr_admin"
        db.commit()
    # relink attempt into a different org is refused and the role is untouched
    src_write("UPDATE \"MemberIdentity\" SET \"employeeId\" = 'E001' WHERE id = 'T1-m1'")
    do_import(source)
    with SessionLocal() as db:
        assert db.get(User, uid).org_role == "hr_admin"


def test_second_member_cannot_take_the_same_user(source):
    with SessionLocal() as db:
        user = make_user(db, "+91" + PHONE_1)
        db.commit()
        uid = user.id
    src_write('UPDATE "MemberIdentity" SET phone = NULL')  # then give both members the same phone
    eng = create_engine(SRC_URL)
    with eng.begin() as c:
        c.execute(text(f"SET search_path = {SCHEMA}"))
        for ident in ("T1-m1", "T1-m2"):
            c.execute(
                text('UPDATE "MemberIdentity" SET phone = :p WHERE id = :i'), {"p": source_encrypt(PHONE_1), "i": ident}
            )
    eng.dispose()
    report = do_import(source)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Member).where(Member.user_id == uid)) == 1
    assert report.as_dict()["counts"]["users_ambiguous"] == 1


def test_the_readonly_role_script_is_enough_and_cannot_write(source):
    """deploy/dhairya-readonly-role.sql grants exactly what the importer reads, and nothing that writes."""
    from pathlib import Path

    from sqlalchemy.engine import make_url

    sql = (Path(__file__).resolve().parents[2] / "deploy" / "dhairya-readonly-role.sql").read_text()
    sql = sql.replace("SCHEMA public", f"SCHEMA {SCHEMA}").replace("search_path TO public", f"search_path TO {SCHEMA}")
    eng = create_engine(SRC_URL)
    with eng.begin() as c:
        if c.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = 'capitup_reader'")):
            c.execute(text("DROP OWNED BY capitup_reader"))
            c.execute(text("DROP ROLE capitup_reader"))
        c.exec_driver_sql(sql)
        c.execute(text("ALTER ROLE capitup_reader PASSWORD 'test-only-pw'"))
    reader_url = make_url(SRC_URL).set(username="capitup_reader", password="test-only-pw")
    try:
        conn = open_source(reader_url.render_as_string(hide_password=False), search_path=SCHEMA)
        try:
            report = do_import(conn, apply=False)
            assert report.as_dict()["counts"]["members_new"] == 2
            with pytest.raises(Exception, match="read-only|permission denied"):
                conn.execute(text("UPDATE \"Tenant\" SET name = 'x'"))
        finally:
            conn.close()
        reader = create_engine(reader_url)
        with reader.connect() as rc:
            with pytest.raises(Exception, match="permission denied"):
                rc.execute(text(f'SELECT id FROM {SCHEMA}."PolicyRule"'))  # a column outside the list
        reader.dispose()
    finally:
        with eng.begin() as c:
            c.execute(text("DROP OWNED BY capitup_reader"))
            c.execute(text("DROP ROLE capitup_reader"))
        eng.dispose()


# ---- bad or encrypted employee rows ---------------------------------------------------------------

LONG_ID = "EMP-" + "9" * 220  # longer than members.employee_id (200)


def test_an_employee_id_longer_than_the_column_skips_that_row_only(source, caplog, monkeypatch, tmp_path):
    caplog.set_level(logging.DEBUG)
    src_write('UPDATE "MemberIdentity" SET "employeeId" = :e WHERE id = \'T1-m2\'', e=LONG_ID)
    report = do_import(source)
    d = report.as_dict()
    assert not report.failed and d["mode"] == "apply"
    assert d["skipped"]["employee_id_too_long"] == 1 and d["skipped_member_refs"] == {"employee_id_too_long": ["T1-m2"]}
    assert d["counts"]["members_new"] == 1
    assert d["skipped"]["certificate_missing_policy_or_member"] == 1  # its cover row has no member to attach to
    with SessionLocal() as db:
        assert [m.employee_id for m in db.scalars(select(Member))] == ["E001"]
    assert LONG_ID not in json.dumps(d) + caplog.text  # ids and reason codes only, never the value
    monkeypatch.setenv("DHAIRYA_DATABASE_URL", SRC_URL)
    monkeypatch.setenv("DHAIRYA_SCHEMA", SCHEMA)
    monkeypatch.setenv("DHAIRYA_PII_KEY", SOURCE_KEY)
    assert import_main(["--org", "ACME", "--apply", "--report", str(tmp_path / "r.json")]) == 0


@pytest.mark.parametrize("bad", [None, "", "   "])
def test_a_missing_employee_id_skips_that_row_only(source, bad):
    src_write('UPDATE "MemberIdentity" SET "employeeId" = :e WHERE id = \'T1-m2\'', e=bad)
    d = do_import(source).as_dict()
    assert d["skipped"]["employee_id_missing"] == 1 and d["counts"]["members_new"] == 1


def test_a_missing_name_skips_that_row_only(source):
    src_write("UPDATE \"MemberIdentity\" SET name = NULL WHERE id = 'T1-m2'")
    d = do_import(source).as_dict()
    assert d["skipped"]["name_missing"] == 1 and d["counts"]["members_new"] == 1


def test_encrypted_employee_id_name_and_email_are_decrypted(source):
    src_write(
        'UPDATE "MemberIdentity" SET "employeeId" = :e, name = :n, email = :em WHERE id = \'T1-m1\'',
        e=source_encrypt(" E001 "),
        n=source_encrypt(NAME_1),
        em=source_encrypt(EMAIL_1.upper()),
    )
    d = do_import(source).as_dict()
    assert d["counts"]["members_new"] == 2 and not d["skipped"]
    with SessionLocal() as db:
        m = db.scalar(select(Member).where(Member.employee_id == "E001"))  # stored as plaintext, trimmed
        assert m is not None and m.full_name == NAME_1 and decrypt_pii(m.email_enc) == EMAIL_1
    assert do_import(source).as_dict()["counts"]["members_unchanged"] == 2  # still idempotent


def test_an_encrypted_employee_id_with_the_wrong_key_fails_the_run(source):
    src_write('UPDATE "MemberIdentity" SET "employeeId" = :e WHERE id = \'T1-m1\'', e=source_encrypt("E001"))
    src_write('UPDATE "MemberIdentity" SET phone = NULL, uhid = NULL')  # only the id is encrypted now
    report = do_import(source, key="a-different-wrong-key-xxxxxxxxxxxx")
    assert report.failed and report.as_dict()["skipped"]["pii_decrypt_failed"] == 1
    with SessionLocal() as db:
        assert counts(db)["members"] == 0  # nothing committed


def test_source_settings_in_the_env_file_reach_the_script(tmp_path, monkeypatch, capsys):
    """The user puts DHAIRYA_* in backend/.env, which os.environ never sees."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DHAIRYA_DATABASE_URL", raising=False)
    (tmp_path / ".env").write_text("DHAIRYA_DATABASE_URL=" + SRC_URL + "\nDHAIRYA_SCHEMA=not valid\n")
    assert import_main(["--org", "ACME"]) == 2
    assert "plain identifier" in capsys.readouterr().err


# ---- roster keys that are not the employee's number ----------------------------------------------


@pytest.mark.parametrize(
    "key,uhid,number",
    [
        ("E001", None, "E001"),
        ("AB_12", None, "AB_12"),  # no company suffix: the whole value is the number
        ("AB/CD/0042_XY99_T1", "XY-99", "AB/CD/0042"),
        ("AB_12_XY99_T1", "XY99", "AB_12"),
        ("E001_SPOUSE_ASHAK_T1", None, "E001"),
        ("E001_ASHAK_1990-05-17_T1", None, "E001"),
        ("E001_OLDCODE_T1", "NEWCODE", "E001"),
    ],
)
def test_employee_number_is_taken_from_the_roster_key(key, uhid, number):
    assert employee_number(key, "T1", uhid) == number


def test_import_keeps_the_number_and_a_relative_cannot_take_the_employees_account(source):
    # m1 is the employee; make m2 their spouse, listed under the same number, phone and e-mail
    src_write("UPDATE \"MemberIdentity\" SET \"employeeId\" = 'E001_U1_T1', uhid = 'U1' WHERE id = 'T1-m1'")
    src_write(
        "UPDATE \"MemberIdentity\" SET \"employeeId\" = 'E001_U2_T1', uhid = 'U2', "
        'phone = o.phone, email = o.email FROM "MemberIdentity" o '
        "WHERE \"MemberIdentity\".id = 'T1-m2' AND o.id = 'T1-m1'"
    )
    src_write("UPDATE \"ActiveRegistry\" SET relationship = 'Self' WHERE \"identityId\" = 'T1-m1'")
    src_write("UPDATE \"ActiveRegistry\" SET relationship = 'Spouse' WHERE \"identityId\" = 'T1-m2'")
    do_import(source)
    with SessionLocal() as db:
        family = {m.source_ref: m for m in db.scalars(select(Member))}
        assert [m.number for m in family.values()] == ["E001", "E001"]
        assert family["T1-m1"].employee_id == "E001_U1_T1"
        assert family["T1-m1"].phone_hash == family["T1-m2"].phone_hash
        phone = decrypt_pii(family["T1-m1"].phone_enc)
        user = User(phone=phone)
        db.add(user)
        db.flush()
        link_user_at_login(db, user, phone)
        assert family["T1-m1"].user_id == user.id and family["T1-m2"].user_id is None


def test_a_link_made_in_the_app_survives_the_next_import(source):
    do_import(source)
    with SessionLocal() as db:
        member = db.scalar(select(Member).where(Member.employee_id == "E001"))
        user = User(phone="+919700000001")  # not the roster's number
        db.add(user)
        db.flush()
        member.user_id, member.link_status, user.organisation_id = user.id, "linked", member.organisation_id
        db.commit()
        user_id = user.id
    do_import(source)
    with SessionLocal() as db:
        assert db.scalar(select(Member.user_id).where(Member.employee_id == "E001")) == user_id
