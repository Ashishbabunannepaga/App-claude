"""Import one employer (tenant) from dhAIrya into Capitup's group (GMC) tables.

    python -m app.scripts.import_dhairya --org TENANTCODE [--apply] [--limit N] [--report out.json]

* Read-only on the source: DHAIRYA_DATABASE_URL (optional DHAIRYA_SCHEMA = search_path), session opened with
  default_transaction_read_only=on, SELECT only.
* Dry run by default: the whole mapping runs in one transaction that is rolled back; pass --apply to commit.
* Idempotent: rows are looked up by their natural key and written only when something changed. Nothing is deleted.
* PII: source phone/UHID are decrypted in memory with DHAIRYA_PII_KEY (or the source JWT_SECRET) and re-encrypted
  with Capitup's key. The report and the logs carry counts, source ids and reason codes only.
Exit code 1 if any row failed to decrypt: nothing is committed then, even with --apply (a wrong key must not
silently import blanks). Exit 2 for a missing tenant or an organisation identity conflict.
Production: connect with a dedicated SELECT-only database role. default_transaction_read_only is a second layer,
not the only one (a session can switch it off), so the role's privileges are what actually protect dhAIrya.
"""

import argparse
import binascii
import json
import logging
import re
import sys
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from sqlalchemy import Connection, create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import decrypt_pii, encrypt_pii, normalise_email, normalise_phone, pii_hash
from app.models import Certificate, MasterPolicy, Member, Organisation
from app.services.gmc import (
    ACTIVE_CERT_STATUSES,
    extract_coverage,
    link_member,
    map_relation,
    materialise_member_policies,
)

log = logging.getLogger("import_dhairya")

POLICY_STATUSES = {"draft", "active", "expired", "archived", "renewed"}
ROSTER_KEY_MAX = 200  # members.employee_id
EMPLOYEE_NUMBER_MAX = 60  # members.employee_number
_RELATION_KEY = re.compile(r"^(.+)_(SPOUSE|CHILD|SON|DAUGHTER|PARENT|FATHER|MOTHER|OTHER)[^_]*_[^_]*$", re.I)


def employee_number(key: str, tenant_id: str, uhid: str | None) -> str:
    """The employee's own number from dhAIrya's per-person key, "<number>_<UHID, or relation/name>_<company id>".

    A key that doesn't end with the company id is already just the number.
    """
    suffix = f"_{tenant_id}".upper()
    if not key.upper().endswith(suffix):
        return key
    rest = key[: -len(suffix)]
    member_code = re.sub(r"[^A-Za-z0-9]", "", uhid or "").upper()
    if member_code and rest.upper().endswith(f"_{member_code}"):
        return rest[: -len(member_code) - 1].strip()
    relation = _RELATION_KEY.match(rest)
    return (relation.group(1) if relation else rest.split("_")[0]).strip()


_SCHEMA_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ImportConflict(Exception):
    """The source organisation clashes with one we already hold. Nothing is merged."""


class ImportFailed(Exception):
    """Unexpected failure. Carries only the exception type, never SQL parameters or row values."""


class SourceKeyError(Exception):
    """A source value could not be decrypted. Carries no value."""


# ---- source side ---------------------------------------------------------------------------------


def open_source(url: str, search_path: str | None = None) -> Connection:
    """A read-only connection. The server rejects any write on it."""
    options = "-c default_transaction_read_only=on"
    if search_path:
        if not _SCHEMA_RE.fullmatch(search_path):  # it goes into a libpq options string: no spaces, no extra flags
            raise ValueError("DHAIRYA_SCHEMA must be a plain identifier (letters, digits, underscore)")
        options += f" -c search_path={search_path}"
    return create_engine(url, connect_args={"options": options}, hide_parameters=True).connect()


def decrypt_source(value: str | None, key_material: str | None) -> str | None:
    """dhAIrya's cipher (backend-api/src/core/prisma.ts): 'ENC:' + hex AES-256-CBC, zero IV, key = material padded
    with '0' to 32 characters. Values without the 'ENC:' prefix are plaintext."""
    if not value:
        return None
    if not value.startswith("ENC:"):
        return value
    if not key_material:
        raise SourceKeyError
    try:
        key = key_material.ljust(32, "0")[:32].encode()
        dec = Cipher(algorithms.AES(key), modes.CBC(bytes(16))).decryptor()
        padded = dec.update(binascii.unhexlify(value[4:])) + dec.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return (unpadder.update(padded) + unpadder.finalize()).decode("utf-8")
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise SourceKeyError from exc


def _d(v) -> date | None:
    return v.date() if isinstance(v, datetime) else v


def _dec(v) -> Decimal | None:
    return None if v is None else Decimal(str(v))


@dataclass
class Report:
    org_code: str
    applied: bool
    counts: Counter = field(default_factory=Counter)
    skipped: Counter = field(default_factory=Counter)
    unparsed_policy_refs: list[str] = field(default_factory=list)
    absent_certificate_refs: list[str] = field(default_factory=list)
    skipped_member_refs: dict[str, list[str]] = field(default_factory=dict)  # reason -> source ids, never values

    def as_dict(self) -> dict:
        return {
            "org_code": self.org_code,
            "mode": "apply" if self.applied else "dry-run",
            "counts": dict(sorted(self.counts.items())),
            "skipped": dict(sorted(self.skipped.items())),
            "coverage_unparsed_policy_refs": self.unparsed_policy_refs,
            "certificates_absent_from_source_refs": self.absent_certificate_refs,
            "skipped_member_refs": dict(sorted(self.skipped_member_refs.items())),
        }

    @property
    def failed(self) -> bool:
        return self.skipped.get("pii_decrypt_failed", 0) > 0


def _upsert(db: Session, row, model, key: dict, values: dict, counts: Counter, label: str):
    """Insert or update only changed columns; counts `<label>_new/updated/unchanged`."""
    if row is None:
        row = model(**key, **values)
        db.add(row)
        counts[f"{label}_new"] += 1
        return row
    dirty = False
    for k, v in values.items():
        if getattr(row, k) != v:
            setattr(row, k, v)
            dirty = True
    counts[f"{label}_{'updated' if dirty else 'unchanged'}"] += 1
    return row


def _same_secret(blob: bytes | None, plain: str | None) -> bool:
    if plain is None:
        return blob is None
    if blob is None:
        return False
    try:
        return decrypt_pii(blob) == plain
    except Exception:  # noqa: BLE001 - unreadable old value: rewrite it
        return False


def _find_org(db: Session, tenant) -> Organisation | None:
    """Identity is (source_system, source_ref). A code match with a different source ref is a clash, not a merge."""
    by_ref = db.scalar(
        select(Organisation).where(
            Organisation.source_system == "dhairya", Organisation.source_ref == str(tenant["id"])
        )
    )
    if by_ref is not None:
        return by_ref
    by_code = db.scalar(select(Organisation).where(Organisation.code == tenant["code"]))
    if by_code is not None and by_code.source_ref not in (None, str(tenant["id"])):
        raise ImportConflict(
            f"organisation code {tenant['code']!r} already exists with a different source reference; not merging"
        )
    return by_code


def run_import(
    src: Connection,
    db: Session,
    org_code: str,
    *,
    apply: bool = False,
    limit: int | None = None,
    source_key: str | None = None,
) -> Report:
    try:
        return _run_import(src, db, org_code, apply=apply, limit=limit, source_key=source_key)
    except (LookupError, ImportConflict):
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        log.error("import failed: %s", type(exc).__name__)  # type only: messages can echo row values
        raise ImportFailed(type(exc).__name__) from None


def _run_import(
    src: Connection,
    db: Session,
    org_code: str,
    *,
    apply: bool = False,
    limit: int | None = None,
    source_key: str | None = None,
) -> Report:
    report = Report(org_code=org_code, applied=apply)
    c = report.counts

    tenant = (
        src.execute(
            text(
                'SELECT id, code, name, "corporateGroup", "gstNumber", status::text AS status '
                'FROM "Tenant" WHERE code = :c'
            ),
            {"c": org_code},
        )
        .mappings()
        .first()
    )
    if tenant is None:
        raise LookupError(f"tenant code {org_code!r} not found in source")

    org = _upsert(
        db,
        _find_org(db, tenant),
        Organisation,
        {},
        {
            "code": tenant["code"],
            "name": tenant["name"],
            "corporate_group": tenant["corporateGroup"],
            "gst_number": tenant["gstNumber"],
            "status": tenant["status"] if tenant["status"] in ("active", "inactive") else "active",
            "source_system": "dhairya",
            "source_ref": str(tenant["id"]),
        },
        c,
        "organisations",
    )
    db.flush()

    # master policies
    policies: dict[str, MasterPolicy] = {}
    for p in src.execute(
        text(
            'SELECT id, "policyNumber", "policyName", "insurerName", "tpaName", "startDate", "endDate", '
            'status::text AS status, "baseSumInsured", "benefitsJson" FROM "Policy" WHERE "tenantId" = :t '
            'ORDER BY "startDate", "policyNumber"'
        ),
        {"t": tenant["id"]},
    ).mappings():
        rules = [
            (r["ruleKey"], r["ruleValue"])
            for r in src.execute(
                text('SELECT "ruleKey", "ruleValue" FROM "PolicyRule" WHERE "policyId" = :p AND "isActive"'),
                {"p": p["id"]},
            ).mappings()
        ]
        benefits = p["benefitsJson"] if isinstance(p["benefitsJson"], dict) else {}
        cov = extract_coverage(benefits, rules)
        if not cov:
            report.unparsed_policy_refs.append(str(p["id"]))
        start = _d(p["startDate"])
        existing = db.scalar(
            select(MasterPolicy).where(
                MasterPolicy.organisation_id == org.id,
                MasterPolicy.policy_number == p["policyNumber"],
                MasterPolicy.start_date == start,
            )
        )
        values = {
            "end_date": _d(p["endDate"]),
            "policy_name": p["policyName"],
            "insurer": p["insurerName"],
            "tpa_name": p["tpaName"],
            "base_sum_insured": _dec(p["baseSumInsured"]),
            "status": p["status"] if p["status"] in POLICY_STATUSES else "active",
            "room_rent_limit": cov.get("room_rent_limit"),
            "room_rent_pct_si": cov.get("room_rent_pct_si"),
            "room_rent_cap_amount": cov.get("room_rent_cap_amount"),
            "copay_pct": cov.get("copay_pct"),
            "sub_limits": cov.get("sub_limits", {}),
            "waiting_periods": cov.get("waiting_periods", {}),
            "benefits": benefits,
            "source_system": "dhairya",
            "source_ref": str(p["id"]),
        }
        # Numeric columns compare as Decimal(2dp) in the database; normalise before diffing.
        for k, places in (
            ("base_sum_insured", 2),
            ("room_rent_pct_si", 2),
            ("room_rent_cap_amount", 2),
            ("copay_pct", 2),
        ):
            if values[k] is not None:
                values[k] = Decimal(values[k]).quantize(Decimal(1).scaleb(-places))
        policies[str(p["id"])] = _upsert(
            db,
            existing,
            MasterPolicy,
            {"organisation_id": org.id, "policy_number": p["policyNumber"], "start_date": start},
            values,
            c,
            "master_policies",
        )
    db.flush()

    # members (employees)
    identities = (
        src.execute(
            text(
                'SELECT id, "employeeId", name, dob, gender, email, phone, uhid FROM "MemberIdentity" '
                'WHERE "tenantId" = :t ORDER BY "employeeId" LIMIT :n'
            ),
            {"t": tenant["id"], "n": limit if limit else 1_000_000},
        )
        .mappings()
        .all()
    )
    members: dict[str, Member] = {}
    relations = {
        str(r["identityId"]): map_relation(r["relationship"])
        for r in src.execute(
            text('SELECT "identityId", relationship FROM "ActiveRegistry" WHERE "tenantId" = :t'), {"t": tenant["id"]}
        ).mappings()
    }
    contacts: list[tuple[Member, str, str | None, str | None]] = []  # linked once the whole family is read
    for r in identities:
        ref = str(r["id"])
        try:
            # Any of these may be stored encrypted ('ENC:...'); plaintext passes through unchanged.
            employee_id = (decrypt_source(r["employeeId"], source_key) or "").strip()
            name = (decrypt_source(r["name"], source_key) or "").strip()
            raw_phone = decrypt_source(r["phone"], source_key)
            phone = normalise_phone(raw_phone) or raw_phone  # E.164 when it is an Indian mobile, like users.phone
            uhid = decrypt_source(r["uhid"], source_key)
            email = (decrypt_source(r["email"], source_key) or "").strip().lower() or None
        except SourceKeyError:
            report.skipped["pii_decrypt_failed"] += 1
            log.warning("skipped member source_ref=%s reason=pii_decrypt_failed", ref)
            continue
        # One bad row is skipped and reported; it never aborts the whole organisation.
        reason = None
        number = employee_number(employee_id, str(tenant["id"]), uhid)
        if not employee_id or not number:
            reason = "employee_id_missing"
        elif len(employee_id) > ROSTER_KEY_MAX or len(number) > EMPLOYEE_NUMBER_MAX:
            reason = "employee_id_too_long"
        elif not name:
            reason = "name_missing"
        if reason:
            report.skipped[reason] += 1
            report.skipped_member_refs.setdefault(reason, []).append(ref)
            log.warning("skipped member source_ref=%s reason=%s", ref, reason)
            del raw_phone, phone, uhid, email, employee_id, name
            continue
        existing = db.scalar(select(Member).where(Member.organisation_id == org.id, Member.employee_id == employee_id))
        values = {
            "full_name": name[:120],
            "date_of_birth": _d(r["dob"]),
            "gender": (r["gender"] or None) and r["gender"][:10],
            "phone_hash": pii_hash(normalise_phone(phone)),
            "email_hash": pii_hash(normalise_email(email)),
            "source_ref": ref,
            "employee_number": None if number == employee_id else number,
        }
        # Fernet output differs on every call: rewrite an encrypted column only when its plaintext changed.
        if existing is None or not _same_secret(existing.phone_enc, phone):
            values["phone_enc"] = encrypt_pii(phone)
        if existing is None or not _same_secret(existing.email_enc, email):
            values["email_enc"] = encrypt_pii(email)
        if existing is None or not _same_secret(existing.uhid_enc, uhid):
            values["uhid_enc"] = encrypt_pii(uhid)
        m = _upsert(db, existing, Member, {"organisation_id": org.id, "employee_id": employee_id}, values, c, "members")
        db.flush()
        members[ref] = m
        contacts.append((m, relations.get(ref, "other"), phone, email))
        del raw_phone, phone, uhid, email, name

    # A relative listed under the employee's phone or e-mail must not take the employee's account.
    own = {m.number: (phone, email) for m, relation, phone, email in contacts if relation == "self"}
    for m, relation, phone, email in contacts:
        if relation != "self":
            employee_phone, employee_email = own.get(m.number, (None, None))
            phone = None if phone == employee_phone else phone
            email = None if email == employee_email else email
        c[f"users_{link_member(db, m, phone, email)}"] += 1
    del contacts, own  # drop plaintext as soon as it is used

    # certificates (ActiveRegistry)
    seen: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for r in src.execute(
        text(
            'SELECT id, "policyId", "identityId", relationship, status::text AS status, "sumInsured", doj, dos '
            'FROM "ActiveRegistry" WHERE "tenantId" = :t ORDER BY id'
        ),
        {"t": tenant["id"]},
    ).mappings():
        mp, m = policies.get(str(r["policyId"])), members.get(str(r["identityId"]))
        if mp is None or m is None:
            report.skipped["certificate_missing_policy_or_member"] += 1
            continue
        seen.add((mp.id, m.id))
        _upsert(
            db,
            db.scalar(select(Certificate).where(Certificate.master_policy_id == mp.id, Certificate.member_id == m.id)),
            Certificate,
            {"organisation_id": org.id, "master_policy_id": mp.id, "member_id": m.id},
            {
                "relation": map_relation(r["relationship"]),
                "sum_insured": Decimal(str(r["sumInsured"])).quantize(Decimal("0.01")),
                "status": r["status"],
                "date_of_joining": _d(r["doj"]),
                "date_of_exit": _d(r["dos"]),
            },
            c,
            "certificates",
        )
        if r["status"] in ("TERMINATED", "INACTIVE", "ARCHIVED"):
            c["certificates_inactive"] += 1
    db.flush()

    # rows we hold for this org's master policies that the source no longer returns: reported, never deleted
    if limit is None:
        for cert in db.scalars(
            select(Certificate).where(
                Certificate.organisation_id == org.id,
                Certificate.master_policy_id.in_([p.id for p in policies.values()]),
            )
        ):
            if (cert.master_policy_id, cert.member_id) not in seen:
                report.absent_certificate_refs.append(str(cert.id))
                if cert.status in ACTIVE_CERT_STATUSES:  # flag, never delete; a return to the source reactivates it
                    cert.status = "INACTIVE"
                    c["certificates_absent_flagged"] += 1

    for m in members.values():
        c["employee_policies_changed"] += materialise_member_policies(db, m)

    if apply and report.failed:
        report.applied = False  # a wrong key must not leave a half-imported organisation behind
        db.rollback()
    elif apply:
        db.commit()
    else:
        db.rollback()
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--org", required=True, help="dhAIrya Tenant.code")
    ap.add_argument("--apply", action="store_true", help="write to Capitup (default: dry run, rolled back)")
    ap.add_argument("--limit", type=int, help="import at most N members (testing)")
    ap.add_argument("--report", help="write the JSON report (counts and ids only) to this file")
    args = ap.parse_args(argv)

    # Settings reads backend/.env as well as the environment; plain os.environ would miss the file.
    s = Settings()  # read now, not the cached copy
    url = s.dhairya_database_url.get_secret_value() if s.dhairya_database_url else None
    pii_key = s.dhairya_pii_key.get_secret_value() if s.dhairya_pii_key else None
    if not url:
        print("DHAIRYA_DATABASE_URL is not set", file=sys.stderr)
        return 2
    from app.core.db import SessionLocal

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        src = open_source(url, s.dhairya_schema)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    with src, SessionLocal() as db:
        try:
            report = run_import(src, db, args.org, apply=args.apply, limit=args.limit, source_key=pii_key)
        except (LookupError, ImportConflict, ImportFailed) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    out = json.dumps(report.as_dict(), indent=2)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(out)
    print(out)
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
