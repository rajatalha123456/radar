# Novu Deal Radar

NovuLabs' self-hosted sales and business-development platform. It finds tenders, tracks regulatory triggers, manages key accounts and speeds up proposals, with zero recurring software cost. The full specification is [docs/BRD.md](docs/BRD.md).

**Status: all phases (0 to 5) are built.** Phases 3 (Architect Assist), 4 (Product Lane and Content Studio) and 5 (Analytics and hardening) are waiting for management review. Go-live also needs the open questions in [docs/DECISIONS.md](docs/DECISIONS.md) answered, in particular the outreach mailbox set-up (SPF, DKIM, DMARC) before `OUTREACH_SENDING_ENABLED=true`. What each phase delivers is listed below; phase reports are in `docs/reports/`.

Installing on a server: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Daily operation: [docs/RUNBOOK.md](docs/RUNBOOK.md).

## Stack

FastAPI · SQLAlchemy 2 · Alembic · Celery + Redis · PostgreSQL 16 + pgvector · Next.js 16 (App Router) · TypeScript · Tailwind CSS 4 · TanStack Query and Table · Gemini and Groq free-tier APIs · Caddy. Everything runs from one `docker compose` file on one server.

## Repository layout

```
backend/    FastAPI app (app/), Alembic migrations, tests
  app/core/           config, DB, security, permissions, audit hook, errors, logging
  app/models/         SQLAlchemy models        app/schemas/   Pydantic API schemas
  app/api/v1/         routers                  app/services/  business logic
  app/ai/             LLMService, providers, rate limiter, Redactor, prompt loader
  app/prompts/        one prompt file per AI task
  app/workers/        Celery app, tasks, beat schedule
  app/notifications/  email / Telegram / Slack / WhatsApp (off) channels
  app/adapters/       polite HTTP fetcher and source adapters (tenders/: ppra_epms, kppra, generic_table)
frontend/   Next.js app: login, Today, tenders (list, board, detail), accounts, knowledge base,
            notifications, profile, admin screens (users, tender sources, jobs, AI, settings, audit)
infra/      docker-compose.yml, Caddyfile, backup.sh, restore.sh
docs/       BRD.md, DECISIONS.md, RUNBOOK.md, ADAPTERS.md
```

## Production install

On a fresh Ubuntu 24.04 server with Docker:

```bash
make setup        # creates .env from .env.example and builds images: then fill in .env
make up           # starts caddy, frontend, backend, 2 workers, beat, postgres, redis
curl -s http://localhost/api/v1/health
```

Step-by-step instructions, including HTTPS, AI keys, Telegram, backups and restore, are in [docs/RUNBOOK.md](docs/RUNBOOK.md). Every environment variable is listed in [.env.example](.env.example). Secrets live only in `.env`, which is never committed.

## Local development

Needs Docker (for Postgres and Redis), Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node 22+.

```bash
cp .env.example .env            # set DATABASE_URL/REDIS_URL to localhost, COOKIE_SECURE=false, APP_ENV=development
make dev                        # Postgres + Redis in Docker
cd backend && uv venv -p 3.12 && uv pip install -e ".[dev]" && cd ..
cd frontend && npm install && cd ..
make dev-backend                # API on :8000 (migrations run first), docs at /api/docs
make dev-worker                 # Celery worker (default + ai queues)
make dev-beat                   # Celery Beat scheduler (scheduled jobs)
make dev-frontend               # UI on http://localhost:3000 (proxies /api to :8000)
make seed                       # admin user, sample knowledge base, tender sources, sample tenders
```

| Command | Does |
| --- | --- |
| `make test` | Backend tests with coverage, plus frontend type check and unit tests |
| `make lint` | ruff and mypy (backend), ESLint (frontend) |
| `make migrate` | Apply Alembic migrations |
| `make migration m="..."` | Autogenerate a new migration |
| `make backup` / `make restore f=...` | Back up now / restore an archive |
| `make restore-check f=...` | Monthly restore test into a scratch database (live data untouched) |
| `make coverage` | Backend tests with the 70% coverage gate on `app/services` (NFR-12) |
| `make perf-seed` / `make perf-check` | Fill a separate `novu_perf` database with 50,000 tenders and 20,000 contacts / time the list pages (NFR-09) |
| `make metabase-user` / `make metabase` | Optional Metabase: read-only database user / start it on 127.0.0.1:3001 (AN-04) |

`make` targets assume Linux or macOS paths (`.venv/bin`). On Windows, run the same commands with `.venv\Scripts\`.

### Local development without Docker (Windows, macOS, Linux)

For development only. `backend/scripts/dev_services.py` starts an embedded PostgreSQL 16 + pgvector (the `pgserver` dev dependency, data in `.localdev/pg`). It reuses a Redis already listening on 127.0.0.1:6379 (Redis or Memurai), or else starts an in-memory Redis-compatible server. It writes `backend/.env` with development defaults (admin `admin@novulabs.net`, whose password is the `ADMIN_PASSWORD` value in that file, `COOKIE_SECURE=false`, Redis database 1; every variable is described in `.env.example`). The password must be changed at first login. After the first run it only updates `DATABASE_URL`, because the Postgres port changes on every start. Your own keys and settings in that file are kept.

Run each command from `backend/` in its own terminal (Windows paths shown):

```powershell
.venv\Scripts\python scripts\dev_services.py      # wait for "Ready", keep it open
.venv\Scripts\alembic upgrade head                 # first run and after schema changes
.venv\Scripts\python -m app.seed                   # first run (idempotent)
.venv\Scripts\uvicorn app.main:app --port 8000
.venv\Scripts\celery -A app.workers.celery_app worker --pool=solo -Q default,ai
.venv\Scripts\celery -A app.workers.celery_app beat --schedule ..\.localdev\celerybeat-schedule
```

Then, in `frontend/`, run `npm run dev` and open http://localhost:3000. On Windows, Celery needs `--pool=solo`, and beat must run as its own process (`-B` is not supported there). Add `GEMINI_API_KEY` and `GROQ_API_KEY` to `backend/.env` to enable AI. Without them, `/health` reports `degraded` and knowledge-base search uses keyword matching.

### Tests

Backend tests run against real PostgreSQL with pgvector. If `TEST_DATABASE_URL` is set, that server is used (for example `postgresql+psycopg://novu:novu@localhost:5432/novu_test` with the extension available). Otherwise an embedded PostgreSQL 16 + pgvector is started automatically through the `pgserver` dev dependency. Redis is replaced by fakeredis. Gemini, Groq, Telegram, Slack and the tender portals are mocked (portals with saved pages in `backend/tests/fixtures/`), so no test touches the internet.

```bash
cd backend && .venv/bin/pytest --cov=app          # Windows: .venv\Scripts\pytest --cov=app
cd frontend && npm run typecheck && npm test && npm run lint
```

### End-to-end tests (Playwright)

`frontend/e2e/` drives a real browser against a running stack: login for every role, tender list filters and saved views, tender detail with AI badges and corrections, Go/No-Go with the Director's decision, the compliance checklist, bid pack downloads, Admin → Sources "Run now", the instant alert and the AI quality report (Phase 1); accounts, contacts, interactions, the pipeline board, tasks, CSV import and merge, a new sector with an owner, a licensed-institution list, a non-finance regulator whose notices become scored items with linked accounts, tasks, drafts and calendar deadlines, and the next best action (Phase 2); a signal source whose news item becomes a scored signal and account, the inbox actions, the website check and KB coverage (Phase 2b); a website-form inquiry with its research brief and reply draft, the NDA, a call recording transcribed into notes, the proposal draft, submit, Director approval, export and Sent within the SLA (Phase 3); a product with CSV leads, a suppressed address, a sequence written by Marketing that sends nothing until the Director approves it, simulated messages with the AI first line and an unsubscribe link, an unsubscribe, a pasted Interested reply that opens an opportunity, and content drafted from a case study and a regulatory item, approved, copied and marked published (Phase 4); the analytics dashboard against the API, a period change, a chart's table view and CSV download, list exports with each list's own permission, the Monday digest reaching Directors once, and the dashboard, alerts and menu on a phone-sized screen (Phase 5). A mock server (`frontend/e2e/mock-server.mjs`, port 4010) plays the tender portal, a regulator site, a news feed, a company website, the Gemini API, Groq chat and Whisper on Groq, so the real crawler and AI pipeline run with no outside calls and no AI quota. The tests create one user per role (`e2e.<role>@novulabs.net`) and disable the source they add.

```bash
cd frontend && npm install && npx playwright install chromium   # once

# No Docker: one command starts everything for this run and removes it afterwards
make e2e-local            # or: cd backend && .venv/Scripts/python scripts/e2e_run.py [--keep] [--build]

# Docker: a separate compose project (novu-e2e) with empty volumes, removed after the run
make e2e
```

Every run is self-contained, so one run can never see another's data:

- **a unique run ID**: the mock portal, regulator, news feed and AI answer with it, and the tests name their records with it;
- **a fresh database**: `novu_e2e_<run>` on an embedded PostgreSQL (`.localdev/e2e-pg`, or the server in `E2E_PG_URL`), or empty Docker volumes for `make e2e`;
- **its own Redis** (a `redis-server` or Memurai process on a free port, nothing saved to disk; `E2E_REDIS` names another binary), mock server, API, Celery worker and Next.js server, with the AI pointed at the mock, outreach simulated, no SMTP, Telegram or real AI keys, and a random admin password;
- **cleanup**: every process is stopped, the database dropped and the files deleted, also when tests fail (`--keep` keeps them for debugging). Logs stay in `.localdev/e2e-<run>/`.

`e2e-local` needs ports 8000, 3000 and 4010 free (stop the dev stack first) and a `redis-server` or Memurai binary. It builds the frontend once if there is no build (`--build` forces a new one). Playwright never reuses a mock server that is already running (`reuseExistingServer: false`); a leftover one from an earlier run caused the stale-data failures seen in Phases 3, 4 and 5.

Settings for running Playwright by hand against your own stack: `E2E_INQUIRY_SECRET` (default `e2e-inquiry-secret`, must match the stack's `INQUIRY_WEBHOOK_SECRET`), `E2E_BASE_URL`, `E2E_ADMIN_EMAIL`, `E2E_ADMIN_PASSWORD`, `E2E_PORTAL_URL` (where the worker reaches the mock portal; `http://host.docker.internal:4010/portal` from Docker). The HTML report is written to `frontend/e2e/.report/`.

## What Phase 0 delivers

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Login, argon2, httpOnly JWT cookie, optional TOTP, CSRF, login rate limit | CORE-01, NFR-01 | `app/api/v1/auth.py`, `app/main.py` |
| Users and roles, permission matrix, per-role API tests | CORE-02, NFR-03 | `app/core/permissions.py`, `app/api/v1/users.py` |
| Settings (secrets only in env) | CORE-03, NFR-02 | `app/services/settings_service.py` |
| Notifications: in-app, email, Telegram, Slack; WhatsApp off | CORE-04 | `app/services/notification_service.py`, `app/notifications/` |
| Audit log of all writes and logins | CORE-05 | `app/core/audit.py` |
| Job monitor with run now and retry | CORE-06, NFR-07 | `app/services/job_service.py`, `app/workers/` |
| Safe file storage | CORE-08 | `app/services/file_service.py`, `app/api/v1/files.py` |
| Knowledge base: capabilities, products, case studies, company documents (expiry alerts), text blocks, rate card, embeddings, semantic search, PDF/DOCX upload | KB-01 to KB-08 | `app/services/kb_service.py`, `app/api/v1/kb.py` |
| LLMService: Gemini → Groq fallback, Redis rate limiter at 80%, Redactor, cache, schema validation with retries, `waiting_quota`, usage tracking | BRD Section 7 | `app/ai/` |
| `/health` for DB, Redis, AI providers, workers; JSON logs with request ids | NFR-11 | `app/api/v1/health.py`, `app/core/logging.py` |
| Nightly backup, rotation, restore | NFR-08 | `infra/backup.sh`, `infra/restore.sh`, `docs/RUNBOOK.md` |

## Pilot support (docs/NEXT-STEPS.md)

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Hostidium mail: SMTP over SSL or STARTTLS, plain-language mail errors, IMAP and SMTP test buttons, hourly limit for alert e-mail | ENG-02 | `app/services/mail_errors.py`, `app/services/mail_check_service.py`, `app/notifications/channels.py`, Admin → Mailboxes |
| Report a problem / suggestion button, Admin feedback list | ENG-03 | `app/services/feedback_service.py`, `app/api/v1/pilot.py`, Admin → Feedback |
| Pilot usage report (logins, active days, tenders reviewed, decisions, inquiries, AI corrections) | ENG-04 | `app/services/usage_service.py`, Admin → Pilot usage |
| First contact made and elapsed time on inquiries | ENG-05 | `app/services/inquiry_service.py`, Inquiries |
| Send test alert per user; Telegram guide | ENG-06 | `app/services/notification_service.py`, My profile, `docs/RUNBOOK.md` |
| Uptime check by cron | ENG-07 | `infra/uptime_check.py` |
| Data-safety report | ENG-08 | `app/services/safety_check.py` (`python -m app.services.safety_check`) |

## What Phase 1 delivers

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Source registry: adapters, per-source schedule, run now, add a table source without code | TR-01 | `app/adapters/`, `app/services/source_service.py`, Admin → Tender sources |
| Crawling: Federal PPRA (EPMS) and KP PPRA, robots.txt, 3 s per host, page cache, dedupe | TR-02, NFR-05 | `app/adapters/http.py`, `app/adapters/tenders/`, `app/services/crawl_service.py` |
| Advert and document download, text extraction with OCR | TR-03 | `crawl_service.py`, `text_extraction.py` |
| AI extraction of tender fields, with AI badges and corrections | TR-04 | `app/services/tender_ai.py`, `app/prompts/tender_extract.md` |
| IT filter and 0-100 score against the knowledge base, with reasons and citations | TR-05 | `tender_ai.py`, `app/prompts/tender_score.md` |
| Instant alert at score 70+ to sector owners; daily digest | TR-06 | `tender_service.maybe_alert`, `send_daily_digest` |
| List with filters and saved views, board by stage, detail page | TR-07 | `app/api/v1/tenders.py`, `frontend/app/(app)/tenders/` |
| Go/No-Go assistant; Director or Admin decision | TR-08 | `tender_ai.assess_go_no_go`, `app/prompts/tender_go_no_go.md` |
| Compliance checklist matched to company documents; bid pack (DOCX + ZIP) | TR-09 | `tender_service.generate_checklist`, `app/services/bid_pack.py` |
| Deadline reminders 7/3/1/0 days | TR-10 | `tender_service.send_deadline_reminders` |
| Corrigendum detection and alerts | TR-11 | `crawl_service.Crawler._check_changes`, `tender_service.apply_corrigendum` |
| Award results (recorded by hand) | TR-12 | `POST /tenders/{id}/award` |
| Agency → account link and signals; read-only accounts screens | TR-13 | `app/services/account_service.py`, `app/api/v1/accounts.py` |
| Source health and empty-run alerts | TR-14 | `crawl_service.record_success` / `record_failure` |
| Manual add and advert upload when a source breaks | BRD Section 15 | `POST /tenders`, `POST /tenders/upload` |
| Tender AI quality report: extraction accuracy per field from corrections, alert latency | Phase 1 acceptance | `app/services/report_service.py`, Admin → Tender AI quality |

## What Phase 2 delivers

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Accounts: types and sectors from the database, owner, tier, status, confidential flag; CSV import with a report; duplicates and merge | AM-01, AM-02, AM-10 | `app/services/account_service.py`, `import_service.py`, Accounts, Accounts → Duplicates |
| Contacts with buying role, consent and data source; CSV import | AM-03, NFR-04 | `app/api/v1/contacts.py`, Contacts |
| Account timeline: interactions, tender and regulatory signals, stage changes | AM-04 | `account_service.timeline`, account page |
| Opportunities and the pipeline board (drag and drop), value totals per stage | AM-05, AM-11 | `app/services/pipeline_service.py`, Pipeline |
| Tasks with due dates, overdue alerts, "My tasks" on Today | AM-06 | `pipeline_service`, Tasks |
| Warmth score, nightly | AM-07 | `app/services/warmth_service.py` |
| AI next best action (on request) | AM-08 | `app/services/account_ai.py`, `app/prompts/next_best_action.md` |
| Read-only IMAP mailbox logging | AM-09 | `app/services/mailbox_service.py`, Admin → Mailboxes |
| Regulator sources (SBP, FMU seeded; any regulator by config), documents and text | RW-01, RW-02, RW-07 | `app/adapters/regulatory/`, `app/services/reg_crawl_service.py` |
| AI summary, affected account types, deadlines, opportunity score, matching offers, advisory and LinkedIn drafts | RW-03, RW-05, RW-09 | `app/services/regulatory_ai.py`, `app/prompts/reg_summarize.md` |
| Linking to affected accounts, tasks, sector-owner alerts | RW-04 | `app/services/regulatory_service.py` |
| Compliance calendar | RW-06 | Regulatory → Compliance calendar |
| Sectors and account types as editable tables; sector keywords and owners; used by prompts, filters and alerts | SEC-01 to SEC-04 | `app/services/sector_service.py`, Admin → Sectors and account types |
| Public licensed-institution lists imported as accounts | AM-01 | `app/adapters/account_lists/` |

Sources, page structures and the sites that could not be read (Sindh, Punjab, SECP, FATF) are described in [docs/ADAPTERS.md](docs/ADAPTERS.md).

Decisions and assumptions made while building are recorded in [docs/DECISIONS.md](docs/DECISIONS.md).

## What Phase 2b delivers

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Signal sources (RSS and HTML list adapters), crawl jobs | SG-01, SG-02 | `app/adapters/signals/`, `app/services/signal_crawl_service.py` |
| Monthly website checker | SG-03 | `app/services/website_service.py` |
| AI signal score, account linking, alerts and tasks | SG-04, SG-05 | `app/services/signal_ai.py`, `app/prompts/signal_score.md`, `signal_service.py` |
| Signals inbox: filters, create opportunity, add to Product Lane list, dismiss; hand entry | SG-06, SG-07 | `app/api/v1/signals.py`, Signals |
| Regulators for other sectors (DRAP, PMDC, HEC, NEPRA, OGRA) | RW-08 | `app/seed.py`, docs/ADAPTERS.md |
| Knowledge-base coverage by sector | SEC-05 | Knowledge base → Coverage by sector |

## What Phase 3 delivers

Architect Assist: from first contact to an approved proposal. Open an opportunity from Pipeline (or "Open workspace" on an inquiry) for its workspace.

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Inquiries from the website form (webhook), the `info@` mailbox and manual WhatsApp/phone entry; account, contact and Lead opportunity | AA-01 | `app/api/v1/inbound.py`, `app/services/inquiry_service.py`, Inquiries |
| Research brief (website, sector, likely needs, matching case studies and products, past interactions) | AA-02 | `app/services/brief_service.py`, `app/prompts/account_brief.md` |
| Routing to an architect by sector and workload, alerts, booking link and reply draft (copy only) | AA-03 | `inquiry_service.choose_architect`, My profile → Booking link |
| NDA from the DOCX template, draft → sent → signed | AA-04 | `app/services/nda_service.py`, `app/services/documents.py` |
| Call recording (Whisper on Groq, English/Urdu, ffmpeg splitting) or pasted notes → structured notes | AA-05 | `app/services/meeting_service.py`, `app/prompts/call_notes.md` |
| Proposal draft with rate-card estimate, DOCX/PDF export | AA-06 | `app/services/proposal_service.py`, `app/prompts/proposal_draft.md` |
| Versions, submit, approve or return, mark Sent only when approved | AA-07 | `/api/v1/proposals/...`, workspace |
| 5-business-day SLA with holidays, day 3/4 alerts, breach flag | AA-08 | `app/services/business_days.py`, job `proposal_sla_check`, Admin → Architect Assist |

Website form: the site's server (or form plugin) posts JSON or form fields (`name`, `email`, `phone`, `company`, `website`, `message`) to `https://<host>/api/v1/inbound/inquiry` with the header `X-Webhook-Secret: <INQUIRY_WEBHOOK_SECRET>`. Never post from the browser: the secret would be visible.

## What Phase 4 delivers

Product Lane (outbound for the SaaS products) and Content Studio. **No e-mail leaves the system while `OUTREACH_SENDING_ENABLED=false`** (the default): approved sequences run and every message is stored as *simulated* in Product Lane → Outbox.

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Product catalogue from the KB, ICP per product | PL-01 | Product Lane → Products & ICP, `app/services/product_service.py` |
| Lead lists from CSV, directory sources, signals and manual entry | PL-02 | Product Lane → Leads, `product_service.import_leads` |
| Fit score from the ICP; enrichment from the company's own website | PL-03 | `product_service.fit_score`, `app/services/lead_enrichment.py` |
| Sequences (up to 10 steps), Director/Admin approval, AI first line, sending window, per-mailbox daily limit, random gaps, unsubscribe link and headers | PL-04 | Product Lane → Sequences, `app/services/outreach_service.py`, `outreach_sender.py`, job `outreach_send` |
| Replies read from IMAP (or pasted), classified by AI, any reply stops the sequence, Interested opens an opportunity | PL-05 | Product Lane → Replies, `app/services/outreach_replies.py`, `app/prompts/reply_classify.md` |
| Suppression list, unsubscribe page, bounces | PL-06 | Product Lane → Suppression, `/api/v1/inbound/unsubscribe/{token}` |
| Demo tracking booked → held → trial → converted | PL-07 | Lead detail |
| LinkedIn posts, newsletters and advisories drafted from regulatory items, anonymised case studies and products | CS-01 | Content Studio, `app/services/content_service.py`, `app/prompts/content_draft.md` |
| Content calendar idea → draft → approved → published | CS-02 | Content Studio → Calendar |
| Copy button only; never posts to any social network | CS-03 | Content Studio |

Before switching sending on, see docs/RUNBOOK.md → "Product Lane outreach".

## What Phase 5 delivers

Analytics and the hardening checks before go-live. No database change (still migration 0006).

| Area | Requirement IDs | Where |
| --- | --- | --- |
| Dashboard: tenders found, relevant, submitted, won and win rate; pipeline value by stage and source (per currency); proposals on time vs late; regulatory items by score; outreach sent, simulated, replies, interested, demos. Period 30 days / 90 days / 12 months / custom | AN-01 | Analytics, `app/services/analytics_service.py`, `GET /analytics/overview|tenders|pipeline|outreach` |
| Monday 09:00 PKT digest to Directors: last week's numbers, top new opportunities, deadlines of the next 14 days (in the app and by e-mail, once per week) | AN-02 | job `weekly_digest`, Analytics → Monday digest → Preview |
| CSV export of 13 lists and every chart, with the list's own permission, audit entry and formula-injection protection | AN-03 | "Export CSV" on each list, "CSV" on each chart, `GET /export/{entity}.csv`, `app/services/export_service.py` |
| Optional Metabase with a read-only database user | AN-04 | `make metabase-user`, `make metabase`, `infra/metabase-readonly.sql` |
| Every endpoint refuses anonymous users and role-less users (automated test over all routes); file downloads need a role | NFR-03 | `backend/tests/test_route_security.py`, `app/api/v1/files.py` |
| Restore test into a scratch database | NFR-08 | `infra/restore-check.sh` |
| Performance check with 50,000 tenders and 20,000 contacts | NFR-09 | `backend/scripts/perf_seed.py`, `perf_check.py` |
| Coverage gate on services | NFR-12 | `make coverage` |

Results are in `docs/reports/phase-5-report.md`.

## Rules for contributors

Build one phase at a time (BRD Section 12). Read [CLAUDE.md](CLAUDE.md) and BRD Section 13 first. In short:

- No paid services.
- Every AI call goes through `LLMService`, with a prompt file and a Pydantic schema.
- Every external site is an adapter.
- Nothing is sent to clients without approval.
- Every schema change is an Alembic migration.
- Tests ship with the code.
- Commit messages cite requirement IDs, for example `feat(KB-07): re-embed on change`.
