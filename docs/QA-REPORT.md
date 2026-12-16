# QA report: GMC employee app (branch `feature/gmc-employee-app`)

All tests use synthetic data. No real client roster, policy or employee detail is in the repository or was sent to an AI service.

## Loop 1 (8 Dec 2026)

### What was built
- **Sign-in:** WhatsApp OTP through the Meta Cloud API authentication template, falling back to MSG91 SMS when WhatsApp fails. Chosen with `OTP_SENDER=whatsapp`. The OTP screen says where the code went. *(Superseded by the WhatsApp + email login: `WHATSAPP_SENDER` / `EMAIL_SENDER`, no SMS; see docs/SETUP.md.)*
- **Opt-in AI consent:** off by default. Without it, no policy text, chunk or embedding goes to any cloud AI; summary, Ask AI and analyse return `ai_consent_required`. Consent and withdrawal are audited and can be changed in Privacy.
- **Fetch your company cover:** company search (3+ letters, active companies only), employee ID and date of birth, with an optional mobile-number match against the roster. Links the account, creates the read-only group policy and opens the analysis.
- **E-cards, cover analysis (rule-based, no AI needed), optional Ask AI behind consent, coming-soon screen, home card, refresh on resume.**

### Results
| Check | Result |
|-------|--------|
| Backend tests | **311 passed** |
| `ruff check` / `ruff format --check` | clean |
| Alembic upgrade from empty, downgrade one step, upgrade, `alembic check` | clean |
| Flutter tests | **652 passed** (15 new) |
| `flutter analyze` | no issues |

### Security tests that now exist
- Every mismatch (unknown company, unknown ID, wrong DOB, wrong mobile, already claimed, inactive) returns the same 400 answer, so the form can't be used to learn who works where.
- 5 failures lock the account for 24 hours; 10 failures on one roster entry lock that entry across all accounts.
- Typed employee IDs and dates of birth are never stored in attempt rows.
- Tenant isolation: e-cards and analysis only for your own roster entry and company; other companies' IDs don't match.
- Group policies can't be downloaded or edited by the employee.
- Zero cloud AI calls on upload without consent (spy on the AI gateway and embedder).

### Bugs found and fixed this loop
1. **Race in the claim (fixed):** two accounts submitting correct details for the same employee at the same instant could both pass the "already claimed" check, and the later write would silently take the entry over. The roster row is now locked during the claim. A two-thread test passes with the fix and fails every run without it.
2. **Home tests (fixed):** the new cover card called an endpoint the accessibility tests didn't mock, leaving a timer pending. The tests now mock it, and the card hides itself on error so a network failure never shows a broken card.

### Known limits (not bugs)
- **Existing users start with AI off.** Their policies still show, but the AI summary and Ask AI wait until they turn AI on once. This is deliberate under the consent model; the app shows a one-tap "Turn on AI" card.
- **E-cards are for the employee only.** The roster model has one row per employee, so dependants need rows from the dhAIrya import first (see ROADMAP-COMING-SOON.md).
- **No real dhAIrya data yet.** Everything runs on synthetic rosters until a read-only database user and the key that decrypts dhAIrya's phone and UHID fields are set as server secrets (`DHAIRYA_DATABASE_URL`, `DHAIRYA_PII_KEY`, and `DHAIRYA_SCHEMA` if the tables aren't in `public`). `deploy/dhairya-readonly-role.sql` creates the role with column-level read access to the five tables the import uses; a test proves the import runs with only those grants and can't write. R2 access is not needed for the lookup or e-cards; it only matters later, for copying policy PDFs.
- **WhatsApp OTP is untested against Meta's live API.** It is covered by tests against the documented request format; the first real send needs the WhatsApp Business token, phone number ID and an approved authentication template.
