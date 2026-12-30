"""The insurer's e-card PDF: only the member's own, only from where this company's cards live."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog
from app.services import ecard_files
from app.services.ecard_files import LocalECards, candidates, file_names
from tests.gmc_world import headers, make_cert, make_master, make_member, make_org, make_user

PDF = b"%PDF-1.4 made-up card"
UUID = "0F8FAD5B-D9CB-469F-A165-70867728950E"


def keys_for(*keys, company_id="tenant-1", company="Acme Ltd", policy="GMC/2026/001", emp="E001"):
    return candidates(
        list(keys),
        company_id=company_id,
        company_name=company,
        policy_number=policy,
        names=file_names(emp),
    )


@pytest.mark.parametrize(
    "key",
    [
        "ecards/tenant-1/E001.pdf",
        "ecards/ACME_LTD/UNKNOWN_POLICY/BASE/E001.pdf",
        "ecards/ACME_LTD/GMC_2026_001/E001.pdf",
        f"ecards/tenant-1/1700000000_{UUID}_E001.pdf",
        "ecards/TYPED_BY_HAND/GMC_2026_001/BASE/E001.pdf",
    ],
)
def test_accepted_layouts(key):
    assert keys_for(key) == [key]


@pytest.mark.parametrize(
    "key",
    [
        "ecards/E001.pdf",  # no company: two clients can share an id
        "E001.pdf",
        "ecards/BETA_LTD/E001.pdf",
        "ecards/ACME/E001.pdf",  # a shortened company name could be another company
        "ecards/tenant-1/TOPUP/E001.pdf",
        "ecards/tenant-1/OLD_POLICY_2025/E001.pdf",
        "ecards/tenant-1/E0010.pdf",
        "ecards/tenant-1/XE001.pdf",
        "ecards/tenant-1/../BETA_LTD/E001.pdf",
        "ecards/OTHER/OTHER_POLICY/E001.pdf",
    ],
)
def test_refused_layouts(key):
    assert keys_for(key) == []


def test_order_policy_folder_first_and_newest_upload():
    loose = "ecards/tenant-1/E001.pdf"
    exact = "ecards/ACME_LTD/GMC_2026_001/E001.pdf"
    assert keys_for(exact, loose)[0] == loose  # the company id folder is surest
    old, new = f"ecards/tenant-1/100_{UUID}_E001.pdf", f"ecards/tenant-1/200_{UUID}_E001.pdf"
    assert keys_for(old, new) == [new, old]


def test_two_folders_claiming_one_policy_are_not_guessed():
    assert keys_for("ecards/ONE/GMC_2026_001/E001.pdf", "ecards/TWO/GMC_2026_001/E001.pdf") == []


def test_a_generic_policy_number_identifies_nobody():
    assert keys_for("ecards/OTHER/P1/E001.pdf", policy="P1") == []


def test_an_employee_number_is_never_cut_at_an_underscore():
    # A dependant is looked up by the family's employee number, so nothing is ever cut off it here.
    assert keys_for("ecards/tenant-1/E001.pdf", emp="E001_SPOUSE") == []
    assert keys_for("ecards/tenant-1/ACME.pdf", emp="ACME_EMP_0042") == []
    assert keys_for("ecards/tenant-1/ACME_EMP_0042.pdf", emp="ACME/EMP/0042")


@pytest.fixture
def cards(tmp_path, monkeypatch):
    source = LocalECards(str(tmp_path))
    monkeypatch.setattr(ecard_files, "get_source", lambda: source)

    def write(key, data=PDF):
        path = tmp_path / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    return write


@pytest.fixture
def two_companies():
    """The same employee id at two companies, plus a second person at the first."""
    start = date.today() - timedelta(days=30)
    ids = {}
    with SessionLocal() as db:
        for n, (code, name) in enumerate((("ACME", "Acme Ltd"), ("BETA", "Beta Ltd")), start=1):
            org = make_org(db, code, name)
            mp = make_master(db, org, f"GMC/2026/00{n}", start=start)
            user = make_user(db, f"+9190000000{n}1", org, "employee")
            cert = make_cert(db, org, mp, make_member(db, org, "E001", f"Person {n}", user=user))
            ids[code] = (user, cert.id)
            if code == "ACME":
                other = make_user(db, "+919000000012", org, "employee")
                left = make_cert(db, org, mp, make_member(db, org, "E002", "Gone", user=other), status="INACTIVE")
                ids["LEFT"] = (other, left.id)
        db.commit()
    return ids


def get(client, user, cert_id):
    return client.get(f"/api/v1/gmc/ecards/{cert_id}/pdf", headers=headers(user))


def test_member_gets_own_card_only(client, cards, two_companies):
    cards("ecards/ACME_LTD/E001.pdf", b"\r\n\r\n" + PDF)
    cards("ecards/BETA_LTD/E001.pdf", PDF + b" beta")
    acme, acme_cert = two_companies["ACME"]
    beta, beta_cert = two_companies["BETA"]

    res = get(client, acme, acme_cert)
    assert res.status_code == 200
    assert res.content == PDF  # blank lines before the header are dropped
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["cache-control"] == "no-store"
    assert get(client, beta, beta_cert).content == PDF + b" beta"
    assert get(client, beta, acme_cert).status_code == 404  # someone else's certificate
    with SessionLocal() as db:
        assert db.scalars(select(AuditLog).where(AuditLog.action == "gmc_ecard_downloaded")).all()


def test_no_card_for_a_missing_file_a_bad_file_or_an_employee_who_left(client, cards, two_companies):
    acme, acme_cert = two_companies["ACME"]
    assert get(client, acme, acme_cert).json()["error"]["code"] == "ecard_not_found"
    cards("ecards/ACME_LTD/E001.pdf", b"<html>not a card</html>")
    assert get(client, acme, acme_cert).status_code == 404
    cards("ecards/ACME_LTD/E002.pdf")
    assert get(client, *two_companies["LEFT"]).status_code == 404


def test_storage_down_is_a_retry_not_a_crash(client, monkeypatch, two_companies):
    class Down:
        def keys(self):
            raise ConnectionError("ecards/ACME_LTD/E001.pdf unreachable")

    monkeypatch.setattr(ecard_files, "get_source", Down)
    res = get(client, *two_companies["ACME"])
    assert res.status_code == 503
    assert "E001" not in res.text


def test_switched_off_means_no_card(client, monkeypatch, two_companies):
    monkeypatch.setattr(ecard_files, "get_source", lambda: None)
    assert get(client, *two_companies["ACME"]).status_code == 404


@pytest.mark.parametrize(
    "key,policy",
    [
        ("ecards/ACME\xa0LTD/GMC_2026_001/BASE/E001.pdf", "GMC/2026/001"),  # folder typed with odd spaces
        ("ecards/ACME_LTD/4016X1234500000/BASE/E001.pdf", "4016/X/12345/00/000"),
        ("ecards/ACME_LTD/100000000001/BASE/E001.pdf", "100000000001 4016/X/1"),
    ],
)
def test_folders_written_differently_from_the_roster(key, policy):
    assert keys_for(key, policy=policy) == [key]


def test_one_of_two_policy_numbers_never_opens_another_companys_folder():
    assert keys_for("ecards/OTHER_CO/100000000001/BASE/E001.pdf", policy="100000000001 4016/X/1") == []
