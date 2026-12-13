# Phase 2 report: Account Map, Regulatory Watch and sector configuration

Date: 2026-12-12. Scope: BRD Section 12, Phase 2 (AM-01 to AM-11, RW-01 to RW-07, RW-09, SEC-01 to SEC-04). Phase 2b (SG-01 to SG-07, RW-08, SEC-05) was not part of this phase.

## Checks run

| Check | Result |
| --- | --- |
| Backend tests (`pytest`, real PostgreSQL + pgvector, no live web calls) | 336 passed |
| Backend lint and types (`ruff check`, `ruff format --check`, `mypy app`) | Clean |
| Frontend types, lint, unit tests (`tsc`, ESLint, Vitest) | Clean; 35 unit tests passed |
| Frontend production build (`next build`) | Passed, 28 routes |
| End-to-end (`make e2e-local`, Playwright, mock portal, mock regulator site and mock Gemini) | 24 passed, run twice in a row with no failures |

`make e2e` (the Docker stack) was not run, because Docker is not installed on the build machine (as in Phase 1, D-69).

## Requirements

| ID | Status | Notes |
| --- | --- | --- |
| AM-01 | Done | Type and sectors come from the database, plus regulator, city, website, tier, owner, status and a confidential flag. |
| AM-02 | Done | CSV import with a report; public licensed-institution lists through the `generic_account_list` adapter. No SBP list is seeded as a live source (D-94). |
| AM-03 | Done | Buying role, consent, do-not-contact, and a required data source (NFR-04). |
| AM-04 | Done | Timeline of interactions, signals and stage changes. |
| AM-05 | Done | Opportunities with the seven stages, value, currency, probability and expected close. A lost reason is required for "Lost". |
| AM-06 | Done | Tasks linked to any record; overdue tasks are highlighted, and notified daily at 09:00. |
| AM-07 | Done | Warmth score, recalculated nightly from four parts shown on the page (D-88). |
| AM-08 | Done | AI next best action on request; refused for confidential accounts (D-89). |
| AM-09 | Done | Read-only IMAP logging; the password is kept in `.env` (D-90). Tested with a fake IMAP server; not tried against a real mailbox. |
| AM-10 | Done | Duplicate detection and merge for accounts and contacts (D-86). |
| AM-11 | Done | Kanban (drag and drop, and a stage menu for keyboard users) and a list view, filtered by owner, stage, sector and source, with totals. |
| RW-01 | Done | SBP circulars and FMU circulars are seeded and enabled. SECP and FATF answer HTTP 403, so they are seeded disabled and not worked around (D-93). |
| RW-02 | Done | Crawls daily; up to 2 documents per notice are stored, with their text. |
| RW-03 | Done | One AI call returns the summary, what changed, affected types, deadlines and score (D-95). |
| RW-04 | Done | Each notice is linked to the accounts of the affected types, with a signal on each account. |
| RW-05 | Done | At score 60 or more: a task per account and sector-owner alerts. Advisory and LinkedIn drafts are written but never sent automatically. |
| RW-06 | Done | Compliance calendar. |
| RW-07 | Done | Sources carry sectors and account types; notices inherit them. |
| RW-09 | Done | Sector and account-type lists come from the database; unknown types are dropped (D-84). |
| SEC-01 | Done | Sectors table with keywords, managed in Admin → Sectors and account types. |
| SEC-02 | Done | Sector owners, moved from the old setting by migration (D-77). |
| SEC-03 | Done | `account_types` table; existing account types migrated. |
| SEC-04 | Done | Tags on tenders, regulatory items, accounts, opportunities, knowledge-base items and sources, each recording how it was set (D-83). Signals get sector tags with Phase 2b. The opportunity form has no sector picker yet; opportunities are filtered by sector through the API. |

## Acceptance criteria (BRD Section 12)

| Criterion | Status | Evidence |
| --- | --- | --- |
| Accounts and contacts import from CSV with duplicate detection; regulator lists load through adapters | Passes | `test_account_map.py`; e2e `03` (CSV import with a near-duplicate, then merge) and `04` (a licensed-institution list imported as accounts) |
| Account page shows timeline, signals, opportunities and tasks; Kanban drag and drop works | Passes | e2e `03` (drag a card from Lead to Proposal, check the stage through the API and on the timeline) |
| Tenders link to their procuring agency's account automatically | Passes | Phase 1 behaviour, still covered by `test_crawl.py` |
| New SBP, FMU and SECP items summarised within 1 day and linked to accounts of affected types | **Partly met** | SBP and FMU are crawled daily at 07:00 and summarised straight away; tested with the saved SBP and FMU pages (`test_regulatory.py`). **SECP is blocked (HTTP 403) and cannot be crawled** (D-93); SECP notices can be added by hand. "Within 1 day" needs live running with real AI keys. |
| Mailbox logging attaches emails with known contacts to the right timeline | Passes (with a fake server) | `test_account_map.py` with a fake IMAP server. Not tried against a real mailbox. |
| Admin adds a sector, keywords and owners in the UI; the next crawled tender in that sector alerts those owners, with no code change | Passes | `test_sectors.py` (a new sector, keyword and owner: the tender alert goes only to that owner, and the prompt lists the new sector). e2e `04` adds the sector in the UI and shows that its owner gets the regulatory alert and the tasks. |
| Account types are editable in the UI; existing accounts keep their type after migration | Passes | `test_sectors.py` migration test (downgrade to 0002, insert old data, upgrade again); e2e `04` adds an account type |
| A notice from a non-finance regulator (generic source) is summarised with affected account types from the database list | Passes | `test_regulatory.py` (a DRAP-like source); e2e `04` (a mock drug regulator, with an account type created in the UI) |

## Things that need you

- **SECP and FATF** block automated reading (HTTP 403). Is adding their notices by hand acceptable, or should we ask them for access?
- **SBP licensed-institution lists** are not crawled (D-94). Please send the lists as CSV, or confirm which SBP page to configure.
- **Sector owners** are empty until someone fills in Admin → Sectors and account types. Until then, alerts go to all Directors and BD Executives.
- **Mailboxes** need IMAP access and a password variable in `.env` for each shared mailbox.
- Still pending from Phase 1: the Punjab API decision (D-79) and Sindh fixing their site (D-80).
