import pytest
from cryptography.fernet import Fernet

from app.core import crypto
from app.core.config import Settings

PROD = dict(
    env="production",
    jwt_secret="x" * 40,
    otp_hmac_secret="y" * 40,
    ai_provider="claude",
    embedding_provider="openai",
    whatsapp_sender="meta",
    whatsapp_phone_number_id="1234567890",
    whatsapp_access_token="token",
    whatsapp_template_name="capitup_login_code",
    email_sender="smtp",
    smtp_host="smtp.example.com",
    storage_backend="s3",
    push_sender="fcm",
    rate_limit_backend="redis",
    tasks_eager=False,
)


def test_round_trip_and_ciphertext_differs():
    blob = crypto.encrypt_pii("+919000000031")
    assert b"9000000031" not in blob and blob.startswith(crypto.KEY_ID)
    assert crypto.decrypt_pii(blob) == "+919000000031"
    assert crypto.encrypt_pii(None) is None and crypto.encrypt_pii("") is None


def test_wrong_key_or_corrupt_value_raises_without_leaking():
    with pytest.raises(crypto.PiiDecryptError):
        crypto.decrypt_pii(b"1.not-a-token")
    with pytest.raises(crypto.PiiDecryptError):
        crypto.decrypt_pii(b"9.whatever")


def test_hash_is_stable_keyed_and_not_the_value():
    h = crypto.pii_hash("+919000000031")
    assert h == crypto.pii_hash("+919000000031") and len(h) == 64 and "9000000031" not in h
    assert h != crypto.pii_hash("+919000000032") and crypto.pii_hash(None) is None


def test_production_refuses_dev_pii_keys():
    with pytest.raises(ValueError, match="PII_ENCRYPTION_KEY"):
        Settings(**PROD, pii_hmac_key="h" * 40)
    with pytest.raises(ValueError, match="PII_HMAC_KEY"):
        Settings(**PROD, pii_encryption_key=Fernet.generate_key().decode())
    with pytest.raises(ValueError, match="valid Fernet"):
        Settings(**PROD, pii_encryption_key="not-a-key", pii_hmac_key="h" * 40)
    ok = Settings(**PROD, pii_encryption_key=Fernet.generate_key().decode(), pii_hmac_key="h" * 40)
    assert ok.env == "production"
