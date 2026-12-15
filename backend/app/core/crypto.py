"""Encryption and match-hashing of personal data held for group (GMC) members.

* `encrypt_pii` / `decrypt_pii`: Fernet (AES-128-CBC + HMAC) with Capitup's own key. The ciphertext carries a key id
  prefix (`1.`) so the key can be rotated later without guessing which key wrote a value.
* `pii_hash`: HMAC-SHA256 of the normalised value. Lets us match a member to a login by phone or email without
  decrypting anything. Not reversible; the HMAC key is separate from the encryption key.

Never log, return or store the plaintext anywhere else. Callers pass values in and out in memory only.
"""

import hashlib
import hmac
import re
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

KEY_ID = b"1."


class PiiDecryptError(Exception):
    """Wrong key, corrupt value or unknown key id. Carries no value, so it is safe to log."""


@lru_cache
def _fernet(key: str) -> Fernet:
    return Fernet(key.encode())


def encrypt_pii(value: str | None) -> bytes | None:
    if value is None or value == "":
        return None
    return KEY_ID + _fernet(get_settings().pii_encryption_key).encrypt(value.encode("utf-8"))


def decrypt_pii(blob: bytes | None) -> str | None:
    if blob is None:
        return None
    raw = bytes(blob)
    if not raw.startswith(KEY_ID):
        raise PiiDecryptError("unknown key id")
    try:
        return _fernet(get_settings().pii_encryption_key).decrypt(raw[len(KEY_ID) :]).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError) as exc:
        raise PiiDecryptError("cannot decrypt") from exc


def normalise_phone(raw: str | None) -> str | None:
    """E.164 `+91XXXXXXXXXX` for Indian mobiles (same form `users.phone` stores), else None."""
    if not raw:
        return None
    digits = re.sub(r"[\s\-()]", "", raw.strip())
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if re.fullmatch(r"0?[6-9]\d{9}", digits):
        digits = "+91" + digits[-10:]
    elif re.fullmatch(r"91[6-9]\d{9}", digits):
        digits = "+" + digits
    return digits if re.fullmatch(r"\+[1-9]\d{7,14}", digits) else None


def normalise_email(raw: str | None) -> str | None:
    if not raw:
        return None
    value = raw.strip().lower()
    return value if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value) else None


def pii_hash(normalised: str | None) -> str | None:
    """HMAC-SHA256 hex of an already normalised phone/email (use normalise_phone / normalise_email first)."""
    if not normalised:
        return None
    return hmac.new(get_settings().pii_hmac_key.encode(), normalised.encode("utf-8"), hashlib.sha256).hexdigest()


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"
