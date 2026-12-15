# Coming soon: what each feature needs, and my honest take

Each "coming soon" item in the app sits behind a feature flag (`FEATURE_*` in the backend settings, read by the app from
`GET /api/v1/features`). Nothing here is faked: an item shows "Coming soon" until its flag is on, and a flag goes on only
when the integration really works.

## Ranked by value for the effort

| # | Feature | Can we build it now? | What blocks it | My take |
|---|---------|----------------------|----------------|---------|
| 1 | **Email a policy to your vault** (`FEATURE_EMAIL_FORWARD_IMPORT`) | Yes | An inbound mail domain (for example Cloudflare Email Routing to a Worker that posts to our upload API) | **Do this before Gmail.** Most policies arrive by email anyway, so this gets most of Gmail import's benefit with no Google review, no CASA audit and no standing access to anyone's mailbox. Each user gets a private address like `vault-<random>@in.capitupindia.com`; the PDF goes through the same pipeline and the same AI-consent rule. |
| 2 | **Offline e-card** | Yes | Nothing | Hospitals often have poor signal at the admission desk. Cache the last e-card list on the phone (encrypted storage), show "last updated" and refresh on resume. Small job, big trust win. |
| 3 | **Network hospitals near you** | Partly | The TPA's hospital list per policy, which dhAIrya would need to import | High value at the moment of need. Start with a searchable list from the TPA file; add the map later. |
| 4 | **Claim tracking** | Partly | Claim status from dhAIrya (or the TPA) via the same read-only import | The feature employees will open most. Read-only status first ("received, under review, settled"). Filing a claim from the app comes later and needs the TPA's process. |
| 5 | **Family e-cards** | No | Today's data model holds one roster entry per employee (`uq_members_org_employee`), so spouse, children and parents have no rows of their own | Needs dependent rows from the dhAIrya import and a small schema change. Worth it: families ask for their own cards. |
| 6 | **Gmail import** (`FEATURE_GMAIL_IMPORT`) | Code yes, launch no | Reading mail needs a Google *restricted* scope: OAuth app verification by Google, plus a yearly third-party security assessment (CASA) | Real cost in time and money every year, and a hard question for a broker: why does it need my whole inbox? Revisit only if email-forward (#1) isn't enough. |
| 7 | **DigiLocker** (`FEATURE_DIGILOCKER`) | Code yes, launch no | Registration as a DigiLocker requester through API Setu, with an agreement and approval | Before building, check which of our insurers actually push health policies into DigiLocker; if few do, the yield is low. Worth applying in the background because approval takes time, but don't build the screens until approved. |

## Ideas I'd add next (brainstorm)

- **Renewal and gap nudges with consent:** when the analysis finds a gap (low sum insured, room-rent cap, no parents' cover), offer a top-up quote. Only if the user taps "Talk to an advisor" does a lead go to the LMS, with their consent recorded.
- **Telugu:** CapitUp is in Hyderabad, so if most covered employees read Telugu more easily, it should be the next language after Hindi.
- **Cashless pre-authorisation checklist:** a step-by-step card for "I'm being admitted" (what to carry, whom to call, the TPA number from the e-card).
- **HR view in dhAIrya, not here:** enrolment status and claim summaries belong in dhAIrya for HR. The employee app stays employee-only.
- **Real-time:** the app now refreshes profile, policies, cover and badges whenever it comes back to the foreground after 30 seconds away, and push notifications ("your company cover is here") refresh the cover card at once. True live sockets aren't worth it for insurance data that changes a few times a year.

## Not doing, on purpose

- **Scraping browser cookies or mailboxes without an official API.** Besides the store and legal risk, it would put CapitUp's licence at risk. "Policy vault with AI" works through upload, email-forward, and (later) Gmail with Google's approval, always behind the opt-in AI consent.
