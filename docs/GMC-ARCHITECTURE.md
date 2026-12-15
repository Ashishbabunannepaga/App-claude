# GMC (group mediclaim) architecture, launch scope

Status: design, nothing implemented. Branch `feature/gmc-enterprise`. Source data map: `docs/GMC-DATA-MAP.md`.

Verified against the code. Note: there is no `portfolio*.py`; portfolio insights live in `backend/app/api/v1/intelligence.py`
(`GET /portfolio/insights`) and `backend/app/services/insights.py` (`portfolio_insights(db, user_id)`, `Insight` dataclass,
`SEVERITY_ORDER`, `DISCLAIMER`). Auth today: `deps.get_current_user` (Bearer JWT -> `User`), admin via shared `X-Admin-Token`
(`admin.require_admin`, `settings.admin_api_token`). Latest migration is `0006`. No PII-encryption helper exists in Capitup yet.

## Principles
1. Additive only. Retail flows (`policies.user_id`, `get_owned_policy`) are untouched and keep working.
2. A GMC cover reaches an employee as a normal `Policy` row (`policy_kind='group'`) owned by their `User`, so insights,
   compare, Q&A, clauses and renewals work unchanged. `master_policies` / `certificates` are the employer-side source of truth.
3. Tenant isolation is enforced in one place (`app/api/tenancy.py`), not per endpoint.
4. Launch GMC first: employee read-only view + HR read-only + importer. No endorsements, claims or CD in v1.

## 1. Tables

All PKs `UUID` default `uuid4` (same `_uuid_pk()`), `created_at/updated_at timestamptz` via `TimestampMixin`.

### 1.1 `organisations`
| column | type | notes |
|---|---|---|
| id | UUID PK | |
| code | String(40) NOT NULL | unique; = dhAIrya `Tenant.code` (importer key) |
| name | String(200) NOT NULL | |
| corporate_group | String(200) | |
| gst_number | String(20) | |
| status | String(20) NOT NULL default `active` | `active`/`inactive` |
| source_system | String(20) | `dhairya` / `manual` |
| source_ref | String(64) | dhAIrya `Tenant.id` |

### 1.2 `master_policies` (one employer GMC policy period)
| column | type | notes |
|---|---|---|
| id | UUID PK | |
| organisation_id | UUID FK organisations CASCADE, NOT NULL, index | |
| policy_number | String(80) NOT NULL | |
| start_date | Date NOT NULL | |
| end_date | Date NOT NULL, index | |
| policy_name | String(200) | |
| insurer | String(120) NOT NULL | |
| tpa_name | String(120) | |
| base_sum_insured | Numeric(16,2) | |
| status | String(20) NOT NULL default `active` | `draft/active/expired/archived/renewed` |
| room_rent_limit | String(120) | text, same vocabulary `health_check._room_rent` parses |
| room_rent_pct_si | Numeric(5,2) | e.g. 1.00 = 1% of SI per day |
| room_rent_cap_amount | Numeric(12,2) | absolute per-day cap, if any |
| copay_pct | Numeric(5,2) | 0-100 |
| sub_limits | JSONB NOT NULL default `{}` | `{"maternity":{"amount":50000},"cataract":{"amount":40000}}` |
| waiting_periods | JSONB NOT NULL default `{}` | `{"initial_days":30,"ped_months":0,"maternity_months":9}` |
| benefits | JSONB NOT NULL default `{}` | verbatim dhAIrya `benefitsJson` (raw, for audit) |
| source_system / source_ref | String(20) / String(64) | |
| UNIQUE | `(organisation_id, policy_number, start_date)` | `uq_master_policy_org_number_start` |

### 1.3 `members` (an insured person within an organisation)
| column | type | notes |
|---|---|---|
| id | UUID PK | |
| organisation_id | UUID FK CASCADE NOT NULL, index | |
| employee_id | String(60) NOT NULL | employee code; UNIQUE `(organisation_id, employee_id)` |
| full_name | String(120) NOT NULL | |
| date_of_birth | Date | |
| gender | String(10) | |
| email_enc, phone_enc, uhid_enc | LargeBinary | Fernet ciphertext, Capitup key (see 4.4) |
| email_hash, phone_hash | String(64), index | HMAC-SHA256 of normalised value, for matching |
| user_id | UUID FK users SET NULL, index | linked Capitup user, null until matched |
| link_status | String(20) default `unlinked` | `unlinked/linked/ambiguous` |
| status | String(20) default `active` | |
| source_ref | String(64) | dhAIrya `MemberIdentity.id` |

### 1.4 `certificates` (member x master policy; dhAIrya `ActiveRegistry`)
| column | type | notes |
|---|---|---|
| id | UUID PK | |
| organisation_id | UUID FK NOT NULL, index | denormalised so every query filters it directly |
| master_policy_id | UUID FK master_policies CASCADE NOT NULL, index | |
| member_id | UUID FK members CASCADE NOT NULL, index | |
| relation | String(20) NOT NULL | `self/spouse/child/parent/other`; same vocab as `FamilyMember.relation` (map dhAIrya free text) |
| sum_insured | Numeric(16,2) NOT NULL | per-member SI |
| status | String(20) NOT NULL | `NEW/ACTIVE/INACTIVE/TERMINATED/REACTIVATED/ARCHIVED` (as source) |
| date_of_joining / date_of_exit | Date | dhAIrya `doj` / `dos` |
| policy_id | UUID FK policies SET NULL, unique | the employee-facing `Policy` row, once materialised |
| UNIQUE | `(master_policy_id, member_id)` | |

Dependents: v1 stores each dependent as its own `members` row only if dhAIrya has one; otherwise they appear as
`FamilyMember` rows + `policy_members` links on the materialised `Policy`. Open question Q3.

### 1.5 `network_hospitals` (phase 2, not in 0007)
`id, organisation_id NULL (null = global), insurer String(120), tpa_name String(120), name String(200), city, state,
pincode String(10), cashless Boolean, source_ref`. Index `(insurer, city)`.

### 1.6 Changes to existing tables
- `users.organisation_id UUID NULL FK organisations SET NULL, index`; `users.org_role String(20) NULL`
  (`employee|hr_admin|broker_ops`). Null = retail user (today's behaviour).
- `policies.policy_kind String(10) NOT NULL server_default 'retail'` (`group|retail`; stored as string like `policy_type`,
  with a `PolicyKind(str, enum.Enum)` in `entities.py`; CHECK constraint `ck_policies_policy_kind`).
- `policies.master_policy_id UUID NULL FK master_policies SET NULL, index`.
- Structured coverage columns on `policies`, all nullable (retail rows stay null, extraction may fill later):
  `tpa_name String(120)`, `room_rent_limit String(120)`, `room_rent_pct_si Numeric(5,2)`, `copay_pct Numeric(5,2)`,
  `sub_limits JSONB`, `waiting_periods JSONB`. Same names as `master_policies`; the importer copies them down.
  `health_check.py` and `compare.py` keep reading `policy.details[...]` (`room_rent_limit`, `co_payment`,
  `ped_waiting_period`); the importer also writes those keys into `details` so no reader changes in v1.
- `audit_logs.organisation_id UUID NULL, index` (additive; enables per-tenant audit export).

## 2. Alembic `0007_gmc.py` (`revision="0007"`, `down_revision="0006"`)

upgrade, in this order (matches 0006 style, `op.*` only, no data statements except the server defaults):
1. `create_table organisations` (+ `uq_organisations_code`), then `master_policies`, `members`, `certificates` with their
   unique constraints and indexes (`ix_master_policies_organisation_id`, `ix_master_policies_end_date`, `ix_members_phone_hash`, ...).
2. `add_column users.organisation_id` (nullable, FK, `ix_users_organisation_id`), `users.org_role`.
3. `add_column policies.policy_kind` NOT NULL with `server_default='retail'` (Postgres 11+ makes this a metadata-only change,
   no table rewrite, existing rows read `retail`). Then `create_check_constraint ck_policies_policy_kind`.
4. `add_column` the six nullable coverage columns and `policies.master_policy_id` (+ index).
5. `add_column audit_logs.organisation_id` (+ index).

downgrade reverses 5 -> 1 (drop constraints/indexes, then columns, then tables in FK order: `certificates`, `members`,
`master_policies`, `organisations`). Loses only GMC data; retail data untouched.
Safety: no NOT NULL without default on populated tables, no type changes, no renames, no backfill. Deploy order: migrate
first, then code (old code ignores new columns). Gate: `alembic upgrade head && alembic downgrade 0006 && alembic upgrade head`
in CI against Postgres (tests already use Postgres; pgvector required).

## 3. Tenant isolation and roles

### 3.1 Roles on current auth
| role | stored as | how authenticated |
|---|---|---|
| retail user | `users.organisation_id IS NULL` | unchanged (phone OTP -> JWT) |
| employee | `users.org_role='employee'`, `organisation_id` set | same OTP login; the importer links them (4.5) |
| hr_admin | `users.org_role='hr_admin'` | same OTP login; set by broker_ops only |
| broker_ops | Capitup staff | v1: existing `X-Admin-Token` (`require_admin`); later: staff accounts |

The JWT stays `sub=user_id` only (see `create_access_token`). Org and role are read from the `users` row on every request in
`get_current_user`, so revoking a role takes effect immediately and a token can never carry a stale tenant.

### 3.2 One shared helper: `backend/app/api/tenancy.py`
```python
@dataclass(frozen=True)
class OrgScope:
    user: User
    organisation_id: uuid.UUID
    role: str                       # employee | hr_admin

def org_scope(user: CurrentUser) -> OrgScope: ...      # 403 "no_organisation" if user.organisation_id is None
def require_hr(scope: Annotated[OrgScope, Depends(org_scope)]) -> OrgScope: ...  # 403 unless role == hr_admin
def scoped(stmt, model, scope: OrgScope): return stmt.where(model.organisation_id == scope.organisation_id)
```
Rules (enforced in review and by test 6.2):
- Every query on `master_policies`, `members`, `certificates`, `network_hospitals` goes through `scoped(...)`; there is no
  other import path to those models in `app/api/**` (a test greps for it).
- Employee reads additionally filter `Certificate.member_id IN (members where user_id == scope.user.id)`; employees never
  see other members of the org.
- Path IDs from another organisation return 404 (`NotFound`), not 403, to avoid existence leaks (same as `get_owned_policy`).
- HR responses use masked PII (reuse `admin.mask_phone`); no document text or decrypted UHID ever leaves the API.
- Defence in depth (phase 2): Postgres RLS on the four tables with `SET LOCAL app.org_id` per request in `get_db`.
- Every HR/broker read of another person's data calls `audit(db, "org_read", user.id, entity=..., organisation_id=...)`
  (extend `audit()` with an explicit `organisation_id` kwarg, default None).

### 3.3 Replacing the shared `X-Admin-Token` (later phase, not v1)
1. v1 keeps the token for `broker_ops`; new `/admin/organisations/*` endpoints reuse `require_admin` and take an explicit
   `organisation_id` path param, always audited.
2. Phase 2: `users.org_role='broker_ops'` with `organisation_id NULL` + allow-list of org IDs table `broker_org_access`
   (`user_id, organisation_id`); per-person identity in `audit_logs.user_id` (today it is `None` for admin calls).
3. Phase 3: SSO + MFA in front (the existing TODO in `admin.py`), then delete `admin_api_token`.

## 4. Importer: `backend/app/scripts/import_dhairya.py`

Run: `python -m app.scripts.import_dhairya --org TENANTCODE [--apply] [--limit N] [--report out.json]`
(matches existing scripts in `app/scripts/`).

### 4.1 Read-only source
- `DHAIRYA_DATABASE_URL` env (distinct from Capitup `DATABASE_URL`); connect with `options=-c default_transaction_read_only=on`
  and issue only `SELECT`. Recommend a dedicated read-only role. dhAIrya is Prisma, so table names are the model names
  (`"Tenant"`, `"Policy"`, `"MemberIdentity"`, `"ActiveRegistry"`, `"PolicyRule"`) - verify on the actual DB before first run.
- Env for decryption: `DHAIRYA_PII_KEY` (source key; DATA-MAP: derived from its `JWT_SECRET`, or `PII_ENCRYPTION_KEY`).
  Capitup side: new `PII_ENCRYPTION_KEY` + `PII_HMAC_KEY` in `Settings` (required in production, per `_guard_production`).
- Documents/R2 copy is a separate step (`--with-documents`, needs read-only R2 creds); out of the first cut.

### 4.2 Dry-run default
No writes unless `--apply`. Dry run executes the whole mapping in one transaction that is rolled back, and prints counts:
`organisations new/updated, master_policies new/updated/unchanged, members new/updated, certificates new/updated/terminated,
users matched/ambiguous/unmatched, rows skipped with reason code`. The report contains only counts, source IDs and reason
codes, never names, phones, emails or UHIDs.

### 4.3 Idempotent upserts (Postgres `INSERT ... ON CONFLICT DO UPDATE`)
| target | conflict key | update set |
|---|---|---|
| `organisations` | `(code)` | name, corporate_group, gst_number, status |
| `master_policies` | `(organisation_id, policy_number, start_date)` | all non-key columns incl. coverage + `benefits` |
| `members` | `(organisation_id, employee_id)` | name, dob, gender, enc/hash columns, status; never overwrite `user_id` / `link_status` if already `linked` |
| `certificates` | `(master_policy_id, member_id)` | relation, sum_insured, status, dates |
Re-running yields zero diffs (asserted in tests). Rows missing from source are NOT deleted; certificates absent from
source for an active policy are only reported. Terminated source rows set `status`, never delete.
Coverage extraction from `benefitsJson` / `PolicyRule`: best-effort into `room_rent_*`, `copay_pct`, `sub_limits`,
`waiting_periods`; anything unparsed stays only in `benefits` and the report lists the policy as `coverage_unparsed`.

### 4.4 PII handling
- Decrypt source phone/UHID in memory, immediately re-encrypt with Capitup Fernet key (`app/core/crypto.py`, new:
  `encrypt_pii`, `decrypt_pii`, `pii_hash`). Store ciphertext + HMAC hash; plaintext never touches disk, logs, `meta`, or the report.
- Logging: no f-string of row values; log only `source_ref` IDs and counters. A test patches the logger and asserts no
  phone/email/UHID substring appears (6.4).
- Failed decrypt: row skipped, reason `pii_decrypt_failed`, run exits non-zero if >0 (wrong key must not silently import blanks).
- Account purge keeps the roster row (`employee_id`, name, date of birth) on purpose: it is the employer's record. Only the
  user link, encrypted contact fields and their match hashes are cleared.
- DPDP: employer is data fiduciary for employee data; the user's own `consent_at` is still collected on first login. Importing
  does not create a `contact_consent`. Deleting a user (`deletion_requested_at`) nulls `members.user_id` and the enc columns.

### 4.5 Linking member -> Capitup user
Normalise: phone -> E.164 `+91XXXXXXXXXX` (strip spaces/zeros, same form `users.phone` stores - confirm in `auth_service`);
email -> lowercased/trimmed. Match on `users.phone` first, then `users.email`. Exactly one hit -> set `members.user_id`,
`link_status='linked'`, set `users.organisation_id` + `org_role='employee'`. More than one, or phone and email point to
different users -> `ambiguous`, no link, listed in report. No hit -> stays `unlinked`; linking runs again at login
(`auth_service` post-verify hook: look up `members.phone_hash`) so employees who sign up later attach automatically.
A user already tied to another organisation is never re-pointed (`ambiguous`, reason `user_in_other_org`).

### 4.6 Materialising the employee `Policy`
For each linked certificate: upsert `Policy(user_id, policy_kind='group', master_policy_id, source='gmc', verified=True,
policy_type='health', insurer, plan_name=policy_name, policy_number, start_date, end_date, sum_insured=certificate.sum_insured,
premium=None, tpa_name, coverage columns, details={...mapped keys...})` keyed on `certificates.policy_id`; link dependents
via `FamilyMember` + `policy_members`. `Policy.source` is `String(20)`: `gmc` fits.

## 5. `GET /api/v1/portfolio/consolidated`

Lives in `intelligence.py` next to `portfolio_insights`; logic in `app/services/insights.py` (new `consolidated(db, user_id)`).
Auth: `CurrentUser`; scoped strictly by `Policy.user_id == user.id` (retail and group alike); no org param, so no cross-tenant
surface. Group policies are visible to the user only because they were materialised onto their own user row.

Response (`ConsolidatedOut` in `app/schemas/policy.py`):
```json
{
  "as_of": "2026-12-03",
  "totals": {"health_sum_insured": 1500000, "policy_count": 3, "group_count": 1, "retail_count": 2},
  "policies": [{
    "id": "uuid", "kind": "group|retail", "policy_type": "health", "insurer": "", "plan_name": "",
    "organisation_name": "Acme Ltd | null", "sum_insured": 500000, "end_date": "2027-03-31",
    "days_to_expiry": 118, "status": "active|expiring_soon|expired|unknown",
    "room_rent_limit": "1% of SI", "copay_pct": 10, "has_topup": false, "verified": true
  }],
  "gaps": [{"id": "gap:no-topup", "severity": "medium", "title": "", "detail": "", "policy_id": null}],
  "renewals": [{"policy_id": "uuid", "end_date": "2027-03-31", "days_to_expiry": 118, "kind": "group"}],
  "disclaimer": "<insights_service.DISCLAIMER>"
}
```
Rules (reuse, do not fork): policy loading and `policy_status`/`days_to_expiry` from `policy_service`; renewal/pending/health
insights reuse `portfolio_insights` output (call it, merge by id, same `Insight` shape and severity order); only NEW rules
added in `consolidated`:
- `gap:no-topup` (medium): live health total SI < INR 10,00,000 equivalent and no policy with `details.plan_type` in
  topup/super-topup. Definition of "top-up" needs a reliable field (Q5); until then flag only `unknown`.
- `gap:low-room-rent` (medium): live health policy with `room_rent_pct_si` <= 1 or `room_rent_cap_amount` below a
  configurable `settings.room_rent_low_threshold` (default 5000/day), or `health_check` grades room rent `attention`.
- `gap:group-only-cover` (medium): the only live health policy is `kind=group` (cover ends with employment; this is the
  most important GMC message). Wording factual, no product/insurer recommendation (IRDAI rule stated in `insights.py`).
- `gap:high-copay` (info): `copay_pct >= 10`.
- `gap:group-ends-soon` (high): group policy `days_to_expiry <= 30`.
Sorted by `SEVERITY_ORDER`; `renewals` sorted by `end_date` asc, expired included flagged. Never names or ranks insurers.
Existing `/portfolio/insights` is unchanged. HR variant (`GET /org/portfolio`, aggregates only, min cohort size 5) is phase 2.

## 6. Test plan (pytest, `backend/tests/`, Postgres per `conftest.py`; add `test_gmc_*.py`)

Fixtures: `org_a`, `org_b` (two `Organisation`s), `emp_a1`, `emp_a2` (users in A), `hr_a`, `emp_b1`, `retail_user`,
a `master_policy` per org, `certificate`s, `Policy(policy_kind='group')` per linked employee.

### 6.1 Migration (`test_gmc_migration.py`)
1. `test_0007_upgrade_downgrade_roundtrip`: upgrade head, downgrade `0006`, upgrade head, no error.
2. `test_existing_policies_default_to_retail`: insert policy at 0006, upgrade, `policy_kind == 'retail'`, new columns NULL.
3. `test_policy_kind_check_constraint_rejects_unknown`.
4. `test_master_policy_unique_org_number_start`.

### 6.2 Tenant isolation (`test_gmc_isolation.py`)
5. `test_employee_sees_only_own_certificates`: emp_a1 lists certificates -> only theirs, never emp_a2's.
6. `test_hr_a_cannot_read_org_b_master_policy` -> 404.
7. `test_hr_a_cannot_read_org_b_member` -> 404 (and same status/body as a random UUID: no existence leak).
8. `test_hr_a_member_list_excludes_org_b` (counts equal org A only).
9. `test_employee_cannot_call_hr_endpoints` -> 403.
10. `test_retail_user_without_org_gets_403_on_org_endpoints`.
11. `test_org_id_in_query_or_body_is_ignored`: pass `?organisation_id=<B>` as hr_a -> still A data.
12. `test_role_revocation_is_immediate`: set `org_role=None`, same token now 403.
13. `test_consolidated_does_not_leak_other_users_group_policies`: emp_a1 and emp_b1 each see only own policies.
14. `test_all_gmc_queries_use_scoped_helper`: static check, no `select(Certificate|Member|MasterPolicy)` in `app/api` outside `tenancy.scoped`.
15. `test_admin_endpoint_requires_token_and_writes_audit_with_org_id`.
16. `test_hr_responses_mask_pii` (no full phone/email, no `uhid` field).

### 6.3 Importer (`test_gmc_import.py`; source = a throwaway second Postgres schema seeded with dhAIrya-shaped tables)
17. `test_dry_run_writes_nothing` (row counts unchanged, report has counts).
18. `test_apply_creates_org_policy_members_certificates`.
19. `test_apply_twice_is_idempotent` (zero diffs, same row counts and IDs).
20. `test_changed_source_updates_in_place`.
21. `test_same_policy_number_different_start_date_creates_new_master_policy`.
22. `test_same_employee_id_in_two_orgs_stays_separate`.
23. `test_source_connection_is_read_only` (any INSERT on the source connection raises).
24. `test_missing_source_rows_not_deleted`.
25. `test_terminated_certificate_updates_status`.
26. `test_bad_pii_key_skips_rows_and_exits_nonzero`.

### 6.4 PII
27. `test_phone_and_uhid_stored_encrypted` (column bytes != plaintext; `decrypt_pii` round-trips).
28. `test_importer_logs_and_report_contain_no_pii` (caplog + report JSON scanned for seeded phone/email/UHID/names).
29. `test_audit_meta_has_no_pii`.
30. `test_user_deletion_clears_member_link_and_enc_columns`.

### 6.5 Linking
31. `test_link_by_phone`, 32. `test_link_by_email_when_no_phone`, 33. `test_phone_normalisation_variants` (`+91`, `0`, spaces),
34. `test_ambiguous_match_not_linked`, 35. `test_user_in_other_org_not_relinked`, 36. `test_late_signup_links_at_login`.

### 6.6 Consolidated endpoint (`test_gmc_consolidated.py`)
37. `test_retail_only_user_matches_insights_baseline` (no regression; `/portfolio/insights` unchanged).
38. `test_group_plus_retail_totals_and_kinds`.
39. `test_gap_no_topup`, 40. `test_gap_low_room_rent`, 41. `test_gap_group_only_cover`, 42. `test_gap_group_ends_soon`.
43. `test_renewals_sorted_and_expired_flagged`.
44. `test_unverified_and_expired_excluded_from_totals`.
45. `test_no_insurer_recommendation_text` (reuse the guardrail style in `test_ai_guardrails.py`).
46. `test_unauthenticated_401`.

## 7. Risks and open questions

Risks
- R1 Cross-tenant leak is the existential risk. Mitigation: single helper, 404-not-403, tests 5-16, phase-2 RLS.
- R2 Shared admin token has no identity; broker actions on employer data are unattributable until phase 2.
- R3 Dual source of truth (dhAIrya vs Capitup). v1 is one-way import with no write-back; define who owns edits (Q1).
- R4 Coverage parsing from free-form `benefitsJson` will be partial; wrong structured values would produce false gap alerts.
  Mitigate: report `coverage_unparsed`, show gaps only when the field is non-null, keep `benefits` raw.
- R5 PII key handling: source key derived from dhAIrya `JWT_SECRET`; rotating it breaks decryption. Capitup key loss makes
  stored PII unrecoverable (hash columns still match). Store both in the secrets manager; add key id prefix for rotation.
- R6 Employer data visibility in a consumer app: employee must be told their employer shared membership data (notice text,
  DPDP). Needs legal review before launch; consent copy differs from `consent_version` flow.
- R7 Insights are IRDAI-sensitive; "group cover ends at exit" is factual, product suggestions are not allowed.
- R8 Migration lock/CI: all steps are additive, but run on a snapshot first.

Open questions (need an owner decision)
- Q1 Is dhAIrya permanently the system of record (periodic re-import, cron) or a one-time seed?
- Q2 Does an HR admin log in to the same mobile/web app by OTP, or does HR get a separate portal? Affects `org_role` rollout.
- Q3 Dependents: does dhAIrya hold one `MemberIdentity` per dependent? `ActiveRegistry.relationship` is free text; need the
  actual value set to map to `FamilyMember.relation`.
- Q4 Does dhAIrya store the employee's per-member SI, or only `baseSumInsured`? (`ActiveRegistry.sumInsured` exists.)
- Q5 How is "top-up / super top-up" identified in either system? Needed for `gap:no-topup`.
- Q6 Retail `Policy.user_id` is NOT NULL; a GMC cover for an employee who has not signed up yet has no `Policy` row until
  linking. Is that acceptable, or do we pre-create shadow users (no: PII without consent)?
- Q7 Exact dhAIrya table/column names in Postgres (Prisma `@@map`?) and the real PII cipher format; confirm against
  `backend-api/src/core/prisma.ts` and the env module before writing the decrypt shim.
- Q8 Who may see `master_policies.benefits`/raw `PolicyRule` (employer-confidential premium and claims terms)? Default: HR and broker only.
- Q9 Document import (R2 PDFs through the existing OCR/extraction pipeline) in v1 or v1.1?
