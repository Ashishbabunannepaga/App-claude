"""0007 runs against a scratch database (never the shared test schema built by conftest)."""

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from alembic import command
from alembic.config import Config
from app.core.config import get_settings

BASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://insure:insure@localhost:5432/insure_test")
ROOT = Path(__file__).resolve().parent.parent
SCRATCH = "insure_test_mig"


@pytest.fixture
def scratch(monkeypatch):
    base = make_url(BASE_URL)
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH}"))
        c.execute(text(f"CREATE DATABASE {SCRATCH}"))
    url = base.set(database=SCRATCH)
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    get_settings.cache_clear()
    cfg = Config()  # no ini file: env.py then leaves logging alone
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    yield cfg, eng
    eng.dispose()
    monkeypatch.undo()
    get_settings.cache_clear()
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))
    admin.dispose()


def test_0007_upgrade_downgrade_roundtrip(scratch):
    cfg, eng = scratch
    command.upgrade(cfg, "head")
    assert {"organisations", "master_policies", "members", "certificates"} <= set(inspect(eng).get_table_names())
    command.downgrade(cfg, "0006")
    names = set(inspect(eng).get_table_names())
    assert not names & {"organisations", "master_policies", "members", "certificates"}
    assert "policy_kind" not in {c["name"] for c in inspect(eng).get_columns("policies")}
    command.upgrade(cfg, "head")
    assert "policy_kind" in {c["name"] for c in inspect(eng).get_columns("policies")}


def test_existing_policies_default_to_retail(scratch):
    cfg, eng = scratch
    command.upgrade(cfg, "0006")
    uid, pid = uuid.uuid4(), uuid.uuid4()
    with eng.begin() as c:
        c.execute(text("INSERT INTO users (id, phone) VALUES (:i, '+919000000500')"), {"i": uid})
        c.execute(
            text(
                "INSERT INTO policies (id, user_id, policy_type, verified, source, field_confidence, details) VALUES (:p, :u, 'health', true, 'upload', '{}', '{}')"  # noqa: E501
            ),
            {"p": pid, "u": uid},
        )
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        row = c.execute(
            text(
                "SELECT policy_kind, master_policy_id, tpa_name, room_rent_limit, room_rent_pct_si, room_rent_cap_amount,"  # noqa: E501
                " copay_pct, sub_limits, waiting_periods FROM policies WHERE id = :p"
            ),
            {"p": pid},
        ).one()
        user = c.execute(text("SELECT organisation_id, org_role FROM users WHERE id = :u"), {"u": uid}).one()
    assert row[0] == "retail" and set(row[1:]) == {None}
    assert tuple(user) == (None, None)


def test_policy_kind_check_constraint_rejects_unknown(scratch):
    cfg, eng = scratch
    command.upgrade(cfg, "head")
    uid = uuid.uuid4()
    with eng.begin() as c:
        c.execute(text("INSERT INTO users (id) VALUES (:i)"), {"i": uid})
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(
            text(
                "INSERT INTO policies (id, user_id, policy_type, verified, source, field_confidence, details, policy_kind) "  # noqa: E501
                "VALUES (:p, :u, 'health', true, 'x', '{}', '{}', 'bogus')"
            ),
            {"p": uuid.uuid4(), "u": uid},
        )


def test_master_policy_unique_org_number_start(scratch):
    cfg, eng = scratch
    command.upgrade(cfg, "head")
    oid = uuid.uuid4()
    with eng.begin() as c:
        c.execute(text("INSERT INTO organisations (id, code, name) VALUES (:i, 'X', 'X Ltd')"), {"i": oid})
    insert = text(
        "INSERT INTO master_policies (id, organisation_id, policy_number, start_date, end_date, insurer) "
        "VALUES (:i, :o, 'P1', :s, '2028-01-01', 'I')"
    )
    with eng.begin() as c:
        c.execute(insert, {"i": uuid.uuid4(), "o": oid, "s": "2026-01-01"})
        c.execute(insert, {"i": uuid.uuid4(), "o": oid, "s": "2027-01-01"})  # same number, new start: allowed
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(insert, {"i": uuid.uuid4(), "o": oid, "s": "2026-01-01"})


def test_downgrade_refuses_when_group_data_exists(scratch):
    cfg, eng = scratch
    command.upgrade(cfg, "head")
    oid = uuid.uuid4()
    with eng.begin() as c:
        c.execute(text("INSERT INTO organisations (id, code, name) VALUES (:i, 'X', 'X Ltd')"), {"i": oid})
        c.execute(
            text(
                "INSERT INTO members (id, organisation_id, employee_id, full_name) VALUES (:i, :o, 'E1', 'Fake Name')"
            ),
            {"i": uuid.uuid4(), "o": oid},
        )
    with pytest.raises(RuntimeError, match="Refusing to downgrade"):
        command.downgrade(cfg, "0006")
    assert "members" in inspect(eng).get_table_names()  # untouched
