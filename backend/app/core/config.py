from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (or a local, git-ignored .env).

    Nothing secret has a usable default: production startup fails if secrets are missing.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "InsureIQ API"
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = []

    database_url: str = "postgresql+psycopg://insure:insure@localhost:5432/insure"
    redis_url: str = "redis://localhost:6379/0"
    tasks_eager: bool = True  # run background jobs inline (dev/test). False in staging/production.

    # Auth
    jwt_secret: str = "dev-only-insecure-secret-change-me"
    otp_hmac_secret: str = "dev-only-insecure-otp-secret"
    # PII at rest (group/GMC member phone, email, UHID). Fernet key (urlsafe base64) + HMAC key for matching.
    # Dev defaults are public on purpose and are refused in production. Rotating the Fernet key needs a re-encrypt.
    pii_encryption_key: str = "dev-only-insecure-pii-key-AAAAAAAAAAAAAAAAA="
    pii_hmac_key: str = "dev-only-insecure-pii-hmac-key"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 30
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    otp_resend_cooldown_seconds: int = 30
    otp_max_requests_per_hour: int = 20  # per phone number or email address
    # Login codes go to a mobile number by WhatsApp and to an email address by email (the fallback).
    # "console" prints the code to the server log (dev only; refused in production). No SMS.
    whatsapp_sender: Literal["console", "meta"] = "console"
    # Meta WhatsApp Cloud API with an approved AUTHENTICATION template (copy-code button).
    whatsapp_phone_number_id: str | None = None
    whatsapp_access_token: str | None = None  # permanent system-user token, from the secrets manager
    whatsapp_template_name: str | None = None
    # Must match the approved template's language code exactly: capitup_login_code is "en", not "en_US".
    whatsapp_template_language: str = "en"
    whatsapp_api_version: str = "v27.0"
    email_sender: Literal["console", "smtp"] = "console"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    email_from: str = "CapitUp <no-reply@capitupindia.com>"
    # Store-review demo login. Set ONLY via environment in the review environment.
    review_login_identifier: str | None = None
    review_login_code: str | None = None
    privacy_policy_version: str = "2026-10-01"
    # Version of the optional "CapitUp may contact me" text the user agreed to.
    contact_consent_version: str = "2026-11-10"
    # Version of the optional "let CapitUp AI read my policies" consent. Without it, nothing of the user's is ever
    # sent to an AI or embedding provider: uploads get a basic on-server reading and Ask AI stays off.
    ai_consent_version: str = "2026-12-08"

    # "Find your company cover": an employee claims their GMC by company + employee ID + date of birth.
    # Failures are counted in the database (not in memory), so a restart or a second replica doesn't reset them.
    gmc_claim_max_failures_per_user: int = 5
    gmc_claim_max_failures_per_member: int = 10  # across all accounts: stops guessing one colleague's birthday
    gmc_claim_lock_hours: int = 24
    # when_available: if the roster holds a mobile number for the employee, it must equal the OTP-verified number
    # of the account claiming the cover (employee ID and birthday are known to colleagues and HR). off: ID + DOB only.
    gmc_claim_phone_check: Literal["off", "when_available"] = "when_available"

    # "Coming soon" features: off until the partner approvals they need exist (docs/ROADMAP-COMING-SOON.md).
    feature_gmail_import: bool = False  # needs Google OAuth restricted-scope verification + CASA security assessment
    feature_digilocker: bool = False  # needs DigiLocker requester registration (API Setu) + agreement
    feature_email_forward_import: bool = False  # needs an inbound mail domain (e.g. Cloudflare Email Routing)

    # Storage
    storage_backend: Literal["local", "s3"] = "local"
    local_storage_path: str = "./var/storage"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None  # set for Cloudflare R2
    s3_region: str = "ap-south-1"
    signed_url_ttl_seconds: int = 300

    # Insurer e-card PDFs, read from dhAIrya's bucket (app/services/ecard_files.py). Separate from the storage above
    # on purpose: give these a read-only token for that one bucket.
    ecard_storage: Literal["off", "local", "s3"] = "off"
    ecard_local_path: str = "./var/ecards"
    ecard_bucket: str | None = None
    ecard_endpoint_url: str | None = None  # https://<account id>.r2.cloudflarestorage.com
    ecard_access_key_id: str | None = None
    ecard_secret_access_key: SecretStr | None = None

    # Source of the manual dhAIrya import (python -m app.scripts.import_dhairya).
    dhairya_database_url: SecretStr | None = None
    dhairya_schema: str | None = None
    dhairya_pii_key: SecretStr | None = None
    # Group (GMC) policies run to 100+ pages of wording. The AI reads at most ~60k characters of it, schedule pages
    # first (app/ai/guardrails.fit_pages), so long text PDFs are accepted. Scanned pages cost one OCR call each,
    # so only the first max_ocr_pages of a scanned PDF are read; the schedule is almost always at the front.
    max_upload_bytes: int = 40 * 1024 * 1024
    max_pdf_pages: int = 200
    max_ocr_pages: int = 30

    # AI
    ai_provider: Literal["claude", "openai", "gemini", "mock"] = "mock"
    anthropic_api_key: str | None = None
    claude_model: str = "claude-sonnet-5-5"
    openai_api_key: str | None = None
    openai_model: str = "gpt-6-luna"  # replaces gpt-4.1-mini, which OpenAI shuts down on 14 Jan 2027
    # Reasoning models (gpt-5*, gpt-6*, o-series) think before answering. Effort none|low|medium|high; unset = "low"
    # for those models (reading a policy is careful copying, not deep reasoning), ignored for other models.
    openai_reasoning_effort: Literal["none", "low", "medium", "high"] | None = None
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    embedding_provider: Literal["openai", "gemini", "local", "hashing"] = "hashing"
    # Self-hosted, multilingual (100+ languages incl. Hindi). Output is zero-padded to embedding_dim.
    local_embedding_model: str = "BAAI/bge-m3"
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    ai_timeout_seconds: float = 60.0
    rag_top_k: int = 6

    # Notifications
    push_sender: Literal["log", "fcm"] = "log"
    fcm_project_id: str | None = None
    fcm_service_account_json: str | None = None  # JSON contents, injected from the secrets manager
    # Or a path to the downloaded key file (local testing). Never commit the file; it is git-ignored.
    fcm_service_account_file: str | None = None
    renewal_reminder_days: list[int] = [90, 60, 30, 15, 7, 1]

    # Rate limiting: "memory" (single process) or "redis" (shared across replicas)
    rate_limit_backend: Literal["memory", "redis"] = "memory"

    # Error tracking (Sentry). Unset = off. No personal data is sent (app/core/observability.py).
    sentry_dsn: str | None = None
    sentry_traces_sample_rate: float = 0.0

    # Admin API (read-mostly ops view). Unset = admin disabled.
    admin_api_token: str | None = None

    # Group cover: a room-rent cap below this INR/day is flagged as a gap in /portfolio/consolidated.
    room_rent_low_threshold: float = 5000

    # Leads feed for CapitUp's LMS: only users who opted in to be contacted. Unset = feed disabled.
    leads_api_token: str | None = None

    # OCR
    ocr_provider: Literal["tesseract", "paddle", "gemini", "openai", "none"] = (
        "tesseract"  # when Tesseract is missing, falls back to a vision model (Gemini or OpenAI) if a key is set
    )
    ocr_languages: str = "eng+hin"  # tesseract language packs; PaddleOCR uses ocr_paddle_lang
    ocr_paddle_lang: str = "en"

    @model_validator(mode="after")
    def _guard_production(self) -> "Settings":
        if self.env not in ("development", "test", "production"):
            # Staging holds real employee data too: the public dev PII keys are never acceptable there.
            problems = []
            if self.pii_encryption_key.startswith("dev-only"):
                problems.append("PII_ENCRYPTION_KEY must be set")
            if self.pii_hmac_key.startswith("dev-only"):
                problems.append("PII_HMAC_KEY must be set")
            if problems:
                raise ValueError("; ".join(problems))
        if self.env == "production":
            problems = []
            if self.jwt_secret.startswith("dev-only") or len(self.jwt_secret) < 32:
                problems.append("JWT_SECRET must be a strong secret")
            if self.otp_hmac_secret.startswith("dev-only"):
                problems.append("OTP_HMAC_SECRET must be set")
            if len({self.jwt_secret, self.pii_hmac_key, self.pii_encryption_key}) < 3:
                problems.append("JWT_SECRET, PII_HMAC_KEY and PII_ENCRYPTION_KEY must all be different")
            if self.pii_encryption_key.startswith("dev-only"):
                problems.append("PII_ENCRYPTION_KEY must be set")
            else:
                try:
                    Fernet(self.pii_encryption_key.encode())
                except ValueError:
                    problems.append("PII_ENCRYPTION_KEY must be a valid Fernet key")
            if self.pii_hmac_key.startswith("dev-only") or len(self.pii_hmac_key) < 32:
                problems.append("PII_HMAC_KEY must be a strong secret (32+ characters)")
            if self.ai_provider == "mock" or self.embedding_provider == "hashing":
                problems.append("MOCK AI/embedding providers are not allowed in production")
            if self.whatsapp_sender == "console":
                problems.append("WHATSAPP_SENDER=meta is required in production")
            elif not (self.whatsapp_phone_number_id and self.whatsapp_access_token and self.whatsapp_template_name):
                problems.append(
                    "WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN and WHATSAPP_TEMPLATE_NAME must be set"
                )
            if self.email_sender == "console":
                problems.append("EMAIL_SENDER=smtp is required in production")
            elif not self.smtp_host:
                problems.append("SMTP_HOST must be set")
            elif self.smtp_security == "none":
                problems.append("SMTP_SECURITY must be starttls or ssl in production")
            if self.storage_backend == "local":
                problems.append("local storage is not allowed in production")
            if self.push_sender == "log":
                problems.append("PUSH_SENDER=fcm is required in production")
            if self.rate_limit_backend == "memory":
                problems.append("RATE_LIMIT_BACKEND=redis is required in production")
            if self.admin_api_token is not None and len(self.admin_api_token) < 32:
                problems.append("ADMIN_API_TOKEN must be at least 32 characters")
            if self.tasks_eager:
                problems.append("TASKS_EAGER must be false in production")
            if problems:
                raise ValueError("; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
