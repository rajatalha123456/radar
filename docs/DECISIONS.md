# Decisions and assumptions

Every decision or assumption made while building, as required by BRD Section 1 and Section 13 (rule 11). Newest phase first. Each entry gives the decision, the reason, and the requirement it relates to.

## Pilot preparation (2026-12-14)

Fixes and settings before the pilot in `docs/PILOT-PLAN.md`. No new features; Phase 6 waits for the pilot report.

| # | Decision | Why |
| --- | --- | --- |
| D-182 | **AI limits and the Groq model, checked 2026-12-14.** Groq: `llama-3.3-70b-versatile` was retired for free and developer keys on 2026-08-16 (console.groq.com/docs/deprecations), so the fallback model for fast and long tasks is now `openai/gpt-oss-120b`, the replacement Groq names. Groq limits from console.groq.com/docs/rate-limits: `openai/gpt-oss-120b` 10 RPM, 100 RPD, 8,000 TPM, 200,000 TPD; `whisper-large-v3-turbo` 10 RPM, 100 RPD, 7,200 audio seconds per day. The page labels this table "base limits for the Developer plan" and shows no separate free table, so the free plan is at most this. Gemini: ai.google.dev/gemini-api/docs/rate-limits (now aistudio.google.com/docs/rate-limits) no longer publishes per-model free numbers ("can be viewed in Google AI Studio"); it says limits apply per project and daily quotas reset at midnight Pacific time. The Gemini values in Settings stay conservative placeholders (flash-lite 10 RPM / 250,000 TPM / 250 RPD; 3.8-flash 5 / 250,000 / 100; embedding 100 / 30,000 / 1,000). **To confirm by management**: copy the real numbers from AI Studio → Rate limits and Groq console → Settings → Limits into Admin → Settings → ai → limits. The limiter enforces 80% of whatever is set. | Item 3 of the pilot preparation. The old Groq default would have failed every fallback call. |
| D-183 | **Bid security given as a percentage** ("2% of bid amount") is no longer stored as an amount. New column `tenders.bid_security_note` (migration 0008) keeps the wording; `bid_security` stays empty. The `tender_extract` prompt (version 3) asks for this, the code drops any amount when the note has a "%", and the PPRA adapter does the same for its "Bid Security" field. The tender page, edit form, bid pack and corrigendum check show or compare the note. | Pilot bug found in the walkthrough: a 2% security showed as "PKR 2" (TR-04). |
| D-184 | The tender page names the knowledge-base items the score cites (one badge per item, by title) instead of raw chunk ids like `kb:<uuid>:0`. The API adds `kb_titles` to the tender detail; deleted items show as "Deleted knowledge-base entry". | Pilot bug: raw ids meant nothing to users (TR-05). |
| D-185 | **Clear message when AI fails or waits for quota.** One shared message on every AI screen (tenders, Go/No-Go, regulatory, signals, inquiry briefs, call notes, proposals, content, reply classification): "The AI is busy or today's free AI quota is used up; this runs again automatically after …", "AI is not available" (with the Admin step), "AI is off for this record" (confidential), or "The AI answer could not be used". The raw provider error is kept under "Technical detail". The account's Next best action now shows the latest failed or waiting run (`next_best_action_problem` on the account detail, from `ai_results`), and stops waiting after 60 seconds with "No answer from the AI yet" instead of falling back to "No suggestion yet". | Pilot bug: when Gemini returned 503, the suggestion card said nothing (AM-08, Section 7 rule 3). |

### Pilot support engineering (2026-12-15, `docs/NEXT-STEPS.md` ENG-02 to ENG-08)

`docs/NEXT-STEPS.md` and `docs/BRD-addendum-C.md` are saved. Addendum C is **not** merged into the BRD and not built; it waits for the pilot review. ENG-01 (server) waits for the server details; ENG-09 (OpenAI) waits for the key (it also changes C1 and C3, so it needs its own decision first).

| # | Decision | Why |
| --- | --- | --- |
| D-186 | **Alert e-mail over SSL or STARTTLS.** `SMTP_SSL=true` uses implicit TLS (port 465, the cPanel default) and `SMTP_STARTTLS` the 587 mode; both verify the server certificate. Notification e-mail now goes through one function, `send_email`, and failures are turned into plain sentences by `mail_errors.describe` (wrong password, wrong host, SSL/port mismatch, refused sender, cannot connect), with the raw error after it. The same sentences are used for IMAP (`mailboxes.last_error`, the poll and test buttons). | ENG-02: "wrong password shows a clear error"; Hostidium uses port 465 by default and the old code only supported STARTTLS. |
| D-187 | **Hourly cap for alert e-mail**, Settings `mail.alerts_per_hour` (default 50). An e-mail over the cap gets status `deferred`, is re-queued after 10 minutes, and is sent when the last hour has room. Nothing is dropped and nothing counts as a failure. The cap is system wide and counts only alert e-mail; outreach mailboxes keep their own daily limits (PL-04). | ENG-02: "system sending limits set below Hostidium's hourly limit". The real hourly limit is for Management to get from Hostidium (MG-05); the default is a starting value. |
| D-188 | **IMAP test connection** (`POST /mailboxes/{id}/test`) logs in and opens each folder read-only, reads no message, and stores or clears `last_error`. **SMTP test** (`POST /mail/smtp/test`) sends one e-mail to the Admin who pressed it, now, not through the queue, and is audited. The SMTP password is never returned; the screen shows only whether it is set. | ENG-02 acceptance: test alert sent, test email ingested, wrong password shows a clear error. |
| D-189 | **Feedback** is a `feedback` table (user, kind problem or suggestion, page path and query only, text, optional PNG/JPEG up to 5 MB, status new / triaged / fixed / won't fix, Admin note). Any logged-in user may send; Settings R reads, Settings W triages. A pasted full address is cut to its path, so no other site's address is stored. The screenshot is stored as a normal file but `/files/{id}` needs Settings R for it, because a screenshot can show client data. Admins get an in-app notification (`feedback`, in-app only by default so a busy pilot does not fill their inbox). | ENG-03. |
| D-190 | **Page views** (`page_views`: user, screen with record ids replaced by `:id`, the id kept in `entity_id`, time) are reported by the app shell on every navigation. The same screen and record twice within 30 seconds counts once; addresses that are not app pages (`/api`, `..`) are ignored. The table is not in the audit log (it would be most of it). | ENG-04: "pages used" and "tenders reviewed" need to know which screens were opened; the audit log only has writes. |
| D-191 | **Pilot usage report** (`GET /reports/usage?weeks=`; Admin → Pilot usage; Settings R). Per user and Monday-to-Sunday week (Pakistan time): *logins* (audit `login`), *active days* (days with a login or a screen view; pilot exit rule 4 of 5), *screens* (distinct), *tenders reviewed* (distinct tenders opened or changed), *Go/No-Go decisions* (tender updates that set `decision`), *inquiries handled* (distinct inquiries created or changed by the user), *AI corrections* (tender or regulatory updates that change `corrected_fields`). Plus a speed-to-lead summary and the most used screens. Counting from audit entries means the figures cannot be edited by users. | ENG-04: covers the PILOT-PLAN metrics. |
| D-192 | **Speed to lead before Phase 6:** `inquiries.first_contact_at` and `first_contact_by`, set by the button **First contact made** (`POST /inquiries/{id}/first-contact`, Architect Assist W). The first press counts and later presses change nothing, so the figure cannot be improved afterwards. A real earlier time may be given (`at`), but not before the inquiry was received and not in the future. The Inquiries list shows the time to first contact, or *Waiting* (red after 60 minutes). The Phase 6 Speed-to-Lead module (SL-01..SL-05, Section 6.11) will use these two columns as its start. | ENG-05. |
| D-193 | **Send test alert** (`POST /notifications/test-me`, every logged-in user): in-app, e-mail and Telegram, sent at once, answer per channel with the reason when one fails (not switched on, server not set up, no chat id, the mail server's error). Telegram setup is written step by step in RUNBOOK section 3. | ENG-06. |
| D-194 | **Uptime check** is `infra/uptime_check.py`, a standard-library script for host cron every 5 minutes, outside Docker (a check inside the stack dies with the stack). It treats anything but HTTP 200 from `/health` as down, e-mails the Admin after two failures in a row and once on recovery, keeps its state in one small file, and keeps trying to alert if the mail itself failed. `/health` is red when no worker answers within one second, so a worker busy with a long job can raise a false alarm; the e-mail therefore says to read `/health` first. | ENG-07. If false alarms appear in the pilot, run a second worker for the long crawls rather than loosening the check. |
| D-195 | **Data-safety report** is `python -m app.services.safety_check` (read-only). It checks production settings, users (default passwords, Admin count, roles, 2-step login), confidential records (no stored AI answer for a confidential account), the Redactor on a sample, and that every endpoint refuses a caller who is not logged in. The route lists moved to `app/core/route_audit.py` so the CI test and the report use the same rules. Its default-password list includes the capitalised spellings, because stored hashes are case sensitive. The full role-by-role route test stays in CI. A run needs the production server, so the report for the pilot is made at deployment, not now. | ENG-08. |

`docs/BRD-addendum-B-growth-modules.md` is merged as BRD Section 6.11 (BRD version 1.2), with every B.11 change applied. No code yet: by Section 12, Addendum B work starts only after the pilot gate. Existing requirement IDs are unchanged; NFR-16 and 51 module IDs (WL, CG, RL, IR, SL, RP, AR, PI) are new. Conflicts found while merging were settled as below (Section 13 rule 11); management may overrule any of them.

| # | Decision | Why |
| --- | --- | --- |
| D-169 | "Out of scope" keeps accounting, invoicing and delivery management out. Addendum B adds only light client-project records, monthly effort hours and a manual overdue-invoice flag. The public NPS form and the web-form webhook are the only public pages. | CG-01, CG-02, CG-05 and PI-01 seemed to contradict Section 3. |
| D-170 | Section 13 rule 6 lists the SL-03 auto-acknowledgement as a second exception, matching the new C6. | The rule still named only approved sequence steps. |
| D-171 | Ask Radar has no tool that returns proposal content, for any role; only proposal status, dates and SLA. The BD Executive's read access to proposals through the normal screens is unchanged. | The Phase 8 criterion says a BD Executive cannot see proposal content through Ask Radar, but the matrix (and the code) let BD Executives read proposals. |
| D-172 | Permission cells B.11 left open: Bid Coordinator writes to the Response Library; Architect, BD Executive and Bid Coordinator read Pricing Intelligence; Project Manager reads Knowledge base, Account Map and Analytics. | Bid Coordinators build bid packs and questionnaires (TR-09, RL-03); estimators need PI-03 and PI-04; PMs need the accounts behind their projects. |
| D-173 | The table for CG-06 is `client_references`. | `references` is a reserved word in PostgreSQL. |
| D-174 | IR-03's procurement method uses the existing `tenders.method` column. Speed-to-lead timings are columns on `inquiries`, not a separate table. `tender_awards` gets `competitor_id`. | Avoids a duplicate column; one row per inquiry needs no extra table; WL-03 links awards to competitors. |
| D-175 | Opportunities keep the stages in AM-05. Cancelled and Not pursued are tender stages; an opportunity that ends without a decision is closed as Lost with reason "Client cancelled" or "Other", which starts its debrief. | WL-01 named stages that opportunities do not have. |
| D-176 | One source list for opportunities everywhere: inbound, tender, regulatory, signal, referral, partner, outreach, event (AM-05 plus RP-01), with details in `source_detail`. | AM-05, RP-01 and WL-04 each gave a different list. |
| D-177 | TR-12 stays P3 for automatic capture, but manual entry of award results is built in Phase 6 at the latest. | WL-03 (P1) and PI-04 (P2) depend on award records. |
| D-178 | `ask_radar` is a loop of schema-validated JSON steps (`{"tool", "args"}` or `{"answer", "sources"}`), not a provider's function-calling API. | Works with Gemini and Groq alike and keeps LLM service rule 7 (strict JSON with a schema). |
| D-179 | SL-03: when no architect is assigned yet, the template's fallback text is used. The acknowledgement ignores the outreach sending window but counts towards the mailbox's daily limit. | The ack must go within 2 minutes, at any hour (SL-04), without overloading a mailbox. |
| D-180 | `winloss_analyze` leaves out debriefs of confidential records. | Section 7: confidential records are not sent to free-tier AI. |
| D-181 | G13 (share of revenue from referrals and partners) has no fixed target: baseline first, then tracked quarterly. The impact text of the four new risks was written while merging. | B.11 gave neither. |

## Review fixes (2026-12-13)

Fixes from management's consolidated review of Phases 3, 4 and 5. No new features.

| # | Decision | Why |
| --- | --- | --- |
| D-159 | **Self-contained e2e runs.** `scripts/e2e_run.py` (`make e2e-local`) gives each run a unique run ID, a fresh database `novu_e2e_<run>`, its own Redis process on a free port (nothing saved; the in-memory fakeredis server was tried and cannot carry Celery's broadcasts and stalled under load), mock server, API, worker and web server, then stops them, drops the database and deletes the files, also on failure. Only variables from `.env.example` reach the run, so no real key or mailbox password can. `make e2e` uses its own compose project `novu-e2e` with empty volumes, removed afterwards, so it never touches the production project `novu`. Playwright no longer reuses a running mock server (`reuseExistingServer: false`, or none at all when the runner owns the mock). | The same flake in Phases 3, 4 and 5: a mock left running from an earlier run answered with that run's ID, so new records collided with old ones in a shared database. |
| D-160 | The login form reads the e-mail and password from the form when it is sent, not from React state. | Found by the fresh-server e2e runs: a field filled before the page had hydrated (a fast password manager, or the test) sent an empty password and was refused. |
| D-161 | **Confidential records never reach an AI provider**, proved by `tests/test_confidential_ai.py`: research briefs, call recordings (Whisper on Groq: refused on upload and again by the transcription job if the account became confidential later), pasted call notes, proposal drafts, signal scoring, reply classification and outreach first lines send nothing, and these hard blocks hold even if an Admin lists "no-training" providers. Only the next best action follows that Admin setting, as BRD Section 7 allows; it is empty by default, so it is refused too. A source scan checks that only `app/ai` talks to the providers, so no code can skip the checks. | Section 7; review fix 2. |
| D-162 | Gap found and fixed: the research brief checked only the account's confidential flag. It now also refuses when the inquiry's **opportunity** is confidential (e.g. a brief re-run after the opportunity was flagged). | Section 7. |
| D-163 | The Redactor also replaces **CNIC numbers** (`12345-1234567-1`, or 13 digits unbroken) with `[CNIC_n]` and puts them back in the result. Tests check that briefs, call notes and proposals (built from notes the AI already returned, so redacted a second time) send no e-mail address, phone number, CNIC, money amount or known person name. | Section 7 (personal data); review fix 2. |
| D-164 | **Forced password change** (`users.must_change_password`, migration 0007): set for the seeded Admin, for users an Admin creates and on an Admin's password reset. While set, the API answers only `/auth/me`, `/auth/password` and `/auth/logout`, and the app sends the user to "Choose your password". The new password must differ and may not be a known default. The migration flags existing users who never signed in. | CORE-02, NFR-01; review fix 2. |
| D-165 | In production the seed and the API refuse an `ADMIN_PASSWORD` that is a known default or under 12 characters; empty is allowed (a random one is printed once). | No default password may reach production. |
| D-166 | **Outreach safety proved on the real sending path** (`tests/test_outreach_safety.py`): with `OUTREACH_SENDING_ENABLED=false`, `smtplib` and sockets are never reached; with it on, unapproved, paused or edited sequences, the daily limit, the window, unsubscribe, do-not-contact and suppression still stop the e-mail. No gap was found. | PL-04, PL-06, C6; review fix 3. |
| D-167 | `backup.sh`, `restore.sh` and `restore-check.sh` pass `--env-file` with the repository's `.env`. Without it Compose looked for `infra/.env` and the nightly backup would have failed on a real server. Ubuntu's cron ignores `CRON_TZ`, so the server time zone is set to Asia/Karachi instead. | NFR-08; found while writing DEPLOYMENT.md. |
| D-168 | Default AI models are `gemini-3.5-flash-lite` (fast tasks) and `gemini-3.8-flash` (long tasks). Google answers 404 for `gemini-2.5-flash` and `gemini-2.5-pro` to new API keys. The per-model limits in Settings are placeholders carried over from the old models: set them to the published free limits. | Found with the first real key (2026-12-14). |

## Phase 5: Analytics and hardening (2026-12-13)

Built at management's request before the Phase 3 and Phase 4 reviews; those reviews, and their open questions, are still pending. No schema change in this phase (the database stays at migration 0006).

### Analytics (AN-01..AN-04)

| # | Decision | Why |
| --- | --- | --- |
| D-144 | A period is a range of Pakistan dates, both ends included; default the last 90 days, at most 3 years. **Tenders are counted as a cohort**: those found (created) in the period, and how far they have got since. *Relevant* = IT-related and scored at or above the digest threshold (40, `thresholds.tender_digest_score`). *Submitted* = stage submitted, won or lost. Win rate = won / (won + lost), so tenders still open do not lower it. Sample tenders are left out everywhere. | AN-01. One reading for every tender number; the funnel always adds up. |
| D-145 | Pipeline value = the open opportunities **now** (lead … negotiation), by stage and by source, **per currency**. PKR and USD are never added together: no exchange rate is stored, and a made-up rate would mislead. Won/lost and win rate use opportunities closed in the period. | AN-01 ("pipeline value by stage and source"); Section 10 (money as decimal + currency). |
| D-146 | Proposals: *sent* in the period; *on time* when sent by its SLA due time, *late* after it. Proposals without an SLA are counted but left out of the on-time rate. *Overdue now* = not sent and past due. | AN-01 ("proposals on time vs late"); AA-08 SLA. |
| D-147 | Regulatory items found in the period by opportunity score band (70–100, 40–69, 0–39, not scored) and by regulator. Outreach: messages in the period with **simulated shown apart from sent** (a dry run never looks like real e-mail); replies exclude bounces; reply rate = replies / (sent + simulated); *interested* = replies classified interested; demos = demo steps reached in the period, from each lead's demo history. | AN-01; D-123. |
| D-148 | Every role reads Analytics (Section 4 matrix). The dashboard shows totals and counts only, never record details, so e.g. Marketing sees how many proposals were late but cannot open them. | Section 4. |
| D-149 | **CSV export** (`GET /export/{entity}.csv`): 13 lists (tenders, regulatory, accounts, contacts, opportunities, tasks, signals, inquiries, proposals, product leads, outreach messages, suppression list, content) and 8 chart data sets (`analytics_*`). A list needs Read on **its own area** (Marketing cannot export proposals; Bid Coordinators cannot export Product Lane leads); chart data needs Analytics Read. Filters: the list's search (`q`), `status`, `created_from`/`created_to` (not every screen filter). UTF-8 with a BOM so Excel shows Urdu; cells starting with `= + - @` are prefixed with `'` (CSV/formula injection); at most 50,000 rows, with a note row when cut. **Every export is written to the audit log** (who, which list, filters, row count). Message bodies are not exported. | AN-03; NFR-03; NFR-04 (contact data leaves the system only on purpose and traceably). |
| D-150 | **Monday digest** (`weekly_digest` job, `0 9 * * 1` PKT, already in the schedule settings): to every active **Director** (Admins only if they are also Directors), in the app and by e-mail, linking to /analytics. Content: last week (Monday–Sunday PKT) in numbers, the top 5 new tenders, signals and regulatory items by score and the top new opportunities by value, and the deadlines of the next 14 days (tracked tenders, proposal SLAs, regulatory deadlines). Idempotent per week (`dedupe_key`), so a retry never sends twice. Directors can preview it on the Analytics screen; the preview sends nothing. | AN-02; NFR-07. |
| D-151 | Week grouping in SQL uses a fixed UTC+5 offset, not the named zone `Asia/Karachi`: Pakistan has had no daylight saving since 2009, and the embedded PostgreSQL used on Windows has no time-zone database. | NFR-14. Found by the tests. |
| D-152 | **Metabase (optional)** runs with the `metabase` compose profile on 127.0.0.1:3001 only (SSH tunnel or WireGuard), with its own settings volume and its phone-home features off. It connects as **`metabase_ro`**, created by `make metabase-user` from `infra/metabase-readonly.sql`: read-only transactions, 60 s statement timeout, 5 connections, SELECT only on business tables. Kept out: users, settings, mailboxes, audit_logs, notifications, ai_results, ai_usage, meetings (transcripts), proposal_versions (proposal text), alembic_version; a `metabase_users` view gives names and roles. New tables stay hidden until the script runs again. | AN-04 ("read-only"); NFR-02. |
| D-153 | Charts are built in plain HTML/CSS (no chart library): one-series bars with values written next to them, weekly paired columns with a legend, hover tooltips, a table view and a CSV button on every chart. Colours are two categorical slots checked with a colour-blind validator in light and dark mode. | AN-01; NFR-13; no new dependency. |

### Hardening (NFR checks)

| # | Decision | Why |
| --- | --- | --- |
| D-154 | **Route security test**: the test suite lists every endpoint from the OpenAPI document and checks that each one answers 401 without a login, and 403 for a logged-in user with no role. The only exceptions are listed with a reason: public by design (health, login, logout, inbound web hook, unsubscribe pages) and self-service (own profile, own notifications, own tasks, picker reference data). A new endpoint without a role check fails the build. | NFR-03 ("role checks on every API endpoint, with automated tests"). |
| D-155 | Security review finding, fixed: file downloads (`GET /files/{id}`) only checked Architect Assist files (recordings, NDAs, proposals); any other file could be fetched by any logged-in user, even one without a role. Downloads now need a staff role first (Knowledge base Read, which every role has), then Architect Assist Read for those files. File IDs are random UUIDs, so this was low risk. | NFR-03; security review. |
| D-156 | **Restore test**: `infra/restore-check.sh` (`make restore-check f=…`) restores a backup into a scratch database `novu_restore_check`, checks the schema version, compares every table's row count with the live database, counts the files, then drops the scratch database. The live database and files are never touched. Run monthly (RUNBOOK). | NFR-08 ("a restore is tested monthly and documented"). |
| D-157 | **Performance check**: `scripts/perf_seed.py` fills a separate database `novu_perf` (refuses `novu`) with 50,000 tenders, 20,000 contacts, 8,000 accounts, 3,000 opportunities, 5,000 regulatory items, 10,000 signals and 5,000 tasks; `scripts/perf_check.py` times 19 list and dashboard requests in-process (API code, SQL, JSON; no network or browser rendering), 5 runs each; the slowest run must be under 2 s. The 30-minute crawl target cannot be measured without the live portals; it is bounded by the 3-second-per-host politeness rule and each source's page cap. | NFR-09. |
| D-158 | Test coverage gate: `make coverage` fails below 70% line coverage on `app/services` (NFR-12 asks for services). | NFR-12. |

### Open questions for management (Phase 5)

- Who should receive the Monday digest besides Directors (for example Admins or BD leads)? Today: Directors only.
- Should pipeline value be shown in one currency? That needs an exchange rate entered by someone (none is stored today).
- Should Metabase be installed, and who may use it (it shows all business data, including confidential accounts, to whoever can log in to it)?
- Where is the second backup disk, and who runs the monthly restore test (RUNBOOK) and signs it off?
- The Python dependency audit (`pip-audit`) was not run in this phase; the frontend audit (`npm audit`) found nothing. Approve running `pip-audit` (it sends the package list to the public advisory database).

## Phase 4: Product Lane and Content Studio (2026-12-12)

### Safety rules (management brief for Phase 4)

| # | Decision | Why |
| --- | --- | --- |
| D-123 | `OUTREACH_SENDING_ENABLED` (in `.env`, default **false**). While false, approved sequences run fully (scheduling, window, limits, suppression, personalisation, unsubscribe links, threading) but nothing is sent over SMTP: each message is stored with status **simulated** and shown in Product Lane → Outbox. The e2e stack always runs with false. | Phase 4 brief; C6. Lets management review real output before any e-mail leaves. |
| D-124 | **A sequence sends nothing until a Director or Admin approves it** (`POST /sequences/{id}/approve`, permission Product Lane A). Marketing and BD write sequences and ask for approval (Directors and Admins get a `sequence_review` alert). Any change to the name, product, personalisation switch or steps sends an approved or paused sequence back to **draft**; notes do not. Pausing stops sending at once; resuming needs a new approval. Draft sequences may take enrolments; they wait. | Phase 4 brief; BRD acceptance "a sequence cannot send until approved"; C6. |
| D-125 | Sending window: 10:00–17:00 PKT on working days (Mon–Fri by default, setting `outreach.working_days`), public holidays from Admin → Architect Assist skipped. Outside the window nothing is sent; enrolments start at the next opening. Each step after the first waits its `delay_days` plus up to 3 random hours, then moves into the window. | PL-04; brief ("working days from settings"). |
| D-126 | Per-mailbox daily limit (`daily_limit`, default 40), counted per PKT day over sent **and simulated** messages, so simulated mode shows the real pace. When the limit is reached the step moves to the next opening. Between two sends from one mailbox: `min_gap_minutes` (4) plus a random 0–`max_jitter_minutes` (6). At most 50 steps per 5-minute run. | PL-04 ("random delays", limit 40/day); protects the sending domain's reputation. |
| D-127 | Every e-mail ends with a footer (company name and address from `company_profile`) and an **unsubscribe link** `/api/v1/inbound/unsubscribe/{token}` (a random 43-character token per enrolment), plus `List-Unsubscribe` and `List-Unsubscribe-Post: One-Click` headers. Opening the link shows a confirmation page and changes nothing (mail scanners open links); the button, or a one-click POST from the mail client, adds the address to the suppression list, marks the contact do-not-contact and stops its sequences. The endpoint needs no login, has no CSRF (no cookies used) and is limited to 120 requests an hour per IP. | PL-04, PL-06; RFC 8058. |
| D-128 | Suppression list (PL-06): an address or a whole domain, with a reason (unsubscribe, bounce, manual, do_not_contact, complaint). It is checked at enrolment **and again at send time**; adding an entry stops matching active enrolments. Unsubscribes and bounces cannot be removed in the UI; manual entries can. | PL-06; NFR-06. |
| D-129 | **Any reply stops every active sequence of that contact** (status replied); a bounce (mailer-daemon/postmaster sender, `multipart/report`, `X-Failed-Recipients`) marks the contact's address bounced, suppresses it and stops its sequences (status bounced). Replies are matched by `In-Reply-To`/`References` to our own Message-IDs, else by the sender's address. Auto-replies (`Auto-Submitted`) are filed as Out of office without AI. | PL-04, PL-05, NFR-06. |
| D-130 | Tests never send e-mail: SMTP goes through a replaceable `smtp_send` hook that an autouse test fixture replaces with a recorder; IMAP uses a fake client. SMTP itself uses a verified TLS context (465 implicit TLS or STARTTLS on 587) and the password from the environment variable named by the mailbox (`secret_ref`). A failed send is retried an hour later, and the enrolment stops after 3 failures. | Phase 4 brief; NFR-02. |
| D-131 | Content Studio never posts anywhere: there is no social-network integration. Approved text has a **Copy** button; "Published" is set by hand afterwards, with an optional https link to the post. | CS-03; Phase 4 brief. |

### Product Lane (PL-01..PL-07)

| # | Decision | Why |
| --- | --- | --- |
| D-132 | The product catalogue is the knowledge base: every KB item of type Product. Its ICP is stored on the item in `attributes.icp` (sectors, account types, cities, keywords, notes) and edited in Product Lane → Products & ICP. An ICP typed as free text in older KB items is shown as notes. | PL-01 ("linked to the KB"); no duplicate product table. |
| D-133 | Fit score (PL-03) is rule-based, not AI: the share of ICP rules (sector, account type, city, keyword in name/notes/website description) the company matches, 0–100. Empty ICP = no score. | Free, explainable, no AI quota. |
| D-134 | Lead lists come from: CSV (company, website, city, contact, email, title, phone, notes; contact data source "csv import: <file>"), a directory source (an account-list source with `config.product_kb_id` adds each listed company as a lead with source "directory"), the Signals inbox (SG-06, source "signal") and manual entry. One lead per company per product. A CSV address already used by a contact of another company is not attached. | PL-02. |
| D-135 | Enrichment (PL-03, P2) reads only the lead's **own public website**: the home page and at most one same-site Contact page, through the polite fetcher with the same SSRF guard as research briefs. It keeps the description, e-mail addresses and Pakistani phone numbers published there. No address guessing and no third-party data. A found address becomes a contact only when a person clicks "Add as contact", with data source "Website <page>". | PL-03; C5; NFR-04 (data source). |
| D-136 | Personalisation: when a sequence's switch is on and a step uses `{{first_line}}`, `outreach_personalize` (fast model, names redacted) writes one opening line per enrolment from the company details and website summary, made once and reused by later steps. Confidential accounts are not sent to the AI. If the AI fails or has no quota, the step goes out without the line (the template is written so it still reads well). Templates may use only `{{first_name}} {{name}} {{company}} {{product}} {{sender_name}} {{first_line}}`; others are refused on save. | PL-04 ("AI personalisation"); C6: approved sequence steps are the only automatic external messages, and the approver sees the template and the preview. |
| D-137 | Reply classification (`reply_classify`, fast model) into Interested / Not now / Wrong person / Unsubscribe / Out of office / Other, with a suggested answer that is a **copy-only draft**. A person can change the category; the same effects follow. **Interested** opens one outreach opportunity per account and sequence (stage Lead, product listed, owner = the account owner or else the sequence owner) and alerts that owner (`outreach_interested`). The alert links to the opportunity workspace for users with Architect Assist access, else to the account page. **Unsubscribe** suppresses the address. Replies on confidential accounts are left for a person to classify. | PL-05; C6. |
| D-138 | Replies that reach someone another way (another inbox, a phone call) can be pasted on an enrolment ("record reply") with the same effects as an IMAP reply. Outreach mailboxes without an IMAP host are send-only and are not polled. | PL-05; works before IMAP access is set up. |
| D-139 | Demo tracking (PL-07): none → booked → held → trial → converted, only forwards; no-show and lost can be set at any time before converted. Each change is kept with time and person; converted marks the lead won. | PL-07. |

### Content Studio (CS-01..CS-03)

| # | Decision | Why |
| --- | --- | --- |
| D-140 | Drafts (`content_draft`, long model) for LinkedIn (80–200 words plus hashtags), newsletter (150–350) and client advisory (200–450) from a regulatory item, a case study, a product, or the writer's own angle. **Case studies under NDA are refused**; for others the client's name (from the item's client attribute and every account name found in the text) is replaced by [CLIENT] before the AI sees it, and people's names are redacted by LLMService. | CS-01 ("anonymised won projects"); Section 7. |
| D-141 | Calendar: idea → draft → approved → published, with a planned date. Only Directors and Admins approve (Content A); editing approved text sends it back to draft. Published can only follow approved and is set by hand. Published items cannot be edited or deleted. | CS-02. |

### Test environment

| # | Decision | Why |
| --- | --- | --- |
| D-142 | The e2e mock server also answers Groq chat completions (the fallback LLM), and the local e2e API and worker use their own Redis database. The rate limiter's daily counters are kept in Redis, so many e2e runs on one day had used up the local Gemini budget; e2e then fell back to Groq and was throttled by its token-per-minute limit. That was correct behaviour, but it made e2e depend on how many runs came before. | Deterministic e2e; the quota guard itself is unchanged. |
| D-143 | Phase 2b/3 AI Celery tasks (`process_signal`, `process_inquiry_brief`, `transcribe_meeting`, `meeting_notes`, `proposal_draft`) were not routed to the `ai` queue; they now are, with the new `classify_reply` and `content_draft`. | Section 7 (AI work on its own queue). Found while adding Phase 4 tasks. |

### Open questions for management (Phase 4)

- Which mailbox(es) may send outreach, and with what daily limit? (Default 40 per mailbox.) A separate sending domain or subdomain is safer for the main domain's reputation.
- Are SPF, DKIM and DMARC set up for the sending domain? Do this before `OUTREACH_SENDING_ENABLED=true`.
- Who reviews the first simulated batch before sending is switched on?
- Confirm the sending window (10:00–17:00 PKT, Mon–Fri) and whether Saturday counts.
- Confirm the footer text and postal address shown in every e-mail (`outreach.footer`, `company_profile.address`).
- Fill each product's ICP (sectors, account types, cities, keywords) so leads get fit scores.
- Which case studies may be used for marketing (all non-NDA ones, or only those the client approved)?

## Phase 3: Architect Assist (2026-12-12)

Review postponed to 2026-12-13 at management's request; the open questions below stay open.

### Inquiries, brief and routing (AA-01..AA-03)

| # | Decision | Why |
| --- | --- | --- |
| D-108 | The novulabs.net Quick Inquiry form posts to `POST /api/v1/inbound/inquiry` from the website's server or form plugin, with a shared secret in the `X-Webhook-Secret` header (`INQUIRY_WEBHOOK_SECRET` in `.env`). The webhook is off (503) until the secret is set. It compares the secret in constant time, accepts at most 30 posts an hour per IP and 64 KB per post (JSON or form-encoded, common WordPress field names), and drops posts with a filled `_gotcha` honeypot. CSRF does not apply: no cookies are used. | AA-01 without exposing a public write endpoint. The form must not post from the browser, which would reveal the secret. |
| D-109 | Every inquiry (form, `info@` mailbox, manual WhatsApp/phone) creates or links an account (website domain match first, then the company name; a personal address such as gmail.com gives "<name> (individual)"), a contact (`consent_status` business_contact, source "Inquiry (…)"), a Lead opportunity (source inbound) and a timeline entry. Repeats are deduplicated (Message-ID for e-mail; channel, sender and message otherwise). | AA-01. |
| D-110 | A mailbox has a `purpose`: `log` (AM-09) or `inquiries`. In an inquiries mailbox, each new sender becomes an inquiry. Our own domain, no-reply senders, auto-replies and senders with an inquiry in the last 60 days are skipped; their mail is still logged on the timeline if logging is on. | AA-01 (info@ parsing) without turning every reply into a new lead. |
| D-111 | Routing: an active Architect who owns one of the account's sectors, otherwise any Architect; the least busy wins (open inquiries plus open opportunities they own). With no Architect, the Directors are told to assign it. The Architect gets an in-app/e-mail alert and owns the opportunity. | AA-03 ("by sector and workload"). |
| D-112 | Booking: each user may save a booking link (for example a free Cal.com page) in their profile. The reply draft includes it, or asks the Architect to propose 2–3 times. **Reply drafts are never sent by the system**: they are copied by a person (C6). | AA-03; Cal.com is optional. |
| D-113 | The research brief (`account_brief`, fast model) uses the inquiry, the company's public home page and one "About" page on the same site (polite fetcher, robots.txt, 3 s per host), past interactions and knowledge-base excerpts. Matching offers must cite real excerpts; others are dropped. **The website URL comes from a public form, so only public http(s) addresses on ports 80/443 are fetched, and every redirect is checked; loopback, private, link-local and reserved addresses are refused (SSRF).** Confidential accounts get no AI brief. An hourly job retries briefs still waiting for a key or quota. | AA-02 within 10 minutes when the AI queue is free; Section 7; NFR-03. |

### NDA, calls and notes (AA-04, AA-05)

| # | Decision | Why |
| --- | --- | --- |
| D-114 | NDA and proposal documents are filled with `docxtpl` (Jinja tags in a Word file, values escaped). Built-in sample templates are used until an Admin uploads NovuLabs' own in Admin → Architect Assist; they are marked **[TO CONFIRM]** and the NDA signatory setting starts as "[TO CONFIRM] Name, Title". An uploaded template must fill correctly with sample values or it is refused. | AA-04, AA-06. The real NDA and proposal template were not supplied. |
| D-115 | NDA status: draft → sent → signed, never backwards. Uploading the signed copy (PDF, DOCX or image) marks it signed and moves the opportunity to "NDA signed". The system does not e-mail the NDA. | AA-04, C6. |
| D-116 | Recordings: MP3, M4A, WAV, OGG, FLAC, AMR, MP4, MOV, MKV, WebM up to 300 MB (`MAX_AUDIO_MB`), checked from the bytes. With ffmpeg (in the Docker image) the audio is converted to 16 kHz mono 32 kbit/s MP3 in 10-minute parts and each part is sent to Whisper large-v3-turbo on Groq (free tier) through LLMService (rate limiter, usage records), language auto-detected (English, Urdu or both). Without ffmpeg only files up to 24 MB are accepted. If the quota runs out mid-way, the whole recording is redone later. There is no Gemini fallback for audio. | AA-05: a 30-minute call is 3 requests. Groq's upload limit is 25 MB. |
| D-117 | Audio cannot be redacted, so **recordings of confidential accounts or opportunities are refused**, and their notes and proposals are not sent to the AI. Transcripts and pasted notes go to `call_notes` (long model) with names redacted. The Architect can correct the notes; proposals use the corrected notes. | Section 7. |

### Proposals and SLA (AA-06..AA-08)

| # | Decision | Why |
| --- | --- | --- |
| D-118 | The AI (`proposal_draft`) writes the sections and a work breakdown with hours per rate-card role. **Costs are computed by code**: hours per role × the rate card rate in the configured currency (`proposal_currency`, default PKR). Roles not in the rate card are listed as "not priced" and left out of the total. | AA-06; numbers must not come from the AI. |
| D-119 | Versions: a new version is a copy of the current one (or a fresh AI draft). Only a draft can be edited; once submitted it is frozen. Architect submits → Director approves, or returns with required comments (then the Architect starts a new version). Only an approved current version can be marked Sent; exports of anything not approved are titled "(DRAFT, not approved)". Sent moves the opportunity to Proposal; "Client accepted" moves it to Negotiation. Stages only move forward automatically. | AA-07, C6. |
| D-120 | PDF export uses LibreOffice (headless, in the Docker image) to convert the filled DOCX, so it keeps the template's look. Where LibreOffice is missing (local Windows), a plain PDF with the same content is made with PyMuPDF. | AA-06; zero paid services. |
| D-121 | The SLA starts when the first discovery call is marked held: due 5 business days later at the same time of day (a call on a weekend or holiday starts at 00:00 of the next business day). Weekend = Saturday and Sunday (setting), holidays from Admin → Architect Assist. An hourly job (minute 15) alerts the opportunity owner and the Directors on business day 3 and day 4, then flags and alerts a breach once the due time passes unsent. Each alert is sent once. | AA-08. NovuLabs' working week was not given; Saturday is configurable. |
| D-122 | Call recordings, NDAs and proposal files can be downloaded only by users with Architect Assist access (Marketing cannot). | Section 4 permission matrix. |

### Open questions for management (Phase 3)

- Supply the approved NDA and proposal templates (DOCX) and the NDA signatory's name and title.
- Is Saturday a working day for the 5-business-day SLA?
- Add the 2027 public holidays (Eid dates once announced).
- Who owns the website form? Its server needs the webhook URL and secret (README).
- Confirm the rate card (the seeded one is zeros), so estimates have real amounts.

## Phase 2: Account Map, Regulatory Watch and sector configuration (2026-12-12)

### Management decisions (BRD v1.1 review, 2026-12-12)

| # | Decision | Why |
| --- | --- | --- |
| D-75 | **SEC-05 (knowledge-base coverage report) stays in Phase 2b**, with the rest of M9. | Management decision on the BRD v1.1 merge. |
| D-76 | **`signals.signal_type` replaces `signals.kind`.** Migration 0003 copies every `kind` value into `signal_type`, then drops `kind`. BRD Section 8 was updated to match. | Management decision. One column instead of two overlapping ones. |
| D-77 | **Sector owners move from the setting to the `sector_owners` table in Phase 2** (SEC-02). Migration 0003 maps each old sector key (for example `banking`) to the new sector and each email to its user, then removes `tender_radar.sector_owners` from the stored settings and from the defaults. | Management decision. Owners become data an Admin edits in Admin → Sectors. |
| D-78 | **Tender crawls run hourly Monday to Saturday 09:00–18:00 PKT, and twice a day otherwise (06:00 and 14:00 on Sundays).** A source schedule may now hold several cron expressions separated by `;` (default `0 9-18 * * 1-6; 0 6,14 * * 0`). Beat creates one entry per expression. Migration 0003 updates sources that still had the old default `0 6,14 * * *`. | Management approved the extra portal load to meet "alert within 1 hour" (D-71). Still polite: one request per 3 seconds per host. |
| D-79 | **Punjab: still pending.** The management decision on the `ep.punjab.gov.pk` JSON API is still open (D-47). Punjab is not crawled; Punjab tenders can be added by hand. | Recorded again so that nobody builds the adapter before the decision. |
| D-80 | **Sindh: pending their fix.** The site still serves an expired self-signed certificate and answers HTTP 400 (D-46). The certificate pin is ready; a source can be added from Admin → Sources once Sindh PPRA fixes the site. | Nothing more can be done from our side. |

### Sectors and account types (SEC-01..SEC-04)

| # | Decision | Why |
| --- | --- | --- |
| D-81 | Migration 0003 maps the Phase 1 fixed sector values to the seed sectors (`banking`, `fintech`, `microfinance`, `exchange_companies` and `nbfc` all become `banking-fintech`; `healthcare` becomes `healthcare-pharma`, and so on; the map is in `app/services/reference_data.py`). Old account types (`bank`, `govt_ministry`…) map to the seed account types in the same way. | SEC-01 replaces the fixed lists with tables; existing tenders, accounts, knowledge-base items and owners must keep their meaning. |
| D-82 | A sector's or account type's **slug is made from its name once and never changes**. Renaming changes only the display name; deactivating hides it from new choices but keeps it on old records. Records store slugs. | Prompts, filters, CSV imports and stored tags all refer to slugs. Changing them would silently break old data. |
| D-83 | Sector tags live in one table, `entity_sectors` (entity type, entity id, sector, `source`). `source` is `ai`, `keyword` (a sector keyword matched the text), `source` (inherited from the crawler source, RW-07) or `user`. A person's choice replaces all tags on that record; machine tags only add, and the AI never overrides a person's tags. The UI shows how each tag was set. | One rule for tenders, regulatory items, accounts, knowledge-base items and sources. People stay in control (Section 7). |
| D-84 | The AI prompts get the current sector and account-type lists from the database on every call (name, slug, description, keywords). The AI's answer is checked against those lists: an unknown account type is dropped (and kept in `ai_details.dropped_account_types`); if none is left, the source's account types are used. | SEC-04 and RW-09: a new sector or account type works without a code change, and the AI cannot invent one. |
| D-85 | Alerts for tenders and regulatory items go to the sector's owners (`sector_owners`); when a sector has no owner, to all Directors and BD Executives, as before. | SEC-02, keeps D-60's fallback. |

### Account Map (AM-01..AM-11)

| # | Decision | Why |
| --- | --- | --- |
| D-86 | CSV import (AM-02, AM-10) matches accounts by normalised name and contacts by e-mail. A match fills empty fields only and never overwrites. Possible duplicates: accounts with similar names (same first 4 letters of the normalised name, similarity ≥ 0.88); contacts with the same e-mail, or similar names at the same account. Merging moves contacts, opportunities, tasks, interactions, signals and tags to the kept record; the other is soft-deleted and renamed `<name>#merged-<id>`, and imports that find it follow `merged_into_id` to the kept account. Contacts imported without a `data_source` column get `csv import: <file name>`. | NFR-04 needs a source for each contact. A merged record must not come back with the next import. |
| D-87 | Tasks: Account Map writers (Admin, Director, Architect, BD Executive) create and edit any task. Anyone may update a task assigned to them (mark it done, change the due date), even with read-only Account Map access. People without Account Map read access see only their own tasks. | AM-06. Bid Coordinators and Marketing also get tasks (for example from regulatory items). |
| D-88 | Warmth (AM-07) is a simple, explainable score recalculated nightly (01:30): recency 40 points (falling to 0 over 90 days), activity up to 20 (4 per interaction in 90 days), open deals up to 20 (10 each), signals up to 20 (5 per signal in 30 days). The account page shows the four parts. Nightly warmth values and mailbox poll positions are left out of the audit log. | A score people can check beats a black box. Auditing derived values would flood the log. |
| D-89 | Next best action (AM-08) uses the AI on request only (a "Suggest" button), with contact names redacted. Confidential accounts are refused (409), following D-24. | Saves quota; Section 7 data levels. |
| D-90 | Mailbox logging (AM-09) is read-only IMAP over TLS with certificate checks on (`ssl.create_default_context()`), messages fetched with `BODY.PEEK[]` so nothing is marked read. The first poll only records the latest message; later polls read at most 200 new messages per folder. Messages are logged on the account of each known contact in From/To/Cc. The password is never stored: a mailbox names an environment variable (`secret_ref`, for example `MAILBOX_SALES_PASSWORD`) that holds it. The Admins are alerted once when polling starts to fail. | Secrets only in `.env` (Section 13). Not reading a whole mailbox history on day one. |
| D-91 | The pipeline board uses the browser's own drag and drop, plus a stage menu on each card for keyboard users. A move to "Lost" asks for the reason. Each move is logged on the account timeline. | AM-11 and Section 10 accessibility, with no extra library. |
| D-92 | `GET /users/directory` (id, name, e-mail of active users) is open to every logged-in user, for the assignee and owner pickers. The full user list stays Admin-only. | Every role picks assignees; no other user data is exposed. |

### Regulatory Watch (RW-01..RW-07, RW-09)

| # | Decision | Why |
| --- | --- | --- |
| D-93 | Regulators are read with a config-driven `generic_regulatory` adapter (list page, optional detail page, PDF attachments), and public licensed-institution lists with `generic_account_list`, both added from Admin → Sources. Seeded and enabled: SBP circulars and the FMU notices. **SECP and FATF answer HTTP 403 to our honest user agent, so they are seeded disabled and are not worked around** (C5). | RW-01, RW-07, and C5 (no bypassing blocks). |
| D-94 | No licensed-institution list is seeded as a live source. SBP publishes its lists of banks, microfinance banks, DFIs and exchange companies as PDFs and pages whose layout was not stable enough to configure safely in this phase. An Admin loads them with a CSV import (AM-02) or adds the page as a `generic_account_list` source once its table is confirmed; `generic_account_list` is tested with a saved fixture and end to end with the mock site. | AM-01. Recorded so that nobody assumes the SBP lists are crawled. |
| D-95 | One AI call (`reg_summarize`) returns the summary, what changed, affected account types, sectors, deadlines, opportunity score, matching offers (cited knowledge-base chunks only), the advisory e-mail draft and the LinkedIn draft. | RW-03, RW-04, RW-05 within the free quota: one call per notice instead of three. |
| D-96 | Items are linked to every account whose type is affected (RW-04), with a signal on each. At score ≥ `thresholds.regulatory_task_score` (60) one task per account is created once: for the account owner, otherwise the first sector owner; due 7 days later, or 7 days before the first deadline if that is sooner (at least 1 day ahead); high priority at 80+. The sector owners get one alert per item. Drafts are never sent automatically. | RW-04, RW-05. |
| D-97 | The regulatory crawler keeps no date cut-off: it reads the newest `max_items` (default 50) on the list and skips those already stored (hash of source, URL, reference and title). | A date filter made re-runs report "no new items" by mistake and raised false empty-source alerts. |
| D-98 | Schedules: regulatory crawl daily 07:00, account lists Mondays 05:00, regulatory AI retry hourly (minute 50), warmth 01:30, overdue tasks 09:00, mailboxes every 5 minutes (PKT). A source with an empty schedule uses its module's default. | Regulators publish a few times a week; mailboxes need to feel live. |
| D-99 | An AI answer is reused from the cache for identical input, but a copy of the result is saved for each item (`entity_id`), so a second notice with the same text still gets its own tags, links, tasks and correction history. Next best action never uses the cache. | Saves quota without one item's result hiding another's. |

## Phase 2b: private-sector signals, other regulators, KB coverage (2026-12-12)

| # | Decision | Why |
| --- | --- | --- |
| D-100 | The permission matrix has no Signals row. Signals follow **Accounts** (read R, write W); "Add to Product Lane list" needs **Product Lane W**; the KB coverage report needs Knowledge Base R. | Signals are account leads. |
| D-101 | `product_leads` is created in its minimal form (product, account, fit score, source signal, notes; one per product and account). Lists, sequences and outreach belong to Product Lane. | SG-06 needs somewhere to put the company. |
| D-102 | A signal the AI judges not to be a real signal is kept with AI status `filtered_out`, hidden from the inbox, timeline and warmth score. It creates no account. Hand-entered signals are never filtered out. | News feeds are mostly general news; keeping the row stops it being scored again. |
| D-103 | At score ≥ `thresholds.signal_alert_score` (70) the sector owners get one alert and one task is created, for the account owner or else the first sector owner, due in 3 days. | SG-05. |
| D-104 | Feeds are read without downloading articles. Feeds with a DTD or entity declaration are refused before parsing. | Terms and safety; the headline and summary are enough to score. |
| D-105 | Website check: one request per account; issues are no HTTPS, certificate error, load over 3 s, no viewport tag, copyright year 2 or more years old, outdated technology. Accounts are re-checked after 28 days. Confidential accounts' signals are not sent to the AI. | SG-03, Section 7. |
| D-106 | PTA and MoITT are not crawled because their TLS certificates cannot be verified, FBR because its list needs JavaScript. | C5; verification is never turned off. |
| D-107 | Signal sources whose terms forbid automated or commercial use (PSX, PSEB directory, Business Recorder, Dawn) or that answer 403 (Rozee) are not used. No hiring or directory source is seeded. | SG-01. |

### Open questions for management (Phase 2b)

- Confirm the two news feeds and the five new regulator pages may be read automatically.
- Name any job board or business directory NovuLabs has permission to read, for hiring and directory signals.
- Should PTA be asked to fix its certificate chain, or should PTA notices stay manual?

## Phase 1: Tender Radar (2026-12-12)

### Sources and crawling

| # | Decision | Why |
| --- | --- | --- |
| D-45 | Phase 1 ships three adapters: Federal PPRA EPMS (`ppra_epms`), Khyber Pakhtunkhwa PPRA (`kppra`) and a config-driven `generic_table` adapter. The acceptance criterion asks for "federal + two provinces". Only one province could be built: Sindh, Punjab and Balochistan could not be read when checked (D-46, D-47, ADAPTERS.md). | The Sindh, Punjab and Balochistan portals did not work as public pages on 2026-12-12. `generic_table` lets an Admin add a province without code once its listing works. |
| D-46 | **Sindh: blocked by the site, pin ready.** Sindh (`pprasindh.gov.pk`) serves an expired self-signed certificate (`CN=localhost`, expired 2026-07-22). With management's approval, the certificate was fetched once to pin it, and the Fetcher got a certificate-pin option (`tls_pin_sha256`): verification stays on for every other site, and a pinned site is accepted only if its certificate fingerprint matches exactly. The site still answers every request with HTTP 400, so no Sindh source exists. Status on 2026-12-12: not crawled; nothing more can be done from our side until Sindh PPRA fixes the site. | Approved by management in this phase. A pin is safer than turning verification off, and it is ready for when the site is fixed. |
| D-47 | **Punjab: not crawled; management decision pending.** `eproc.punjab.gov.pk` fails the TLS handshake (also with legacy renegotiation). `ep.punjab.gov.pk` is an Angular app whose tender list comes from a JSON API that the page calls. The API is not documented or offered for public reuse, and it was not called directly to check whether it needs a login. Under C5 (public pages only, use sites as intended) it is not used. **Management has not yet decided whether reading that API is acceptable.** If it approves, a `punjab_ep` adapter can call it through the same polite Fetcher (robots.txt, 3 s per host, cache) with fixture tests; until then Punjab tenders can be added by hand. Status on 2026-12-12: not crawled, decision pending. | C5 makes this a management call, not a technical one. Recorded so that nobody builds it before the decision. |
| D-48 | One `tender_crawl` job per source: Celery Beat gets one entry per enabled source (`tender_crawl:<adapter_key>`) from the source's own `schedule_cron`. "Run now" in Admin → Tender sources starts the same job. Job bodies now take `(db, run)` so a run knows its source. | TR-01 per-source schedules; each run shows in the job monitor with its source. As with D-35, restart `beat` after changing a schedule. |
| D-49 | Politeness lives in one `Fetcher` (`app/adapters/http.py`): robots.txt (cached 24 hours), at least 3 seconds per host tracked in Redis (shared by all workers), a 12-hour page cache, and a 25 MB limit. Adapters cannot open their own connections. | NFR-05 and C5 enforced in one place rather than trusted to each adapter. |
| D-50 | Documents (adverts, tender documents) are downloaded only when the title or text matches the IT keyword list, or the source has `always_download_documents` (set for KP, whose adverts are scanned images). At most 3 attachments per tender, text from the first 20 pages. | Saves bandwidth, OCR time and AI quota on the many non-IT tenders. |
| D-51 | IT keyword matching: a keyword with a capital letter (`IT`, `AI`, `ERP`) matches case-sensitively, an all-lowercase keyword matches in any case, and only whole words match. | Stops "IT" matching "it" or "item", while "software" still matches "Software". |
| D-52 | Dedupe key (TR-02): a hash of the source and its tender reference, or of normalised title + agency + closing date when there is no reference. | The BRD rule, with the source reference preferred because it is exact. |
| D-53 | Corrigenda (TR-11) are found by comparing each re-crawled tender with a snapshot of its last parsed fields. A change to the closing or opening date, title, tender fee or bid security is logged in the timeline. The owner and Bid Coordinators are alerted when the tender is being worked on or has an owner. KPPRA corrigenda come from the corrigendum rows under each listing. | Portals do not publish a common corrigendum feed. |
| D-54 | Source health (TR-14): a source alerts the Admins once when it has 3 empty runs in a row, and on each failed run after retries (the job-failure alert). Admin → Tender sources shows healthy, no new items, failing, not run yet or disabled. | Catches a changed site layout early without repeating alerts. |

### AI pipeline

| # | Decision | Why |
| --- | --- | --- |
| D-55 | Pipeline per tender: `tender_filter` (is it IT?), then `tender_extract`, then `tender_score`. Non-IT tenders stop after the filter (`filtered_out`) to save quota. Extraction reads text in chunks of 12,000 characters, at most 4, and merges the results: the first non-empty value wins, lists are combined. | TR-04 and TR-05 within free-tier limits (Section 7 rule 10). |
| D-56 | Scoring sends the top 8 knowledge-base chunks as `internal` data (redacted). Cited chunk ids that were not in the prompt are dropped and kept apart as `dropped_citations`. | Section 7 rule 9 (cite only what was provided) and the data-privacy table. |
| D-57 | AI-filled fields are listed in `ai_fields` and show an AI badge. A person's edit moves the field to `corrected_fields` (badge removed) and writes the corrected value to `ai_results.corrected_output`, for measuring extraction accuracy. | TR-04, Section 10 UI rule (AI badges), and the 90% accuracy acceptance criterion. |
| D-58 | When the AI is out of quota a tender is `waiting_quota`. The hourly `tender_ai_pending` job (minute 45) re-queues it, and the Celery task re-queues itself on a short wait. Without any AI key it is `ai_unavailable` and the tender stays usable by hand. Every tender is shown either way. | Section 7 rule 3. Missing AI must never hide a tender. |
| D-59 | Go/No-Go assistant (TR-08): eligibility criteria are checked against company documents and the top case studies or capabilities. Company documents that expire before the closing date are listed without AI. The AI suggests; only a Director or Admin records the decision. Moving a tender to "Preparing" needs a Go decision. | TR-08 and the Section 4 matrix (Director has A on tenders). |

### Workflow, alerts and UI

| # | Decision | Why |
| --- | --- | --- |
| D-60 | Instant alert (TR-06): once per tender, when its score reaches `thresholds.tender_alert_score` (70), to the sector's owners. Owners are listed by email in Settings → `tender_radar.sector_owners`; when a sector has none, the alert goes to the Directors and BD Executives. The daily digest (09:00) lists the previous day's tenders that scored 40 or more. | TR-06. Emails are easier for an Admin to edit than user ids. |
| D-61 | Deadline reminders (TR-10) are sent 7, 3 and 1 days before closing and on the closing day (Settings → `tender_radar.reminder_days`). They go only for tenders in Reviewing, Go/No-Go or Preparing, to the owner and the Bid Coordinators. The job runs every 2 hours; each reminder has a dedupe key, so it is sent once. | Reminding about tenders nobody is working on would be noise. NFR-07. |
| D-62 | The bid pack (TR-09) is a DOCX (compliance checklist and a proposal outline built from knowledge-base text blocks, without AI) plus a ZIP of the matched company documents and the tender's own files. | Phase 1 has no proposal generator yet (Phase 3). No AI quota is used. |
| D-63 | Awards (TR-12) are recorded by hand from the published result: winner, amount, date, notes. They are not crawled. | No portal checked publishes awards in a stable, public, parseable form. |
| D-64 | Accounts (TR-13): each procuring agency becomes an account (matched by normalised name; type guessed from the name), and each tender adds a signal to it. The accounts screen is read-only in Phase 1; creating, importing and merging accounts come in Phase 2. | TR-13 needs the link now; the Account Map module is Phase 2. |
| D-65 | Saved views on the tender list are stored in the browser (localStorage), per user and per browser. | No backend table needed. Shared team views can be added later if asked for. |
| D-66 | Manual add and advert upload (`POST /tenders`, `/tenders/upload`) run the same AI pipeline as crawled tenders. | Risk mitigation in BRD Section 15: if a source breaks, staff can still add tenders. |
| D-67 | Seed data: the two working sources, 5 sample accounts and 5 sample tenders titled `[SAMPLE] …`. The samples are marked as already alerted, so seeding sends no notifications. | Section 13 rule 8. |
| D-68 | Recording a decision moves the stage by itself: Go → Preparing, No-Go → Not pursued, with a timeline entry quoting the reason. People move it on by hand from there. | The decision is the reason for the stage change; one click instead of two, and the board stays current. |

### Phase 1 review (2026-12-12)

| # | Decision | Why |
| --- | --- | --- |
| D-69 | End-to-end tests use Playwright (`frontend/e2e/`) against a running stack: `make e2e` (Docker Compose with the `infra/docker-compose.e2e.yml` overlay) or `make e2e-local` (the no-Docker stack). A small Node mock server (`e2e/mock-server.mjs`) stands in for the tender portal and the Gemini API, reached through the existing `GEMINI_BASE_URL` setting. So the real crawler, Fetcher, AI pipeline, rate limiter and alerts all run, but no test touches a live site or uses real AI quota, and the production code has no test-only branches. Each run uses fresh tender references, so runs can repeat on the same database. The test disables its source at the end. | Section 13 rule 7 (no live calls in tests) and C1 (no paid services). Docker was not installed on the build machine, so the suite was run there with `make e2e-local`; `make e2e` was written but not run. |
| D-70 | Extraction accuracy (Admin → Tender AI quality, `GET /api/v1/reports/tender-quality`) is computed per field over the latest 50 AI-extracted tenders (5 to 200 selectable): accuracy = 1 − corrected ÷ AI-filled. An AI value nobody changed counts as right, so a second figure uses only reviewed tenders (owner set, a correction made, or stage past New); that is the one to compare with the 90% target. Each correction now also saves the AI's original value (`ai_results.corrected_output._ai_values`), so the report can show "AI said X, corrected to Y". | The acceptance criterion needs a measured number. Counting unreviewed values as correct would flatter the AI. |
| D-71 | Alert latency is measured over the latest 50 alerted tenders, sample tenders excluded. "From found" is from the crawler finding the tender to the first alert sent (or `alerted_at`); it is compared with the 1-hour target. "From published" uses the portal's publication time, which is usually a date only (00:00 Pakistan time), so it is shown as an upper bound. | Portals do not publish times, so "1 hour after publication" can only be checked approximately. Crawls run twice a day by default; to alert within 1 hour of publication, the crawl schedule would need to be hourly during office hours. |
| D-72 | The IT keyword pre-filter gained spelled-out forms ("information system", "management information system", "computerization", "e-governance", "online system"). The E2E run found that "HR management information system" was dropped by the free pre-filter before the AI saw it. | Missing an IT tender is the worst failure. The pre-filter only removes obvious non-IT tenders; the AI filter decides. Installs where an Admin saved their own keyword list keep theirs and should add these words. |
| D-73 | Notifications are queued only for channels the server is set up for (`SMTP_HOST`, `TELEGRAM_BOT_TOKEN`, Slack webhook), on top of the Admin's on/off switches and each user's choices. In-app always works. The E2E run found that without SMTP or Telegram every alert created email and Telegram deliveries that failed and retried for minutes, keeping the worker from AI and crawl jobs. | CORE-04, NFR-07. A channel that cannot work should not cost worker time. |
| D-74 | Form labels now wrap their input (`Field` component), so screen readers and tests can find each input by its label. Found by the E2E tests. | Section 10 UI rules (accessible forms). |

### Open questions for management (Phase 1)

- **Punjab JSON API (decision pending).** May the system read the tender list from the JSON API behind `ep.punjab.gov.pk` (not documented for reuse)? See D-47 and D-79. Until a decision is made, Punjab is not crawled.
- **Sindh (pending their fix).** Waiting for Sindh PPRA to fix their site (D-46, D-80). The certificate pin is ready.
- **Alert timing (answered).** Hourly crawls Monday to Saturday 09:00–18:00 PKT, twice a day otherwise (D-78).
- **Terms of use.** Neither PPRA EPMS nor KPPRA showed terms of use restricting automated reading, and both are read slowly within robots.txt. Please confirm that this is acceptable.
- **Sector owners.** Fill in Admin → Sectors (Phase 2 moved owners out of settings, D-77). Until then, alerts go to all Directors and BD Executives.
- **Acceptance criteria that need live use.** "Runs 2 weeks", "≥90% field accuracy" and "alert within 1 hour" can only be measured in production with real AI keys.

## Phase 0: Foundation (2026-12-11)

### Scope

| # | Decision | Why |
| --- | --- | --- |
| D-01 | Phase 0 creates only the core and knowledge-base tables from Section 8 (`users`, `settings`, `audit_logs`, `notifications`, `files`, `sources`, `job_runs`, `ai_results`, `ai_usage`, `kb_items`, `kb_chunks`, `rate_card`). Tender, account, regulatory and other tables come with their phases. | Section 13 rule 2: work only on the phase asked for. Each phase adds its tables in its own migration. |
| D-02 | Seed data covers the admin user, knowledge-base items and the rate card only. Sample accounts and sample tenders (Section 13 rule 8) are added in Phases 2 and 1, when their tables exist. | There is nowhere to store them yet. |
| D-03 | KB-08 (PDF/DOCX upload, P2) is built in Phase 0. | It is named in the Phase 0 acceptance criteria. |
| D-04 | CORE-07 (global search) and CORE-09 (tags and notes, both P2) are not built yet. The `tags` column exists on main entities; the UI for it comes later. Ctrl+K opens knowledge-base search for now. | P2 items outside the Phase 0 acceptance criteria. |
| D-05 | The `sources` table is created now (it is a core table), but the source registry API and UI (`/sources`, TR-01) come in Phase 1 with the first adapters. `app/adapters/base.py` defines the common interface from Section 13. | The registry only makes sense with adapters. |

### Auth, roles and security

| # | Decision | Why |
| --- | --- | --- |
| D-06 | Sessions are a signed JWT (HS256, `APP_SECRET_KEY`) in an httpOnly, SameSite=Lax cookie, 12-hour lifetime. Logout writes the token id to a Redis deny-list until expiry. | CORE-01 asks for httpOnly JWT cookies; the deny-list makes logout real. |
| D-07 | CSRF uses the double-submit pattern: a readable `ndr_csrf` cookie that the frontend echoes in `X-CSRF-Token` on POST, PUT, PATCH and DELETE. Login and `/api/v1/inbound/*` (server-to-server, secret header) are exempt. | NFR-01. Works with one origin behind Caddy and needs no server state. |
| D-08 | Login rate limit: 5 failed attempts per 15 minutes per IP address and email pair, counted in Redis. Counting per IP and email pair (not per email alone) stops one attacker from locking a real user out. | NFR-01. |
| D-09 | TOTP secrets are stored encrypted (Fernet, key derived from `APP_SECRET_KEY`). 2FA turns on only after the user proves one code. | CORE-01 and CORE-03 (no plain-text secrets in the database). Changing `APP_SECRET_KEY` invalidates sessions and TOTP enrolments; this is documented in RUNBOOK. |
| D-10 | Permission levels: an `A` (approve) cell grants read and approve, not write. An Admin (`W` on every area) may also approve. A user with several roles gets the union of their rights (for example Director and Architect can both write and approve tenders). | The simplest literal reading of the Section 4 matrix. Phase 4 says "a Director or Admin approves", which confirms that Admin can approve. |
| D-11 | The job monitor, AI usage page and notification test belong to the "Settings, users, sources" area (Admin W, Director R). The audit log has its own row in the matrix. | These are admin screens (Section 10 "Admin"). |
| D-12 | New passwords need at least 12 characters. An Admin cannot deactivate themselves or remove their own Admin role. | Avoids weak passwords and accidental lock-out. |
| D-13 | `/health` (and `/api/v1/health`) is public and returns only up/down states, so Docker and Caddy can use it. It is healthy when DB, Redis, at least one Celery worker and at least one AI provider are up. AI and worker checks are cached for 5 minutes and 30 seconds. | Phase 0 acceptance. The AI check lists models, which uses no generation quota. |

### Audit log

| # | Decision | Why |
| --- | --- | --- |
| D-14 | All writes are captured by a SQLAlchemy `before_flush` hook, so no endpoint can forget to log. Logins, failed logins and logouts are logged explicitly; approvals and outbound sends will be too. Password hashes and TOTP secrets show as `***`. Logs and derived tables (`audit_logs`, `job_runs`, `ai_results`, `ai_usage`, `kb_chunks`, `notifications`) are not audited. | CORE-05 "all writes". Notifications are internal staff alerts, not client sends; their own table is their history. |
| D-15 | A soft delete (setting `deleted_at`) is logged with action `delete`. | Easier to read in the log. |

### AI layer (Section 7)

| # | Decision | Why |
| --- | --- | --- |
| D-16 | Gemini and Groq are called over their REST APIs with `httpx`, not through vendor SDKs. Only code in `app/ai/` calls them. | Fewer dependencies; easy to mock in tests; keeps the "no direct calls elsewhere" rule visible. |
| D-17 | Default models (settings, not code; the Admin must check the current free models and limits at deployment): Gemini `gemini-2.5-flash` (fast), `gemini-2.5-pro` (long), `gemini-embedding-001` at 768 dimensions; Groq `llama-3.3-70b-versatile`. The default limits in `settings.ai.limits` are starting values only. | Section 7 says free models and limits change often and must be checked at build time. This was written without live access to the consoles. **Action for Admin:** check Google AI Studio and the Groq console, then update Settings → `ai`. |
| D-18 | Gemini uses `responseMimeType: application/json` with `responseJsonSchema`. Groq uses JSON mode (`json_object`) with the schema in the system message, because strict `json_schema` mode works only on some Groq models. Pydantic validates every answer. | Section 7 rule 7. |
| D-19 | Rate limiter: one Lua script in Redis checks three limits at once: requests per minute and tokens per minute (token buckets), and requests per day (a counter). Each is enforced at 80% of the configured limit. Waits up to `AI_MAX_WAIT_SECONDS` (60) are slept inside the call. Longer waits raise `QuotaWait`, and the Celery task re-queues itself. The daily counter resets at midnight US Pacific time, when Gemini resets its free daily quota; the same boundary is used for Groq. | Section 7 rules 2 and 3. |
| D-20 | Fallback: on 429 or 5xx, back off exponentially (2 s, 4 s), and after 3 failed tries move to the next provider. Other 4xx errors switch provider at once. When every provider is out of quota, the result is stored as `waiting_quota` with a retry time just after the next daily reset. | Section 7 rule 3. |
| D-21 | The cache key is a hash of task, prompt version, data level and input. Only `ok` results are reused. | Section 7 rule 4. A new prompt version invalidates the cache. |
| D-22 | Prompt files are Markdown with front matter (`version`, `purpose`, `temperature`) and `## System` / `## User` sections with `{{variables}}`. The sample task for Phase 0 is `tender_filter`, which Phase 1 will use. | Section 7 rule 6; the acceptance criterion asks for "a sample task". |
| D-23 | The Admin quota alert fires once per provider and model per day, when 80% of the **enforced** daily cap is used (64% of the provider's limit). | Alerting at 80% of the provider's own limit would fire at the moment the limiter stops all calls, which is too late to act on. |
| D-24 | Data levels: `public` text is sent as it is. `internal` text goes through the `Redactor`: emails, phone numbers, money amounts, known person names (all user names now; contacts from Phase 2) and honorific-plus-name patterns become placeholders, which are restored in the result. `confidential` is refused unless the Admin lists a provider in `ai.no_training_providers` (empty by default). | Section 7, data privacy. Name detection without an NER model cannot be complete; known names plus honorifics is the free and simple option. |
| D-25 | Knowledge-base text is "internal", so it is redacted before embedding, and so are search queries. | Section 7 data-privacy table lists the knowledge base as internal. |
| D-26 | Embeddings use Gemini only (Section 7: no fallback). Each text counts as one request against the embedding quota, which is a conservative assumption. When the quota is used up the item is marked `waiting_quota`, and the hourly `kb_reembed_pending` job re-queues it. | Section 7 models table and rule 3. |

### Knowledge base

| # | Decision | Why |
| --- | --- | --- |
| D-27 | Type-specific fields (product ICP, pricing notes, demo link; case-study problem, solution and results) are stored in an `attributes` JSONB column on `kb_items`. A `keywords` array, `embedding_status` and `content_hash` were added. | KB-01 to KB-03 list fields that Section 8 does not show as columns. A single table with JSONB keeps the schema simple. |
| D-28 | Chunks are about 2,000 characters (about 500 tokens) with a 200-character overlap. The embedded text includes the title, type, sectors, technologies, keywords and attributes, not just the body. | Top-8 retrieval must fit in a prompt (Section 7 rule 9). Metadata makes short items findable. The 3,000-token chunking in rule 10 is for extraction from long documents, which is a different job. |
| D-29 | Re-embedding happens only when the embedded text changes (`content_hash`). Changing tags or the owner does not use quota. | KB-07 "re-embed on change" while saving quota. |
| D-30 | Search uses pgvector cosine distance with an HNSW index. If AI is unavailable (no key or no quota), search falls back to keyword matching and says so in the UI. | Keeps the knowledge base usable without AI. |
| D-31 | Search results cite chunks as `kb:<item id>:<chunk index>`. | Section 7 rule 9 (outputs cite chunk ids). |
| D-32 | Uploads: the real file type is detected from the bytes against an allow-list (PDF, DOCX, PNG, JPEG, TXT, CSV), not from the client's claim. Files are stored under random names without extensions. Downloads are always attachments with `nosniff` and a sandbox CSP, for logged-in users only. Limit 25 MB. | CORE-08, NFR-03. |
| D-33 | OCR runs for PDF pages with fewer than 25 characters of text, when Tesseract is installed (it is in the Docker image, with `eng+urd`). | TR-03 and KB-08. |

### Jobs and notifications

| # | Decision | Why |
| --- | --- | --- |
| D-34 | The sample scheduled job is `kb_doc_expiry_check` (KB-04), daily at 08:00 PKT. It alerts the document owner and every Bid Coordinator (or the Admins if there are none), once per document and expiry date. | A real Phase 0 requirement makes a better sample than a dummy job. |
| D-35 | Beat schedules (cron strings in Settings → `schedules`, Asia/Karachi time) are read when the beat service starts. After changing a schedule, restart `beat`. | Celery Beat has no free dynamic scheduler built in. |
| D-36 | Jobs retry 3 times with exponential backoff (30 s, 60 s, 120 s) on the same `job_runs` row (status `retrying`). The last failure marks the run `failed` and alerts the Admins. "Retry" in the job monitor starts a new run linked to the failed one with `retry_of_id`. | NFR-07, CORE-06. |
| D-37 | Each user picks channels per event type in `notification_prefs.events`. Defaults are in-app plus email. The Admin can switch channels off company-wide in Settings. Telegram needs the user's own chat id. Slack posts to one company webhook and mentions the user by name. WhatsApp is a disabled stub. | CORE-04, C4. |
| D-38 | Notifications carry a unique `dedupe_key`, so the same alert is never stored or sent twice. | NFR-07 (reminders idempotent). |

### Infrastructure

| # | Decision | Why |
| --- | --- | --- |
| D-39 | Docker Compose lives in `infra/docker-compose.yml` (Section 9 layout). The backend container runs `alembic upgrade head` and the idempotent seed on start. | NFR-15: `make setup` and `docker compose up -d` on a fresh server. |
| D-40 | Backups: `infra/backup.sh` writes one `.tar.gz` holding a custom-format `pg_dump` and a tar of the files volume. It keeps 14 daily copies and 8 weekly copies (Sundays), and runs from host cron at 02:00 PKT. `infra/restore.sh` restores both. Redis is not backed up; it holds only queues and caches. | NFR-08. |
| D-41 | Tests use real PostgreSQL 16 with pgvector: the `TEST_DATABASE_URL` server if set, otherwise an embedded server from the `pgserver` package. Redis is `fakeredis`. HTTP to Gemini, Groq, Telegram and Slack is mocked with `respx`. | The app depends on ARRAY, JSONB and vector types that SQLite cannot fake. Section 13 rule 7: no live calls in tests. |
| D-42 | Frontend: hand-written components in the shadcn/ui style (Button, Card, Badge, Table, a native `<dialog>`), not generated by the shadcn CLI. TypeScript is pinned to 5.9, because `eslint-config-next` 16.5 does not support TypeScript 7 yet. | Same look and conventions with fewer dependencies. |
| D-43 | In development, Next.js proxies `/api/*` to the backend. In production, Caddy routes `/api` to the backend. Either way the browser sees one origin, so cookies and CSRF need no CORS. | Section 9 (Caddy routes `/api` to backend). |
| D-44 | Local development can run without Docker: `backend/scripts/dev_services.py` starts an embedded PostgreSQL + pgvector (`pgserver`), and reuses a local Redis/Memurai on port 6379 (database 1) or else starts an in-memory fakeredis TCP server. Celery Beat runs as its own process (`make dev-beat`), because `worker -B` does not work on Windows. Development only; production is always Docker Compose (D-39). | Lets the team run the app on Windows laptops without Docker. No paid service is added. |

### Open questions for management (Phase 0)

- Confirm the free-tier model names and limits at deployment (D-17). No billing account may be linked to either key.
- Supply the real NDA, proposal template, rate card, case studies and company documents. All seeded text not taken from the BRD is marked `[TO CONFIRM]`, and the seeded rate card is zeros.
- Which server will host the system (BRD Section 14)? HTTPS needs a DNS name pointing at it for Caddy.
