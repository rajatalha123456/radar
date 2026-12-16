# Novu Deal Radar — Next steps and requirements (from 15 Dec 2026)

> Save as `docs/NEXT-STEPS.md`. This file lists everything still to do **now**, before and during the pilot. It is split by owner: Management (MG), Marketing (MK) and Engineering (ENG). Engineering items are small and support the pilot; they are not new modules. New modules (Addendum B and Addendum C) wait for the pilot review.

## 1. Order of work

| Step | What | Owner | When |
| --- | --- | --- | --- |
| 1 | Deploy to production server | Management + agent | Week 0 |
| 2 | Configure system, load knowledge base, create users | Management | Week 1 |
| 3 | Small pilot-support engineering items (ENG-01 to ENG-08) | Agent | Week 0–1 |
| 4 | Train team, record "before" baseline | Management | Week 1 |
| 5 | Pilot (4–6 weeks) with weekly review | Everyone | Weeks 2–7 |
| 6 | Marketing preparation in parallel (MK-01 to MK-08) | Marketing | Weeks 0–7 |
| 7 | Pilot report and decisions | Management | Week 8 |
| 8 | Addendum B (Phases 6–8), then Addendum C | Agent | After step 7 |

## 2. Management tasks (MG)

| ID | Task | Done when | Priority |
| --- | --- | --- | --- |
| MG-01 | Create SSH key, buy a VPS (Ubuntu 24.04, 2 vCPU, 4 GB RAM, 50 GB+ SSD, SSH-key login), note IP | `ssh root@IP` works | P1 |
| MG-02 | DNS A record `radar.novulabs.net` → server IP | `nslookup` shows the IP | P1 |
| MG-03 | Give the agent the deploy prompt; fill all secrets in the server `.env` yourself (Gemini, Groq, admin email/password, Hostidium SMTP/IMAP) | Site opens on HTTPS, `/health` green | P1 |
| MG-04 | Read the real free-tier limits in Google AI Studio and enter them in Admin → Settings → ai → limits | Limits saved | P1 |
| MG-05 | Get from Hostidium: SMTP/IMAP host, ports, SSL, hourly/daily sending limit; confirm SPF, DKIM, DMARC are valid in cPanel → Email Deliverability | Values in `.env`; limits entered in system | P1 |
| MG-06 | Create `radar@novulabs.net` for system alerts; connect `info@novulabs.net` over IMAP for inquiries | Test alert received; test email becomes an inquiry | P1 |
| MG-07 | Choose 3–5 pilot users and roles; fill names in `docs/PILOT-PLAN.md`; create users | Every pilot user logged in and changed password | P1 |
| MG-08 | Set sector owners for every active sector | No sector without an owner | P1 |
| MG-09 | Set working days (is Saturday working?) and 2027 public holidays from the official Cabinet Division list; update Eid dates when announced | Settings saved | P1 |
| MG-10 | Load the knowledge base: services, 1–2 case studies per active sector, company documents with expiry dates, rate card, real NDA and proposal templates, NDA signatory name and title | KB coverage report shows no empty active sector | P1 |
| MG-11 | Import existing clients and target accounts (banks, MFBs, insurers, key enterprises) by CSV | Accounts visible with sector and type | P1 |
| MG-12 | Ask the website manager to post the novulabs.net inquiry form to the webhook with `INQUIRY_WEBHOOK_SECRET` | A test form submission creates an inquiry | P1 |
| MG-13 | Record the "before" baseline: hours per day on tenders, bids per month, wins per quarter, average inquiry response time, proposals on time | Baseline sheet saved in `docs/pilot/` | P1 |
| MG-14 | Run a 1-hour team training: Today, Tenders, Go/No-Go, Inquiries, Pipeline, Alerts | Training done, questions logged | P1 |
| MG-15 | Run a 30-minute weekly pilot review; collect bugs and suggestions in one list | Weekly notes in `docs/pilot/` | P1 |
| MG-16 | Keep `OUTREACH_SENDING_ENABLED=false` and `AUTO_ACK_ENABLED=false` during the pilot | Confirmed in Settings and `.env` | P1 |
| MG-17 | Contact Sindh PPRA about their site errors; decide on the Punjab public API (D-47) | Decision recorded | P2 |
| MG-18 | When an OpenAI API key is available: create a separate "Novu Radar" project, set a monthly spend limit, then give the agent ENG-09 | Key in `.env`, limit set | P2 |
| MG-19 | Get 2–3 quotes for ISO 27001:2022 certification (important for bank work) | Quotes received | P2 |

## 3. Marketing preparation (MK) — no code, in parallel with the pilot

| ID | Task | Why now | Priority |
| --- | --- | --- | --- |
| MK-01 | Register a separate outreach domain (for example `novulabs.co`), add it to Hostidium as an addon domain if the plan allows, create 2–3 mailboxes | Protects the main domain's reputation | P1 |
| MK-02 | Set SPF, DKIM and DMARC on the outreach domain | Emails reach the inbox | P1 |
| MK-03 | Warm up the outreach mailboxes for 3–4 weeks (a few real emails per day, rising slowly) | New domains need time to be trusted | P1 |
| MK-04 | Write 2–3 lead magnets: "AML Compliance Checklist 2027", "Hospital Digitalization Guide", "School ERP Buying Guide" | Ready for Addendum C lead capture | P2 |
| MK-05 | Manually test a regulatory newsletter: send the Regulatory Watch summary of one new circular to 5–10 bank contacts who already know NovuLabs; record replies | Proves demand before building NL-01 | P2 |
| MK-06 | Collect case studies, client testimonials (with written consent) and project photos/screenshots | Feeds KB, proposals and content | P1 |
| MK-07 | Post twice a week on the founder's LinkedIn using Content Studio drafts | Builds trust with bank compliance heads | P2 |
| MK-08 | Prepare a target list for the next GITEX / trade event using system accounts and signals | Event follow-up later | P3 |

## 4. Engineering items for the pilot (ENG) — small, no new modules

| ID | Requirement | Acceptance | Priority |
| --- | --- | --- | --- |
| ENG-01 | Production deploy per `docs/DEPLOYMENT.md`, server hardening (non-root user, key-only SSH, ufw 22/80/443, unattended upgrades, timezone Asia/Karachi), Caddy HTTPS, nightly backup cron, one backup + `make restore-check` | Site on HTTPS, health green, restore check passes | P1 |
| ENG-02 | Mail configuration for Hostidium: SMTP for alerts from `radar@`, IMAP for `info@`; system sending limits set below Hostidium's hourly limit; clear error in Admin if SMTP/IMAP login fails | Test alert sent; test email ingested; wrong password shows a clear error | P1 |
| ENG-03 | In-app "Report a problem / Suggestion" button on every page: saves page URL, user, text and optional screenshot to a `feedback` table; Admin list with status (new / triaged / fixed / won't fix) | Pilot users can report in two clicks; Admin sees the list | P1 |
| ENG-04 | Pilot usage report (Admin): logins per user per week, pages used, tenders reviewed, Go/No-Go decisions, inquiries handled, AI corrections made | Report covers the PILOT-PLAN metrics | P1 |
| ENG-05 | Minimal speed-to-lead capture before Phase 6: on each inquiry store `received_at` and a "First contact made" button that stores `first_contact_at`; show elapsed time on the Inquiries list (full SL module stays in Phase 6) | Pilot can measure speed to lead without a sheet | P2 |
| ENG-06 | Telegram alerts setup guide in RUNBOOK and a "Send test alert" button per user | Each pilot user receives a test alert | P2 |
| ENG-07 | Uptime check: a cron on the server pings `/health` every 5 minutes and emails the Admin if it fails twice | Simulated failure sends an email | P2 |
| ENG-08 | Pilot data safety: confirm confidential flags, Redactor and permissions on production data; run the route security test against production config | Report attached to pilot docs | P1 |
| ENG-09 | (When MG-18 is done) Add OpenAI as a provider: structured output, transcription, routing by data level (public → Gemini → Groq → OpenAI; internal → OpenAI after Redactor; confidential → OpenAI only if `ai.allow_confidential_on_openai=true`), usage and cost tracking with monthly budget alert at 80%. Update BRD C1/C3 and Section 7 | Mocked tests pass; spend shown in Admin | P2 |

## 5. Pilot exit criteria (decide at Week 8)

- [ ] Every tender the team found manually was also found by the system.
- [ ] Reviewed extraction accuracy is 90% or more for closing date, agency and bid security.
- [ ] Pilot users logged in on at least 4 of 5 working days per week.
- [ ] At least one bid prepared end to end with checklist and bid pack.
- [ ] Proposals tracked with the 5-day SLA; on-time rate measured.
- [ ] No open P1 bug from the feedback list.
- [ ] Pilot report written: results vs baseline, top problems, recommended order for Addendum B and C.

Only after these are reviewed: start Addendum B (Phase 6), then Addendum C.
