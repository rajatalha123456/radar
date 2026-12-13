# Phase 5 report: Analytics (AN-01 to AN-04) and hardening (NFR)

Date: 2026-12-13. Scope: BRD v1.1 Section 12, Phase 5. Built per Section 13; stopped for review.

Management asked to start Phase 5 before the Phase 3 and Phase 4 reviews. Those reviews, and their open questions in docs/DECISIONS.md, are still pending; anything they change may need the security, performance and coverage checks below to be run again. No schema change in this phase (still migration 0006).

## Acceptance criteria (BRD Section 12, Phase 5)

| Criterion | Result | Evidence |
| --- | --- | --- |
| Dashboard shows all AN-01 metrics on real data | **Pass** on the local stack's data (tenders crawled from the mock portal, regulatory items, opportunities, proposals, simulated outreach). Not yet shown on production data: no production server exists. | `test_overview_counts_every_an01_metric`; e2e 08 test 1 compares the tiles with the API |
| The Monday digest reaches Directors | **Pass** in the app, once per week, Directors only. The e-mail copy was checked with a capturing mail channel in tests; the local stack has no SMTP server, so no real e-mail was sent. | `test_weekly_digest_reaches_directors_once`; e2e 08 test 3 |
| Security review | **Pass, one finding fixed** (see below). The Python dependency audit was **not run** (blocked; needs your approval). | `tests/test_route_security.py`; section "Security review" |
| Backup restore test | **Pass** on the local database. | `infra/restore-check.sh`; RUNBOOK section 6 |
| Performance targets | **Pass**: 19 of 19 list and dashboard requests under 2 s with 50,000 tenders and 20,000 contacts (slowest 0.57 s). The 30-minute crawl target was not measured (needs the live portals). | `scripts/perf_check.py`, `.localdev/p5-perf.txt` |
| Test coverage (70% on backend services) | **Pass**: 85.7% on `app/services`, 89% on the whole backend. | `.localdev/p5-full.txt`; `make coverage` |
| README and RUNBOOK let a new admin install, back up, restore and add a source adapter | **Written, not yet tried by a new admin.** Added: restore test, Metabase, performance check, analytics and digest, and a step-by-step "Adding a source" guide in docs/ADAPTERS.md. A fresh-Ubuntu install (`make setup`, `docker compose up -d`) could not be tried here: this machine has no Docker. | README, docs/RUNBOOK.md, docs/ADAPTERS.md |

## Requirements delivered

| ID | What was built | Main files |
| --- | --- | --- |
| AN-01 | Analytics screen for every role. Tiles: tenders found / relevant / submitted / won and win rate; open pipeline value per currency; proposals on time; regulatory items; outreach sent and simulated; replies and interested; demos. Charts: tenders per week (found vs relevant), tender funnel, tenders by source, pipeline value by stage and by source (PKR and USD apart), regulatory items by score and by regulator, outreach steps, replies by category. Period: 30 days, 90 days, 12 months or custom (Pakistan dates). Every chart has a table view. | `services/analytics_service.py`, `api/v1/analytics.py`, `app/(app)/analytics/page.tsx`, `components/charts.tsx` |
| AN-02 | Job `weekly_digest`, Monday 09:00 PKT, to active Directors in the app and by e-mail: last week's numbers, top new tenders, signals, regulatory items and opportunities, deadlines of the next 14 days. Once per week (dedupe key); a preview on the Analytics screen sends nothing. | `analytics_service.send_weekly_digest`, `job_service.py` |
| AN-03 | `GET /export/{entity}.csv` for 13 lists and 8 chart data sets. A list needs Read on its own area; chart data needs Analytics Read. "Export CSV" on Tenders, Regulatory, Accounts, Contacts, Pipeline, Tasks, Signals, Inquiries, Content and Product Lane (leads, messages, suppression); "CSV" on every chart. UTF-8 with BOM (Urdu opens in Excel), formula-injection protection, 50,000-row cap, every export in the audit log. | `services/export_service.py`, `components/export-button.tsx` |
| AN-04 | Optional Metabase (`metabase` profile, 127.0.0.1:3001) with a read-only user `metabase_ro` that cannot read users, settings, mailboxes, audit, AI results, transcripts or proposal text, and cannot write. | `infra/metabase-readonly.sql`, `infra/docker-compose.yml`, `make metabase-user`, `make metabase` |

## NFR checks

| NFR | Check | Result |
| --- | --- | --- |
| NFR-01 | Cookies, CSRF, login limit, argon2, HTTPS | Session cookie httpOnly + Secure + SameSite=Lax; double-submit CSRF on every write; 5 login attempts per 15 minutes; argon2; Caddy HTTPS with HSTS; production refuses the default secret key. Existing tests in `test_auth.py`. |
| NFR-02 | Secrets | `.env` is git-ignored and was not pushed; a search of the repository found no keys, tokens or private keys; `.env.example` lists every variable (new: `METABASE_DB_PASSWORD`). Mailbox passwords stay references (`secret_ref`). |
| NFR-03 | Role checks on every endpoint | **New test over all 223 endpoints**: 401 without login, 403 for a user with no role, except a short list of public and self-service endpoints, each with its reason. It found the file-download gap below. |
| NFR-04 | Privacy | Exports of contact data are audited; Metabase cannot read users or transcripts. |
| NFR-07 | Retries, idempotent alerts | The digest uses the same dedupe mechanism as other alerts; e2e runs the job twice and checks that one notification arrives. |
| NFR-08 | Backup and restore | `backup.sh` ran against the local database (38 MB archive: database dump + 167 files, weekly copy made). `restore-check.sh` restored it into a scratch database: **44 tables, 0 differ from live, schema 0006, 167 files, OK** (`.localdev/p5-restore-check.txt`). The scratch database was dropped. |
| NFR-09 | 50,000 tenders and 20,000 contacts | See the table below. |
| NFR-11 | Health, logs | Unchanged: `/health` reports DB, Redis, AI providers and workers; JSON logs with request IDs. |
| NFR-12 | Coverage ≥ 70% on services | 85.7% (lowest files: `merge_service` 54%, `contact_service` 64%, `meeting_service` 69%). New code: `analytics_service` 97%, `export_service` 97%, `api/v1/analytics.py` 100%. |
| NFR-13 | Usable on mobile | e2e 08 test 4: on an iPhone 13 screen, Analytics, Notifications and Tenders have no sideways scrolling, and the menu opens Analytics. |
| NFR-14 | Pakistan time, Urdu | Periods and the digest use Pakistan dates; the CSV keeps Urdu (test with an Urdu agency name). |
| NFR-15 | Fresh-server install | Not tried here (no Docker on this machine). |

### Performance (NFR-09)

`scripts/perf_seed.py` filled a separate database `novu_perf` with 50,000 tenders (with sector tags), 20,000 contacts, 8,000 accounts, 3,000 opportunities, 5,000 regulatory items, 10,000 signals and 5,000 tasks. `scripts/perf_check.py` timed each request 5 times in-process (API code, SQL and JSON; not network or browser rendering) on this Windows laptop with the embedded PostgreSQL:

| Request | Median | Slowest |
| --- | --- | --- |
| Tenders, newest / by score / IT 70+ / open by closing date | 0.08 / 0.08 / 0.05 / 0.06 s | 0.21 / 0.09 / 0.07 / 0.06 s |
| Tenders, text search / sector filter / page 1000 | 0.36 / 0.03 / 0.17 s | **0.57** / 0.04 / 0.18 s |
| Tender board / Today | 0.25 / 0.04 s | 0.27 / 0.06 s |
| Contacts / contact search | 0.07 / 0.17 s | 0.16 / 0.21 s |
| Accounts / account search | 0.05 / 0.07 s | 0.08 / 0.09 s |
| Pipeline / Tasks / Regulatory / Signals | 0.14 / 0.03 / 0.04 / 0.06 s | 0.25 / 0.03 / 0.07 / 0.10 s |
| Analytics overview, 90 days / 12 months | 0.26 / 0.30 s | 0.45 / 0.32 s |

19 of 19 under 2 s. For information: exporting all 50,000 tenders as CSV (10.4 MB) took 2.6 s.

## Security review

Checked: authentication and session handling, CSRF, role checks on every route, file serving, uploads, CSV export, secrets in the repository, container ports, TLS use, the browser-side code (`dangerouslySetInnerHTML` is used only for the fixed theme script), and frontend dependencies.

| # | Finding | Status |
| --- | --- | --- |
| 1 | **File downloads** (`GET /files/{id}`) checked Architect Assist access only for call recordings, NDAs and proposals. Any other file (tender documents, KB files) could be downloaded by any logged-in user, including one with no role. Low risk (file IDs are random UUIDs), but wrong. | **Fixed** (D-155): a staff role is now needed before the file is even looked up. Test `test_file_download_needs_a_role`. |
| 2 | CSV export could carry spreadsheet formulas from crawled text (for example a tender title starting with `=`). | Prevented by design: such cells are prefixed with `'` (`test_csv_injection_and_urdu`). |
| 3 | TLS verification is relaxed in one place: the certificate pin for a government site with a self-signed certificate (exact SHA-256 fingerprint checked before any request; decided in Phase 1). | Accepted earlier, unchanged; not used by any enabled source. |
| 4 | `npm audit --omit=dev`: 0 vulnerabilities. | OK |
| 5 | Python dependency audit (`pip-audit`) | **Not run**: the command was blocked by the permission system. It would send the list of installed packages to the public advisory database. Needs your approval. |
| 6 | `/api/docs` (the OpenAPI page) is reachable without login in production. It lists endpoints but no data, and the BRD asks for it. | Left as is; can be hidden in production if management prefers. |

## Data and setup changes

- No migration. New settings: none (the `weekly_digest` schedule already existed). New alert event: `weekly_digest` (in-app and e-mail by default).
- New environment variable: `METABASE_DB_PASSWORD` (optional).
- New make targets: `restore-check`, `coverage`, `perf-seed`, `perf-check`, `metabase-user`, `metabase`.
- New files: `infra/restore-check.sh`, `infra/metabase-readonly.sql`, `backend/scripts/perf_seed.py`, `backend/scripts/perf_check.py`.
- Frontend: Analytics in the navigation for every role; export buttons on list screens; two chart colours (`--series-1`, `--series-2`), checked for colour-blind separation in light and dark mode.

## Checks run

- Backend: ruff check and format clean; mypy clean (140 files).
- Full backend suite: **449 passed, 0 failed**, coverage 89% overall (`.localdev/p5-full.txt`). New tests: `test_analytics.py` (16) and `test_route_security.py` (4).
- Frontend: tsc and ESLint clean; vitest **57 passed** (6 new in `tests/analytics.test.ts`); `next build` OK.
- E2E: **41 of 41 passed** (`.localdev/p5-e2e-2.txt`), including the new `08-analytics.spec.ts` (4 tests). The first full run had 6 failures because the mock server, still running from Phase 4, gave the same run id, so test names collided with the previous run's records; after restarting the mock server everything passed. No product code was changed for this.

## Bugs found while building

- The embedded PostgreSQL on Windows has no time-zone names, so grouping by week in `Asia/Karachi` failed; a fixed UTC+5 offset is used (D-151).
- Grouping by an expression with a literal failed with server-side parameters; queries now group by the raw column or by position.
- The first version of the route test found 0 routes: FastAPI 0.167 includes routers lazily, so the test reads the OpenAPI document instead.
- The restore check counted every table as "different" because Windows `psql` ends lines with `\r`; stripped.

## Open questions for management (Phase 5)

Also in docs/DECISIONS.md:

- Who besides Directors should receive the Monday digest?
- Should pipeline value be shown in one currency (needs a maintained exchange rate)?
- Install Metabase, and who may use it?
- Where is the second backup disk, and who runs and signs off the monthly restore test?
- Approve running `pip-audit` (sends the package list to the public advisory database).

## Not done or not verifiable here

- Fresh Ubuntu install with Docker (NFR-15) and the production restore with `make restore`: no Docker on this machine. The restore logic was tested with `restore-check.sh` against local PostgreSQL.
- A real digest e-mail: no SMTP server in the local stack (the e-mail path is covered by tests with a capturing channel).
- The 30-minute crawl target (NFR-09): needs the live portals.
- "Real data" for the dashboard: the numbers are from the local test stack until a production server runs.

## Decisions

D-144 to D-158 in docs/DECISIONS.md (Phase 5).
