from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.db import SessionLocal
from app.models import Policy
from tests.gmc_world import headers, make_group_policy, make_master, make_org, make_user

URL = "/api/v1/portfolio/consolidated"


def retail(db, user, *, si=500000, end=None, verified=True, ptype="health", **kw) -> Policy:
    p = Policy(
        user_id=user.id,
        policy_type=ptype,
        insurer="Retail Insurer",
        sum_insured=Decimal(si),
        end_date=end or date.today() + timedelta(days=200),
        verified=verified,
        **kw,
    )
    db.add(p)
    db.flush()
    return p


@pytest.fixture
def me():
    with SessionLocal() as db:
        org = make_org(db, "ACME", "Acme Ltd")
        user = make_user(db, "+919111111111")
        db.commit()
        db.refresh(user)
        db.refresh(org)
        db.expunge_all()
    return user, org


def gap_ids(body) -> set[str]:
    return {g["id"] for g in body["gaps"]}


def test_unauthenticated_401(client):
    assert client.get(URL).status_code == 401


def test_retail_only_user_matches_insights_baseline(client, me):
    user, _ = me
    with SessionLocal() as db:
        retail(db, user, details={"plan_type": "super_topup"})
        db.commit()
    base = client.get("/api/v1/portfolio/insights", headers=headers(user)).json()
    body = client.get(URL, headers=headers(user)).json()
    assert {i["id"] for i in base["insights"]} <= gap_ids(body)
    assert body["disclaimer"] == base["disclaimer"]
    assert body["totals"]["retail_count"] == 1 and body["totals"]["group_count"] == 0
    assert "gap:no-topup" not in gap_ids(body)  # a marked top-up counts


def test_group_plus_retail_totals_and_kinds(client, me):
    user, org = me
    with SessionLocal() as db:
        mp = make_master(db, org, start=date.today() - timedelta(days=100))
        make_group_policy(db, user, mp)
        retail(db, user, si=1000000)
        db.commit()
        mp_end = mp.end_date
    body = client.get(URL, headers=headers(user)).json()
    assert body["totals"] == {"health_sum_insured": 1500000.0, "policy_count": 2, "group_count": 1, "retail_count": 1}
    kinds = {p["kind"]: p for p in body["policies"]}
    assert kinds["group"]["organisation_name"] == "Acme Ltd" and kinds["retail"]["organisation_name"] is None
    assert kinds["group"]["end_date"] == mp_end.isoformat()


def test_gap_no_topup(client, me):
    user, _ = me
    with SessionLocal() as db:
        retail(db, user, si=500000)
        db.commit()
    assert "gap:no-topup" in gap_ids(client.get(URL, headers=headers(user)).json())
    with SessionLocal() as db:
        retail(db, user, si=2000000)  # total now above the threshold
        db.commit()
    assert "gap:no-topup" not in gap_ids(client.get(URL, headers=headers(user)).json())


def test_gap_low_room_rent_only_from_structured_values(client, me):
    user, _ = me
    with SessionLocal() as db:
        retail(db, user, room_rent_pct_si=Decimal(1), room_rent_limit="1% of SI")
        db.commit()
    assert any(g.startswith("gap:low-room-rent") for g in gap_ids(client.get(URL, headers=headers(user)).json()))


def test_no_room_rent_gap_when_unparsed(client, me):
    user, _ = me
    with SessionLocal() as db:
        retail(db, user)  # all structured columns NULL
        db.commit()
    assert not any(g.startswith("gap:low-room-rent") for g in gap_ids(client.get(URL, headers=headers(user)).json()))


def test_gap_group_only_cover_and_retail_clears_it(client, me):
    user, org = me
    with SessionLocal() as db:
        make_group_policy(db, user, make_master(db, org, start=date.today() - timedelta(days=100)))
        db.commit()
    body = client.get(URL, headers=headers(user)).json()
    assert "gap:group-only-cover" in gap_ids(body)
    with SessionLocal() as db:
        retail(db, user)
        db.commit()
    assert "gap:group-only-cover" not in gap_ids(client.get(URL, headers=headers(user)).json())


def test_gap_group_ends_soon_and_high_copay(client, me):
    user, org = me
    with SessionLocal() as db:
        mp = make_master(db, org, start=date.today() - timedelta(days=350), copay_pct=Decimal(10))
        make_group_policy(db, user, mp, copay_pct=Decimal(10))
        db.commit()
    body = client.get(URL, headers=headers(user)).json()
    ids = gap_ids(body)
    assert any(g.startswith("gap:group-ends-soon") for g in ids) and any(g.startswith("gap:high-copay") for g in ids)
    sev = {g["id"].split(":")[1]: g["severity"] for g in body["gaps"] if g["id"].startswith("gap:")}
    assert sev["group-ends-soon"] == "high" and sev["high-copay"] == "info"


def test_gaps_sorted_by_severity(client, me):
    user, org = me
    with SessionLocal() as db:
        make_group_policy(
            db, user, make_master(db, org, start=date.today() - timedelta(days=350)), copay_pct=Decimal(15)
        )
        db.commit()
    order = {"high": 0, "medium": 1, "info": 2}
    sev = [order[g["severity"]] for g in client.get(URL, headers=headers(user)).json()["gaps"]]
    assert sev == sorted(sev)


def test_renewals_sorted_and_expired_flagged(client, me):
    user, _ = me
    today = date.today()
    with SessionLocal() as db:
        retail(db, user, end=today + timedelta(days=90))
        retail(db, user, end=today - timedelta(days=10))
        retail(db, user, end=today + timedelta(days=20))
        db.commit()
    r = client.get(URL, headers=headers(user)).json()["renewals"]
    assert [x["end_date"] for x in r] == sorted(x["end_date"] for x in r)
    assert [x["expired"] for x in r] == [True, False, False]


def test_unverified_and_expired_excluded_from_totals(client, me):
    user, _ = me
    with SessionLocal() as db:
        retail(db, user, si=500000)
        retail(db, user, si=900000, verified=False)
        retail(db, user, si=700000, end=date.today() - timedelta(days=5))
        db.commit()
    body = client.get(URL, headers=headers(user)).json()
    assert body["totals"]["health_sum_insured"] == 500000.0 and body["totals"]["policy_count"] == 1
    assert len(body["policies"]) == 3


def test_no_insurer_recommendation_text(client, me):
    user, org = me
    with SessionLocal() as db:
        make_group_policy(
            db, user, make_master(db, org, start=date.today() - timedelta(days=350)), copay_pct=Decimal(20)
        )
        retail(db, user, room_rent_pct_si=Decimal(1))
        db.commit()
    body = client.get(URL, headers=headers(user)).json()
    text = " ".join(g["title"] + " " + g["detail"] for g in body["gaps"]).lower()
    for banned in ("we recommend", "you should buy", "best plan", "switch to", "buy a ", "buy an ", "purchase"):
        assert banned not in text


def test_room_rent_limit_is_listed_once(client, me):
    user, _ = me
    with SessionLocal() as db:
        retail(db, user, room_rent_pct_si=Decimal(1), room_rent_limit="1% of SI per day")
        db.commit()
    gaps = client.get(URL, headers=headers(user)).json()["gaps"]
    room_rent = [g for g in gaps if "room rent" in g["title"].lower()]
    assert [g["id"].split(":")[1] for g in room_rent] == ["low-room-rent"]
