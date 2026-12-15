"""Tenant isolation for group (GMC) data, in one place.

Every query on organisations' data (master policies, members, certificates) must be built with `scoped(...)`
using the caller's `OrgScope`; a test fails if a bare `select(Member|Certificate|MasterPolicy)` appears in app/api.
Ids belonging to another organisation are reported as 404, never 403, so existence does not leak.
"""

import uuid
from dataclasses import dataclass
from typing import Annotated, Protocol

from fastapi import Depends
from sqlalchemy import Select, select

from app.api.deps import DB, CurrentUser
from app.core.errors import AppError
from app.models import Organisation, User

EMPLOYEE = "employee"
HR_ADMIN = "hr_admin"
ORG_ROLES = (EMPLOYEE, HR_ADMIN)


class _HasOrg(Protocol):
    organisation_id: uuid.UUID


@dataclass(frozen=True)
class OrgScope:
    user: User
    organisation_id: uuid.UUID
    role: str  # employee | hr_admin


@dataclass(frozen=True)
class AdminOrgScope:
    """Scope for staff (X-Admin-Token) acting on one explicitly named organisation."""

    organisation_id: uuid.UUID


def org_scope(user: CurrentUser, db: DB) -> OrgScope:
    # `user` was loaded from the users row for this request, so a revoked role or organisation applies at once.
    if user.organisation_id is None or user.org_role not in ORG_ROLES:
        raise AppError("no_organisation", "This account is not linked to an organisation", 403)
    if db.scalar(select(Organisation.status).where(Organisation.id == user.organisation_id)) != "active":
        raise AppError("no_organisation", "This organisation is not active", 403)
    return OrgScope(user=user, organisation_id=user.organisation_id, role=user.org_role)


def require_hr(scope: Annotated[OrgScope, Depends(org_scope)]) -> OrgScope:
    if scope.role != HR_ADMIN:
        raise AppError("forbidden", "HR access is required", 403)
    return scope


def scoped(stmt: Select, model, scope: _HasOrg) -> Select:
    """Restrict a select on a tenant-owned model to the scope's organisation."""
    return stmt.where(model.organisation_id == scope.organisation_id)


HrScope = Annotated[OrgScope, Depends(require_hr)]
EmployeeScope = Annotated[OrgScope, Depends(org_scope)]
