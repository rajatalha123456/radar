# Pilot plan

For NovuLabs management and the pilot team. The pilot runs Novu Deal Radar (BRD Phases 0–5) with real users and real data for 4 to 6 weeks. It is the gate in BRD Section 12: no Addendum B work (Phase 6 onwards) starts until the pilot report at the end of this plan has been reviewed.

Installation, backups and the restore test are in [DEPLOYMENT.md](DEPLOYMENT.md); daily operation is in [RUNBOOK.md](RUNBOOK.md).

## 1. Goals

The pilot answers four questions for management:

1. Does the system find the tenders the team would otherwise find by hand, with correct deadlines, fast enough to act on?
2. Do the AI drafts (scores, extraction, briefs, notes, proposals) save time, and are they accurate enough to trust after review?
3. Does the team actually work in the system every day instead of WhatsApp and inboxes?
4. Is it stable and safe to run: backups, restores, free AI quota, no data leaving the company that should not?

## 2. Timeline

| Week | Focus |
| --- | --- |
| Week 0 (before start) | Server, users, knowledge base loaded, sources checked and switched on, backup and restore test passed, baseline sheet started |
| Weeks 1–2 | Tender Radar and Knowledge Base in daily use; Account Map for the accounts the team works on now; first real inquiry end to end |
| Weeks 3–4 | Full use: inquiries, briefs, call notes, NDAs, proposals with Director approval, regulatory and signals inboxes, content drafts. Product Lane in simulated mode only |
| Weeks 5–6 (optional) | Extension if week 4 data is thin or a blocking bug was fixed late. Management decides at the end of week 4 |
| End | Pilot report (Section 8) and decision meeting |

A short check-in every Monday (30 minutes): numbers from Section 7, open bugs, what to change this week.

## 3. Pilot users and roles

Names are filled in by management before Week 0. One person may hold more than one role (BRD Section 4).

| Role | Pilot users | Who |
| --- | --- | --- |
| Admin | 1 (plus a second Admin as backup) | IT lead: `[NAME]` |
| Director | 1–2 | `[NAME]` |
| Architect | 2 | `[NAME]`, `[NAME]` |
| BD Executive | 1–2 | `[NAME]` |
| Bid Coordinator | 1 | `[NAME]` |
| Marketing | 0–1 (optional) | `[NAME]` |

Rules for every user:

- One account per person; no shared logins. Each person changes the temporary password at first login. Admins and Directors switch on two-factor authentication.
- Report every bug or confusing screen in the bug log (Section 7.7) the same day.
- Mark sensitive accounts and opportunities **confidential**: the AI is then off for them (BRD Section 7).

## 4. What each role does

### Admin (IT lead)

- **Daily (5 minutes):** Admin → Job monitor (no failed jobs), Admin → Sources (no source failing or returning nothing), Admin → AI usage (quota not exhausted), last night's backup present.
- **Weekly:** check sources against their terms and robots.txt before switching on new ones (ADAPTERS.md); review the audit log for logins and failed logins; collect the week's numbers for the Monday check-in.
- **Once in the pilot:** a second restore test (`make restore-check`).

### Director

- **Daily:** Today screen; Go/No-Go decisions on tenders waiting for a decision; approve or return proposal versions.
- **Weekly:** Analytics dashboard and the Monday digest e-mail; the tender AI quality report (Admin → Tender AI quality); chair the Monday check-in.

### Architect

- **Daily:** assigned inquiries and their research briefs; log calls and meetings; paste notes (or upload a recording of a non-confidential call once Groq is configured); draft proposals and submit them for approval within the 5-business-day SLA.
- **Weekly:** correct wrong AI fields in briefs, notes and proposals (corrections are kept and measured); suggest missing knowledge-base items (case studies, capabilities).

### BD Executive

- **Daily:** new tenders and signals; correct wrong tender fields and scores; log every client interaction on the account timeline; keep opportunities and tasks current.
- **Weekly:** pipeline review in the Pipeline board; the manual tender log (Section 7.1).

### Bid Coordinator

- **Daily:** tenders in Preparing: checklists, matching company documents, bid packs; deadline reminders.
- **Weekly:** the manual tender log together with BD; check company document expiry warnings in the knowledge base.

### Marketing (optional)

- **Weekly:** content drafts from regulatory items and case studies; move them through the content calendar. Posting stays manual (Content Studio never posts).

## 5. Data to load before Week 1

The AI can only match and draft from what is in the knowledge base. Load these first, in this order, and replace every seeded `[TO CONFIRM]` text.

| # | Data | Where | Owner |
| --- | --- | --- | --- |
| 1 | Company profile, methodology, support model, security statement | Knowledge base → text blocks | Director |
| 2 | Capabilities and services, with sectors and technologies | Knowledge base → capabilities | Architects |
| 3 | Products (EduCore, Lexis, Amanah Pool OS, Inventory, EMS, NovuCommerce) with ICP and demo links | Knowledge base → products | BD |
| 4 | Case studies, with sector, problem, solution, results, and the "NDA: client name hidden" flag where needed | Knowledge base → case studies | Architects |
| 5 | Company documents for tenders with **issue and expiry dates**: registration, NTN/STRN and tax certificates, audited financial statements, certifications, experience letters, key team CVs | Knowledge base → company documents (upload the PDF) | Bid Coordinator |
| 6 | Rate card (role, PKR and USD per hour) and estimation guidelines | Knowledge base → rate card | Director |
| 7 | NDA template and proposal template (DOCX) | Admin → Architect Assist (templates) | Admin with Director |
| 8 | Public holidays for the pilot period (used by the proposal SLA) | Admin → Architect Assist (holidays) | Admin |
| 9 | Sector owners, alert threshold (default 70), sectors to watch | Admin → Sectors & account types, Admin → Settings | Director |
| 10 | Current key accounts and contacts (CSV import), each contact with its data source | Accounts → Import | BD |

Check the knowledge-base coverage report (Knowledge base → Coverage) after loading: every sector the team sells into should have at least one capability and one case study.

## 6. What stays off during the pilot

| Item | Setting | Why |
| --- | --- | --- |
| Outreach e-mail sending | `OUTREACH_SENDING_ENABLED=false` in `.env` | Sequences may be written, approved and run, but every message is only stored as *simulated* for review. Real sending needs mailboxes, limits and SPF/DKIM/DMARC first (DEPLOYMENT.md, end of pilot) |
| Auto-acknowledgement of inquiries (SL-03) | Not built yet (Addendum B, Phase 6); when built it ships with `AUTO_ACK_ENABLED=false` | No message leaves without a person (constraint C6) |
| WhatsApp channel | Off (plug-in disabled) | Paid channel (constraint C4) |
| Paid AI tiers | No billing account linked to the Gemini or Groq projects | Constraint C1; going over a free limit then returns "waiting for AI quota" instead of a charge |
| AI for confidential records | Confidential flag on | Free tiers may use the data they receive (BRD Section 7) |

## 7. Metrics to report

Start a baseline sheet in Week 0 and fill it every Monday. "System" means the number comes from the application; "Sheet" means the team records it.

### 7.1 Tenders found: system vs manual (G1)

- **What:** of the relevant tenders the team finds by hand (newspapers, portals, contacts), how many the system also found, and how many relevant tenders the system found that the team did not.
- **How:** BD and the Bid Coordinator keep a manual tender log (date seen, source, title, reference number). Each Monday, match it against Tenders (search by reference or title).
- **Target:** 100% of relevant manually found tenders also in the system, for the sources the system covers. List tenders from sources the system does not cover separately: they show which adapters to add.

### 7.2 Extraction accuracy (TR-04)

- **What:** share of AI-extracted fields that people did not have to correct; closing date accuracy in particular.
- **How:** Admin → Tender AI quality (per field, from saved corrections). In Week 2 and Week 4, the Bid Coordinator checks 25 tenders each against the source documents, so the sample reaches 50.
- **Target:** closing date correct for at least 90% of the 50-tender sample (Phase 1 criterion).

### 7.3 Alert latency (G2)

- **What:** time from the tender's publication to the alert, and from crawl to alert.
- **How:** Admin → Tender AI quality, alert latency section (median and worst).
- **Target:** under 24 hours from publication; under 1 hour from crawl for tenders scoring 70 or more.

### 7.4 Speed to lead

- **What:** time from an inquiry arriving to the first human contact (reply, call or meeting).
- **How:** until SL-01 is built (Phase 6), from the Inquiries page (received time) and the first interaction logged on the account timeline. Record each inquiry in the sheet.
- **Target:** baseline only in the pilot; BRD goal G11 is a median under 15 business minutes.

### 7.5 Proposals on time (G4)

- **What:** proposals sent within 5 business days of the discovery call.
- **How:** Analytics → proposals on time vs late (AA-08 SLA timer).
- **Target:** 95% or more.

### 7.6 Usage: logins per week

- **What:** active users per week and logins per user, per role.
- **How:** Admin → Audit log, action `login`, by week.
- **Target:** every pilot user signs in at least 3 working days a week by Week 2.

### 7.7 Bugs found

- **What:** bugs and blocking usability problems, by severity.
- **How:** one shared bug log with: ID, date, reporter and role, screen, steps, expected, actual, severity (blocker / major / minor), status, fixed in version.
- **Target:** no open blocker at the end of the pilot.

### 7.8 Also watch

- AI quota: days on which any provider reached its daily limit (Admin → AI usage).
- Failed jobs and source failures per week (Admin → Job monitor, Admin → Sources).
- Backups present every day; restore tests passed (RUNBOOK section 6).
- Time saved, by asking Architects and the Bid Coordinator in Week 4: minutes per brief, per proposal and per bid pack compared with before.

## 8. Pilot report and decision

At the end, the Admin and a Director write a 2-page report with:

1. The numbers from Section 7, week by week, against their targets.
2. Sources that worked, failed or are missing (from 7.1).
3. Open bugs by severity, and what was fixed during the pilot.
4. What users liked and what they worked around (one paragraph per role).
5. AI quota: was the free tier enough? Which tasks hit limits?
6. Recommendation: go live, extend the pilot, or stop. Before any real outreach: approved mailboxes and daily limits, SPF, DKIM and DMARC for the sending domain, simulated messages reviewed.
7. Which Addendum B phase to start first, if any, given the results (BRD Section 12).

The decision meeting reviews the report. Only after that may Phase 6 start.
