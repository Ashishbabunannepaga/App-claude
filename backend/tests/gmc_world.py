"""Synthetic group (GMC) data for tests. All names, phones and ids are fake."""

import binascii
import types
import uuid
from datetime import date, timedelta
from decimal import Decimal

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.core.crypto import encrypt_pii, normalise_email, normalise_phone, pii_hash
from app.core.db import SessionLocal
from app.core.security import create_access_token
from app.models import Certificate, MasterPolicy, Member, Organisation, Policy, User

SOURCE_KEY = "synthetic-source-key-not-real-0001"


def source_encrypt(value: str, key_material: str = SOURCE_KEY) -> str:
    """dhAIrya's cipher, used only to seed fake source rows."""
    key = key_material.ljust(32, "0")[:32].encode()
    padder = padding.PKCS7(128).padder()
    data = padder.update(value.encode()) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(bytes(16))).encryptor()
    return "ENC:" + binascii.hexlify(enc.update(data) + enc.finalize()).decode()


def headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def make_user(db, phone: str | None, org: Organisation | None = None, role: str | None = None, **kw) -> User:
    u = User(phone=phone, organisation_id=org.id if org else None, org_role=role, **kw)
    db.add(u)
    db.flush()
    return u


def make_org(db, code: str, name: str) -> Organisation:
    org = Organisation(code=code, name=name)
    db.add(org)
    db.flush()
    return org


def make_master(db, org: Organisation, number: str = "GMC/001", start: date = date(2026, 4, 1), **kw) -> MasterPolicy:
    values = dict(
        organisation_id=org.id,
        policy_number=number,
        start_date=start,
        end_date=start + timedelta(days=364),
        policy_name=f"{org.name} GMC",
        insurer="Test Insurer",
        base_sum_insured=Decimal(500000),
    )
    values.update(kw)
    mp = MasterPolicy(**values)
    db.add(mp)
    db.flush()
    return mp


def make_member(db, org, employee_id: str, name: str, phone: str | None = None, user: User | None = None) -> Member:
    m = Member(
        organisation_id=org.id,
        employee_id=employee_id,
        full_name=name,
        phone_enc=encrypt_pii(normalise_phone(phone)),
        phone_hash=pii_hash(normalise_phone(phone)),
        email_enc=encrypt_pii(normalise_email(f"{employee_id.lower()}@example.test")),
        user_id=user.id if user else None,
        link_status="linked" if user else "unlinked",
    )
    db.add(m)
    db.flush()
    return m


def make_cert(db, org, mp, member, relation="self", si=500000, status="ACTIVE") -> Certificate:
    c = Certificate(
        organisation_id=org.id,
        master_policy_id=mp.id,
        member_id=member.id,
        relation=relation,
        sum_insured=Decimal(si),
        status=status,
    )
    db.add(c)
    db.flush()
    return c


def make_group_policy(db, user, mp, cert=None, **kw) -> Policy:
    p = Policy(
        user_id=user.id,
        policy_kind="group",
        master_policy_id=mp.id,
        source="gmc",
        verified=True,
        policy_type="health",
        insurer=mp.insurer,
        plan_name=mp.policy_name,
        start_date=mp.start_date,
        end_date=mp.end_date,
        sum_insured=Decimal(500000),
        **kw,
    )
    db.add(p)
    db.flush()
    if cert is not None:
        cert.policy_id = p.id
    return p


def build_world() -> types.SimpleNamespace:
    """Two organisations; A has HR + two employees, B has HR + one employee; plus a retail user."""
    w = types.SimpleNamespace()
    with SessionLocal() as db:
        w.org_a, w.org_b = make_org(db, "ACME", "Acme Ltd"), make_org(db, "BETA", "Beta Ltd")
        w.mp_a, w.mp_b = make_master(db, w.org_a), make_master(db, w.org_b, "GMC/900")
        w.hr_a = make_user(db, "+919000000001", w.org_a, "hr_admin")
        w.hr_b = make_user(db, "+919000000002", w.org_b, "hr_admin")
        w.emp_a1 = make_user(db, "+919000000011", w.org_a, "employee")
        w.emp_a2 = make_user(db, "+919000000012", w.org_a, "employee")
        w.emp_b1 = make_user(db, "+919000000021", w.org_b, "employee")
        w.retail = make_user(db, "+919000000099")
        w.m_a1 = make_member(db, w.org_a, "A1", "Asha Fake", "9000000011", w.emp_a1)
        w.m_a2 = make_member(db, w.org_a, "A2", "Arun Fake", "9000000012", w.emp_a2)
        w.m_b1 = make_member(db, w.org_b, "B1", "Bela Fake", "9000000021", w.emp_b1)
        w.c_a1 = make_cert(db, w.org_a, w.mp_a, w.m_a1)
        w.c_a2 = make_cert(db, w.org_a, w.mp_a, w.m_a2)
        w.c_b1 = make_cert(db, w.org_b, w.mp_b, w.m_b1)
        make_group_policy(db, w.emp_a1, w.mp_a, w.c_a1)
        make_group_policy(db, w.emp_a2, w.mp_a, w.c_a2)
        make_group_policy(db, w.emp_b1, w.mp_b, w.c_b1)
        db.commit()
        for name in list(vars(w)):
            obj = getattr(w, name)
            if hasattr(obj, "id"):
                db.refresh(obj)
                db.expunge(obj)
    w.h = {k: headers(getattr(w, k)) for k in ("hr_a", "hr_b", "emp_a1", "emp_a2", "emp_b1", "retail")}
    return w


def random_id() -> str:
    return str(uuid.uuid4())
