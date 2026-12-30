"""The insurer's e-card PDFs, read from the bucket dhAIrya keeps them in (Cloudflare R2). Read-only.

A hospital card carries someone's health cover, so the lookup is deliberately narrow: a file is used only when its
name is exactly the member's employee id and it sits in this company's own folder, or under this policy's number.
Nothing about the path comes from the app. A card that cannot be placed with certainty is not shown.

Layouts accepted (TYPE is BASE; other card types are ignored):
    ecards/<company id or full company name>/[<policy number or UNKNOWN_POLICY>/][BASE/]<id>.pdf
    ecards/<any folder>/<this policy number>/[BASE/]<id>.pdf      (only if a single folder has it)
A bulk upload's "<time>_<uuid>_" prefix on the file name is accepted; the newest wins.
"""

import logging
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings

log = logging.getLogger(__name__)

ROOT = "ecards/"
MAX_BYTES = 10 * 1024 * 1024
LISTING_TTL = 300
_UPLOAD_PREFIX = re.compile(r"^\d+_[0-9A-F-]{36}_")
_NO_POLICY = ("UNKNOWN_POLICY", "UNKNOWN")


class ECardSource(Protocol):
    def keys(self) -> list[str]: ...

    def read(self, key: str) -> bytes: ...


class LocalECards:
    """A folder laid out like the bucket, for development and tests."""

    def __init__(self, root: str):
        self.root = Path(root).resolve()

    def keys(self) -> list[str]:
        return [p.relative_to(self.root).as_posix() for p in (self.root / "ecards").rglob("*") if p.is_file()]

    def read(self, key: str) -> bytes:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("key outside the e-card folder")
        with path.open("rb") as f:
            return f.read(MAX_BYTES + 1)


class S3ECards:
    """R2 or any S3-compatible bucket. Only lists and gets; give it a token that can do no more."""

    def __init__(self, bucket: str, endpoint_url: str | None, key_id: str | None, secret: str | None):
        import boto3

        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            region_name="auto",
            endpoint_url=endpoint_url,
            aws_access_key_id=key_id,
            aws_secret_access_key=secret,
        )
        self._listing: tuple[float, list[str]] | None = None

    def keys(self) -> list[str]:
        if self._listing is None or time.monotonic() - self._listing[0] > LISTING_TTL:
            pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=ROOT)
            self._listing = (time.monotonic(), [o["Key"] for page in pages for o in page.get("Contents", [])])
        return self._listing[1]

    def read(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read(MAX_BYTES + 1)


@lru_cache
def get_source() -> ECardSource | None:
    s = get_settings()
    if s.ecard_storage == "local":
        return LocalECards(s.ecard_local_path)
    if s.ecard_storage == "s3" and s.ecard_bucket:
        secret = s.ecard_secret_access_key.get_secret_value() if s.ecard_secret_access_key else None
        return S3ECards(s.ecard_bucket, s.ecard_endpoint_url, s.ecard_access_key_id, secret)
    return None


def folder_name(value: str) -> str:
    """How dhAIrya writes a name or number as a folder: upper case, separators to "_", nothing else odd."""
    return re.sub(r"[^A-Z0-9\-_]", "", re.sub(r"[/\s.]+", "_", value.strip().upper()))


def _squash(value: str) -> str:
    """A policy number with its separators gone: "1234/X/56" and "1234X56" are the same number."""
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def file_names(employee_number: str) -> set[str]:
    """File names (upper case) a card for this employee number may have. The family shares the employee's card."""
    i = employee_number.strip()
    if not i or ".." in i:
        return set()
    forms = (i, re.sub(r"[/\s.\-]+", "_", i), re.sub(r"[/\s._]+", "-", i))
    return {f"{form.upper()}.PDF" for form in forms if "/" not in form and "\\" not in form}


def candidates(
    keys: list[str],
    *,
    company_id: str | None,
    company_name: str,
    policy_number: str,
    names: set[str],
) -> list[str]:
    """The member's keys, best first."""
    policy = _squash(policy_number)
    if len(policy) < 6 or policy.startswith("UNKNOWN"):  # too generic to identify one client
        policy = ""
    companies = [c for c in ((company_id or "").upper(), folder_name(company_name)) if c]
    # A field holding two numbers: either one, but only inside the company's own folder.
    numbers = {t for t in map(_squash, policy_number.split()) if len(t) >= 10} | ({policy} if policy else set())
    no_policy = {_squash(p) for p in _NO_POLICY if p}

    found: list[tuple[int, str, str]] = []  # rank, file name, key
    by_policy: list[tuple[str, str, str]] = []  # company folder, file name, key
    for key in keys:
        parts = key.upper().split("/")
        if len(parts) < 3 or parts[0] != "ECARDS" or ".." in parts or "." in parts:
            continue
        *folders, filename = parts[1:]
        if filename not in names and _UPLOAD_PREFIX.sub("", filename) not in names:
            continue
        company, rest = folder_name(folders[0]), folders[1:]  # hand-typed folders carry odd spaces
        if rest and rest[-1] == "BASE":
            rest = rest[:-1]
        if len(rest) > 1:
            continue
        middle = _squash(rest[0]) if rest else ""
        if rest and middle not in numbers | no_policy:
            continue
        if company in companies:
            # This policy's folder first, then one without a policy.
            found.append((companies.index(company) * 2 + (0 if middle in numbers else 1), filename, key))
        elif policy and middle == policy:
            by_policy.append((company, filename, key))

    ordered = sorted(found, key=lambda f: (f[0], _newest(f[1])))
    result = [key for _, _, key in ordered]
    if len({c for c, _, _ in by_policy}) == 1:  # two folders claiming the same policy: don't guess
        result += [key for _, _, key in sorted(by_policy, key=lambda f: _newest(f[1]))]
    return result


def _newest(filename: str) -> int:
    stamp = filename.split("_", 1)[0]
    return -int(stamp) if _UPLOAD_PREFIX.match(filename) else 0


def find_pdf(source: ECardSource, **lookup) -> bytes | None:
    for key in candidates(source.keys(), **lookup):
        data = source.read(key)
        start = data[:1029].find(b"%PDF-")  # some insurer systems write blank lines before the header
        if start >= 0 and len(data) <= MAX_BYTES:
            return data[start:]
        log.warning("e-card file is not a usable PDF")  # never the key: it holds an employee id
    return None
