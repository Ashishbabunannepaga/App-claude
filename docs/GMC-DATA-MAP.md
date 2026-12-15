# dhAIrya 3.0 data map (source for the GMC import)

Source: `github.com/CapitupIndia/dhAIrya-3.0` at `557273c` (3 Dec 2026). Fastify + Prisma (PostgreSQL) API in
`backend-api/`, Next.js app in `frontend/`. Schema: `backend-api/prisma/schema.prisma` (636 lines).

## Tables that matter for Capitup

| dhAIrya model | What it holds | Maps to in Capitup |
|---|---|---|
| `Tenant` (`code` unique, `name`, `corporateGroup`, `gstNumber`, `status`) | One employer / client company | new `organisations` |
| `Policy` (unique `tenantId + policyNumber + startDate`; `insurerName`, `tpaName`, `baseSumInsured`, `startDate/endDate`, `status`, `benefitsJson`) | One master GMC policy per tenant | new `master_policies` (+ structured coverage columns from `benefitsJson`) |
| `PolicyRule` | Policy rules (eligibility, rating) | read to fill room rent, co-pay, sub-limits |
| `MemberIdentity` (unique `tenantId + employeeId`; `name`, `dob`, `gender`, `email`, `phone`, `uhid`) | An employee | new `members` / link to `users` |
| `ActiveRegistry` (unique `policyId + identityId`; `relationship`, `status`, `sumInsured`, `doj`, `dos`) | Who is covered today, per policy | new `certificates` rows (member x policy) |
| `PolicyDocument` (`docType`, `fileName`, `s3Key`) | Policy PDFs and e-cards in Cloudflare R2 | copy to Capitup storage, run the existing pipeline |
| `ClaimReference`, `CDAccount`, `CDTransaction` | Claims MIS and CD balance | out of scope for the first launch (employer side) |
| `EndorsementRequest/Item` | Add/delete member requests | out of scope for import; keep for later sync |

## Things the importer must handle
- **PII is encrypted at rest** in dhAIrya (phone and UHID use a key derived from its `JWT_SECRET`;
  `PII_ENCRYPTION_KEY` is a separate optional key). The importer needs the source key and must re-encrypt with
  Capitup's own key. Never log decrypted values.
- Documents live in Cloudflare R2 (`CLOUDFLARE_*` env). Importing them needs read-only R2 credentials.
- Joining key between systems: phone or email of the employee. Capitup users sign in by phone OTP.
- Import must be read-only on the dhAIrya side, idempotent, with a dry-run report.

## Test status of the source (3 Dec 2026, run locally)
- `backend-api`: `tsc` clean; unit 505 passed / 1 skipped; e2e 120 passed (against a throwaway local database).
- `frontend`: `tsc` clean; 55 tests passed; eslint 0 errors, 432 warnings (mostly `no-explicit-any`).
- Setup gotcha: `npx prisma generate` fails unless `DATABASE_URL` is set (even a dummy). Without it, `tsc` and 7 unit
  test files fail with misleading errors.
