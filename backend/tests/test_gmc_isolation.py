import ast
import json
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.core.db import SessionLocal
from app.models import AuditLog, User
from tests.gmc_world import build_world, random_id

HR_PATHS = ["/api/v1/org/members", "/api/v1/org/master-policies"]


@pytest.fixture
def w():
    return build_world()


def test_employee_sees_only_own_certificates(client, w):
    r = client.get("/api/v1/org/certificates", headers=w.h["emp_a1"])
    assert r.status_code == 200
    ids = {c["id"] for c in r.json()}
    assert ids == {str(w.c_a1.id)}
    assert str(w.c_a2.id) not in ids and str(w.c_b1.id) not in ids


def test_hr_a_cannot_read_org_b_master_policy(client, w):
    assert client.get(f"/api/v1/org/master-policies/{w.mp_b.id}", headers=w.h["hr_a"]).status_code == 404
    assert client.get(f"/api/v1/org/master-policies/{w.mp_a.id}", headers=w.h["hr_a"]).status_code == 200


def test_hr_a_cannot_read_org_b_member_and_no_existence_leak(client, w):
    other = client.get(f"/api/v1/org/members/{w.m_b1.id}", headers=w.h["hr_a"])
    unknown = client.get(f"/api/v1/org/members/{random_id()}", headers=w.h["hr_a"])
    assert other.status_code == unknown.status_code == 404
    assert other.json() == unknown.json()


def test_hr_a_member_list_excludes_org_b(client, w):
    r = client.get("/api/v1/org/members", headers=w.h["hr_a"])
    assert {m["employee_id"] for m in r.json()} == {"A1", "A2"}


@pytest.mark.parametrize("path", HR_PATHS)
def test_employee_cannot_call_hr_endpoints(client, w, path):
    assert client.get(path, headers=w.h["emp_a1"]).status_code == 403


@pytest.mark.parametrize("path", HR_PATHS + ["/api/v1/org/certificates"])
def test_retail_user_without_org_gets_403_on_org_endpoints(client, w, path):
    r = client.get(path, headers=w.h["retail"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "no_organisation"


def test_unauthenticated_org_endpoint_is_401(client, w):
    assert client.get("/api/v1/org/members").status_code == 401


def test_org_id_in_query_or_body_is_ignored(client, w):
    r = client.get(f"/api/v1/org/members?organisation_id={w.org_b.id}", headers=w.h["hr_a"])
    assert {m["employee_id"] for m in r.json()} == {"A1", "A2"}


def test_role_revocation_is_immediate(client, w):
    headers = w.h["hr_a"]
    assert client.get("/api/v1/org/members", headers=headers).status_code == 200
    with SessionLocal() as db:
        db.get(User, w.hr_a.id).org_role = None
        db.commit()
    assert client.get("/api/v1/org/members", headers=headers).status_code == 403


def test_consolidated_does_not_leak_other_users_group_policies(client, w):
    a = client.get("/api/v1/portfolio/consolidated", headers=w.h["emp_a1"]).json()
    b = client.get("/api/v1/portfolio/consolidated", headers=w.h["emp_b1"]).json()
    assert len(a["policies"]) == len(b["policies"]) == 1
    assert a["policies"][0]["id"] != b["policies"][0]["id"]
    assert a["policies"][0]["organisation_name"] == "Acme Ltd"
    assert b["policies"][0]["organisation_name"] == "Beta Ltd"


TENANT_MODELS = {"Certificate", "Member", "MasterPolicy"}


def _names_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def test_all_gmc_queries_use_scoped_helper():
    """Every select()/get() on a tenant model in app/api must sit inside a scoped(...) call."""
    api = Path(__file__).resolve().parent.parent / "app" / "api"
    offenders = []
    for path in api.rglob("*.py"):
        if path.name == "tenancy.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            if name == "query" or (name == "get" and isinstance(fn, ast.Attribute)):
                # db.get(Member, id) / db.query(Member): never allowed on tenant models in app/api
                if node.args and _names_in(node.args[0]) & TENANT_MODELS:
                    offenders.append(f"{path.name}:{node.lineno} {name}")
            if name != "select" or not (
                _names_in(ast.Module(body=[ast.Expr(a) for a in node.args], type_ignores=[])) & TENANT_MODELS
            ):
                continue
            cur, ok = node, False
            while cur in parents:
                cur = parents[cur]
                if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Name) and cur.func.id == "scoped":
                    ok = True
                    break
            if not ok:
                offenders.append(f"{path.name}:{node.lineno} select")
    assert offenders == []


def test_admin_endpoint_requires_token_and_writes_audit_with_org_id(client, w, monkeypatch):
    url = f"/api/v1/admin/organisations/{w.org_a.id}/members"
    assert client.get(url).status_code == 403
    assert client.get(url, headers={"X-Admin-Token": "wrong"}).status_code == 403
    from app.core.config import get_settings

    token = get_settings().admin_api_token
    if not token:
        monkeypatch.setattr(get_settings(), "admin_api_token", "t" * 40)
        token = "t" * 40
    r = client.get(url, headers={"X-Admin-Token": token})
    assert r.status_code == 200 and {m["employee_id"] for m in r.json()} == {"A1", "A2"}
    with SessionLocal() as db:
        row = db.scalar(select(AuditLog).where(AuditLog.action == "org_read", AuditLog.organisation_id == w.org_a.id))
    assert row is not None and row.user_id is None
    assert (
        client.get(f"/api/v1/admin/organisations/{random_id()}/members", headers={"X-Admin-Token": token}).status_code
        == 404
    )


def test_hr_responses_mask_pii_and_audit_has_none(client, w):
    r = client.get("/api/v1/org/members", headers=w.h["hr_a"])
    body = r.text
    assert "9000000011" not in body and "a1@example.test" not in body and "uhid" not in body.lower()
    m = next(m for m in r.json() if m["employee_id"] == "A1")
    assert m["phone_masked"].startswith("+91") and "*" in m["phone_masked"] and m["email_masked"].startswith("a***@")
    with SessionLocal() as db:
        dump = json.dumps([row.meta for row in db.scalars(select(AuditLog))])
        n = db.scalar(text("select count(*) from audit_logs where action = 'org_read'"))
    assert n >= 1
    assert "9000000011" not in dump and "example.test" not in dump
