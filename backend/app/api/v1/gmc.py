"""Employee self-service for company (GMC) cover: find your company, claim the cover, e-cards, analysis.

The organisation in every read comes from the caller's account; the only org id a client sends is the one in the
claim form, and a wrong one gives the same answer as any other mismatch (see app/services/gmc_claim.py).
"""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser, client_ip
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.services import gmc_claim

router = APIRouter(tags=["gmc"])


class CompanyOut(BaseModel):
    id: uuid.UUID
    name: str


class ClaimIn(BaseModel):
    organisation_id: uuid.UUID
    employee_id: str = Field(min_length=1, max_length=60)
    date_of_birth: date


class CoverStatusOut(BaseModel):
    linked: bool
    organisation_name: str | None
    policy_ids: list[uuid.UUID]
    attempts_left: int
    locked: bool


class ClaimOut(BaseModel):
    organisation_name: str
    policy_ids: list[uuid.UUID]


class ECardOut(BaseModel):
    id: uuid.UUID
    policy_id: uuid.UUID | None
    member_name: str
    relation: str
    date_of_birth: date | None
    gender: str | None
    employee_id: str
    uhid: str | None
    organisation_name: str
    insurer: str
    tpa_name: str | None
    policy_number: str
    policy_name: str | None
    valid_from: date
    valid_to: date
    sum_insured: Decimal
    status: str


class FeatureFlagsOut(BaseModel):
    gmc_claim: bool = True
    gmail_import: bool
    digilocker: bool
    email_forward_import: bool
    ai_consent_version: str


@router.get("/gmc/companies", response_model=list[CompanyOut])
def companies(db: DB, user: CurrentUser, q: str = Query("", max_length=80)) -> list[CompanyOut]:
    limiter.hit(f"gmc_companies:{user.id}", limit=60, window_seconds=600)
    return [CompanyOut(id=o.id, name=o.name) for o in gmc_claim.search_companies(db, q)]


@router.get("/gmc/status", response_model=CoverStatusOut)
def status(db: DB, user: CurrentUser) -> CoverStatusOut:
    return CoverStatusOut(**gmc_claim.cover_status(db, user))


@router.post("/gmc/claim", response_model=ClaimOut)
def claim(body: ClaimIn, db: DB, user: CurrentUser, request: Request) -> ClaimOut:
    limiter.hit(f"gmc_claim:{user.id}", limit=10, window_seconds=600)
    org, policy_ids = gmc_claim.claim_cover(
        db, user, body.organisation_id, body.employee_id, body.date_of_birth, client_ip(request)
    )
    return ClaimOut(organisation_name=org.name, policy_ids=policy_ids)


@router.get("/gmc/ecards", response_model=list[ECardOut])
def ecards(db: DB, user: CurrentUser) -> list[ECardOut]:
    if user.organisation_id is None:
        return []
    return [ECardOut(**c) for c in gmc_claim.ecards(db, user)]


@router.get("/gmc/ecards/{certificate_id}/pdf", response_class=Response)
def ecard_pdf(certificate_id: uuid.UUID, db: DB, user: CurrentUser) -> Response:
    limiter.hit(f"gmc_ecard_pdf:{user.id}", limit=30, window_seconds=600)
    data = gmc_claim.ecard_pdf(db, user, certificate_id)
    return Response(data, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.get("/gmc/policies/{policy_id}/analysis")
def analysis(policy_id: uuid.UUID, db: DB, user: CurrentUser) -> dict:
    return gmc_claim.cover_analysis(db, user, policy_id)


@router.get("/features", response_model=FeatureFlagsOut)
def features(user: CurrentUser) -> FeatureFlagsOut:
    s = get_settings()
    return FeatureFlagsOut(
        gmail_import=s.feature_gmail_import,
        digilocker=s.feature_digilocker,
        email_forward_import=s.feature_email_forward_import,
        ai_consent_version=s.ai_consent_version,
    )
