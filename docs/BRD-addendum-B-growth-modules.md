# Addendum B — Growth modules (M10 to M17)

> Insert this section into `docs/BRD.md` as **Section 6.11** (after 6.10 Multi-industry coverage). Apply the "Changes to existing sections" list (B.11) to the rest of the BRD in the same commit. Requirement IDs here are new and stable. Do not change existing IDs.

Phases 0–5 find and win new work. Addendum B adds eight modules that make NovuLabs learn from every deal, grow existing clients, answer tenders and questionnaires faster, reach international buyers, respond to leads in minutes, and use referrals, partners and its own pricing history.

All constraints in Section 3 still apply: zero recurring software cost, free-tier AI through `LLMService` (rate limiter, cache, Redactor), confidential records never sent to AI, and no outbound message without human approval, except where this addendum defines a narrow, approved exception (SL-03).

## B.1 Module overview

| Code | Module | Main benefit |
| --- | --- | --- |
| M10 | Win/Loss Intelligence (WL) | Learn why deals and tenders are won or lost; raise win rate |
| M11 | Client Growth (CG) | Keep and grow existing clients: support contracts, renewals, upsell, references |
| M12 | Response Library (RL) | Reuse approved answers for tenders, RFPs and security questionnaires |
| M13 | International Tender Radar (IR) | Find World Bank, ADB, UN and Gulf (UAE, Saudi) opportunities |
| M14 | Instant Lead Response (SL) | Acknowledge inbound leads within minutes and get meetings booked faster |
| M15 | Referrals and Partners (RP) | Track who brings work, reward referrers, manage partner firms and joint bids |
| M16 | Ask Radar (AR) | Ask the system questions in English or Urdu and get answers from live data |
| M17 | Pricing Intelligence (PI) | Compare estimates with actual effort and competitor prices to price bids better |

## B.2 M10 Win/Loss Intelligence (WL)

| ID | Requirement | Priority |
| --- | --- | --- |
| WL-01 | When a tender or opportunity moves to Won, Lost, Cancelled or Not pursued, the owner must complete a short debrief within 7 days: outcome, primary reason, secondary reasons, winning competitor (if known), winning price (if known), our price, decision maker feedback (free text), lessons learned. Overdue debriefs create a task and appear on the Today screen. | P1 |
| WL-02 | Reasons come from a managed list (Admin → Win/Loss reasons). Seed: Price; Technical score; Experience / references; Missing document; Eligibility; Relationship; Timeline; Scope fit; Competitor incumbent; Client cancelled; Late submission; Other. | P1 |
| WL-03 | `competitors` table: name, country, website, sectors, notes. Debriefs and tender awards (TR-12) link to competitors. | P1 |
| WL-04 | Win/Loss dashboard: win rate by sector, account type, source (tender / inbound / signal / referral / outreach), deal size band, competitor and owner; top loss reasons; trend by quarter. | P1 |
| WL-05 | Monthly AI analysis (`winloss_analyze`): reads the last 6 months of debriefs (redacted) and produces 3–5 patterns with evidence counts and one suggested action each. Shown to Directors; never shown as fact without the counts. | P2 |
| WL-06 | Optional client feedback request after a decision: an approved email template the owner sends manually (copy or send with approval). Answers are entered into the debrief. | P3 |
| WL-07 | Go/No-Go (TR-08) shows our past win rate and top loss reasons for the same agency, sector and size band. | P2 |

## B.3 M11 Client Growth (CG)

| ID | Requirement | Priority |
| --- | --- | --- |
| CG-01 | A Won opportunity creates a `client_projects` record: name, account, products/services, contract value, start date, go-live date, end date, project manager, support contract status (none / proposed / active / expired), support renewal date. | P1 |
| CG-02 | Client health score 0–100 per client account, recalculated nightly from: recent interactions, open issues entered by the team, NPS, support contract status, days since last contact, and overdue invoices if entered manually. Shows red / amber / green with the reasons. | P1 |
| CG-03 | Expansion triggers create tasks and alerts for the account owner: (a) project go-live without a support contract after 14 days; (b) support renewal in 60 and 30 days; (c) project anniversary; (d) new tender, regulatory or private signal for a client account; (e) health score drops below 50. | P1 |
| CG-04 | Upsell suggestions (`upsell_suggest` AI task): from the client's projects, sector and knowledge-base products and services, suggest up to 3 next offers with a reason. Shown on the account page; never sent automatically. | P2 |
| CG-05 | NPS survey: a short approved email template (score 0–10 plus one comment) sent by the owner with approval, 30 days after go-live and then yearly. Responses are captured via a simple public form link with a signed token (no login), stored against the client. | P2 |
| CG-06 | References and testimonials: track which clients agreed to be a reference or gave a testimonial, with consent date, allowed use (tenders only / website / public), and expiry. The Response Library and proposal drafts may only use references with valid consent. | P1 |
| CG-07 | Client Growth dashboard: active clients, health distribution, support contract coverage %, renewals due in 90 days, expansion revenue won. | P1 |

## B.4 M12 Response Library (RL)

| ID | Requirement | Priority |
| --- | --- | --- |
| RL-01 | Library of approved answers: question, answer, category (company, technical, security, compliance, HR, financial, references, methodology), sectors, tags, owner, status (draft / approved / retired), last reviewed date, linked evidence (knowledge-base documents). Embedded for semantic search like KB-07. | P1 |
| RL-02 | Import: extract question-and-answer pairs from past proposals, bids and filled questionnaires (DOCX, XLSX, PDF) with AI (`qa_extract`); each pair starts as draft for human approval. | P1 |
| RL-03 | Questionnaire autofill: upload a questionnaire (XLSX or DOCX). The system finds each question, matches the best approved answers (vector search plus AI check `qa_match`), fills a draft with a confidence level per answer, and marks low-confidence or unanswered items for review. | P1 |
| RL-04 | Export the filled questionnaire in the same format and layout as uploaded (XLSX cells or DOCX table cells), plus a review report listing changed and unanswered items. | P1 |
| RL-05 | Answers that mention certifications, registrations or financial figures must link to a knowledge-base document; if that document has expired, the answer is flagged and cannot be used without review. | P1 |
| RL-06 | Review cycle: answers older than 180 days since review are flagged to their owner. | P2 |
| RL-07 | Tender bid packs (TR-09) and proposal drafts (AA-06) pull approved answers from the library first, and only then generate new text. | P2 |
| RL-08 | Usage tracking: which answers were used in which bids, and the outcome of those bids (links to WL). | P3 |

## B.5 M13 International Tender Radar (IR)

| ID | Requirement | Priority |
| --- | --- | --- |
| IR-01 | Add tender adapters for international and donor-funded opportunities using the existing adapter model, polite fetcher and source health checks. Prefer an official API, RSS feed or published data export where one exists. The developer verifies each source's terms before enabling it and records the result in `docs/ADAPTERS.md`. | P1 |
| IR-02 | Candidate sources: World Bank procurement notices (Pakistan and selected countries); Asian Development Bank consulting and procurement notices; UN Global Marketplace (UNGM) public notices; UNDP procurement notices; Pakistani agencies running donor-funded projects (for example MoITT and NITB project pages); Saudi Etimad public tender listings; UAE federal and emirate procurement portals with public listings. Sources that require login to view tenders are not crawled; they are supported by manual add and email-alert parsing (IR-05). | P1 |
| IR-03 | Fields added to tenders: country, funding agency (World Bank / ADB / UN / government / other), procurement method (for example QCBS, CQS, individual consultant), language, currency, eligibility notes (nationality restrictions, local registration or local content requirements). | P1 |
| IR-04 | Non-English tenders (for example Arabic) are translated with the AI layer; the original text is kept and shown beside the translation. Public data, so no redaction needed. | P1 |
| IR-05 | Email-alert ingestion: a dedicated mailbox receives official tender alert emails (for example World Bank email alerts); the system parses them into tenders. | P2 |
| IR-06 | Market readiness checklist per country (Admin-editable): registrations required (for example Etimad registration for Saudi Arabia), local partner needed, documents needed, status for NovuLabs. Go/No-Go shows the checklist for the tender's country. | P2 |
| IR-07 | Time zones: tender deadlines are stored with their source time zone and always displayed in PKT with the original shown on hover. | P1 |

## B.6 M14 Instant Lead Response (SL)

| ID | Requirement | Priority |
| --- | --- | --- |
| SL-01 | Measure speed to lead for every inquiry: time from inquiry received to first human contact (reply, call or meeting logged), in elapsed time and business-hours time. Shown on the Inquiries page and in Analytics. | P1 |
| SL-02 | Escalation: if an inquiry has no human contact after 15 business minutes, alert the assigned architect again and a backup (configurable); after 60 business minutes, alert Directors. | P1 |
| SL-03 | Auto-acknowledgement (narrow exception to constraint C6): when enabled by an Admin (`AUTO_ACK_ENABLED`, default false), the system sends one acknowledgement email within 2 minutes of a web-form or email inquiry. It uses only a Director-approved fixed template with merge fields (name, company, assigned architect name, booking link). No AI-generated text, no pricing, no commitments. Sent once per contact per 30 days. Logged in the audit log. | P1 |
| SL-04 | Outside business hours, the acknowledgement states when the team will respond (next business day), using working days and holidays from settings. | P2 |
| SL-05 | Optional website chat widget (self-hosted, for example Chatwoot) whose conversations create inquiries. The bot only collects name, company, email, need and preferred time, and shares the booking link; it does not answer technical or pricing questions. | P3 |

## B.7 M15 Referrals and Partners (RP)

| ID | Requirement | Priority |
| --- | --- | --- |
| RP-01 | Every opportunity records its source in detail: referral (by which contact or client), partner (which partner firm), event, tender, inbound, signal or outreach. | P1 |
| RP-02 | Referrers: track who referred whom, status of the referred opportunity, agreed reward (amount or type), reward status (pending / due / paid). Rewards are only recorded, never paid by the system. | P1 |
| RP-03 | Partners: partner firms (local and international, for example Gulf or UK partners) with type (reseller, white-label client, joint-bid partner, technology partner), countries, sectors, contacts, agreements (with file and expiry), and revenue share terms. | P1 |
| RP-04 | Joint bids: a tender or opportunity can list partners and each party's role and share. | P2 |
| RP-05 | Referral prompts: after a positive NPS (9–10) or a successful go-live, create a task for the owner to ask for a referral or reference (links to CG-05, CG-06). | P2 |
| RP-06 | Dashboard: revenue and pipeline by source, top referrers, partner performance. | P1 |

## B.8 M16 Ask Radar (AR)

| ID | Requirement | Priority |
| --- | --- | --- |
| AR-01 | A chat panel where users ask questions in English or Urdu (for example "Which banks have we not contacted in 60 days?", "Top 5 open opportunities this month", "Which tenders close next week in healthcare?"). | P1 |
| AR-02 | Safety design: the AI never writes SQL. It can only call a fixed set of read-only query tools (for example `search_accounts`, `list_opportunities`, `list_tenders`, `get_account_timeline`, `pipeline_summary`, `winloss_summary`), each enforcing the user's role permissions (Section 4) exactly like the API. | P1 |
| AR-03 | Data passed to the AI is redacted (Section 7); confidential records are summarised only as counts, never with content. | P1 |
| AR-04 | Answers show the records they came from as clickable links, and say plainly when no data was found. The assistant does not invent numbers. | P1 |
| AR-05 | Read-only in version 1: the assistant can suggest an action (create task, draft email) but the user confirms it through the normal screens. | P1 |
| AR-06 | Every question, tool call and answer is logged; Admins can review usage. | P2 |

## B.9 M17 Pricing Intelligence (PI)

| ID | Requirement | Priority |
| --- | --- | --- |
| PI-01 | Actual effort capture for client projects: hours per role, entered monthly by the project manager or imported from a CSV timesheet export. | P1 |
| PI-02 | Estimate vs actual report per project and per role, with variance %, and averages by sector and project type. | P1 |
| PI-03 | Estimation guidance: when drafting a proposal estimate (AA-06), show the historical variance for similar projects and suggest an adjustment range. The rate card calculation stays deterministic; the user decides any adjustment. | P2 |
| PI-04 | Price benchmarks for tenders: from award records (TR-12) and win/loss debriefs (WL-01), show the range of winning prices for similar tenders (same agency, sector, size), and our past bid prices and outcomes. | P2 |
| PI-05 | PI data never leaves the server except as redacted aggregates; individual client prices are treated as internal data. | P1 |

## B.10 Data model additions

| Table | Key fields |
| --- | --- |
| `winloss_reasons` | name, is_active |
| `debriefs` | entity_type (tender / opportunity), entity_id, outcome, primary_reason_id, secondary_reason_ids[], competitor_id, winning_price, our_price, currency, feedback, lessons, completed_by, completed_at, due_at |
| `competitors` | name, country, website, sectors[], notes |
| `client_projects` | account_id, opportunity_id, name, services[], contract_value, currency, start_date, go_live_date, end_date, pm_user_id, support_status, support_renewal_date |
| `client_health` | account_id, score, band, reasons (JSON), computed_at |
| `nps_responses` | account_id, contact_id, project_id, score, comment, token_hash, sent_at, answered_at |
| `references` | account_id, contact_id, type (reference / testimonial / case study), allowed_use, consent_date, expires_at, file_id, text |
| `rl_answers` | question, answer, category, sectors[], tags[], owner_id, status, last_reviewed_at, evidence_kb_ids[], embedding vector(768) |
| `rl_questionnaires` | name, account_id, tender_id, file_id, format (xlsx / docx), status, exported_file_id |
| `rl_items` | questionnaire_id, location (sheet/cell or table/row/col), question, matched_answer_id, draft_answer, confidence, status (auto / review / approved / unanswered) |
| `rl_usage` | answer_id, entity_type, entity_id, used_at |
| `market_checklists` | country, item, required, status, notes |
| `inquiry_timings` (or columns on `inquiries`) | received_at, first_contact_at, first_contact_type, response_minutes_elapsed, response_minutes_business, escalation_level |
| `auto_ack_log` | inquiry_id, contact_email, template_version, sent_at |
| `referrals` | referrer_contact_id, referrer_account_id, opportunity_id, reward_type, reward_amount, currency, reward_status |
| `partners` | name, type, countries[], sectors[], website, revenue_share_terms, agreement_file_id, agreement_expires_at |
| `opportunity_partners` | entity_type, entity_id, partner_id, role, share_percent |
| `ask_logs` | user_id, question, tool_calls (JSON), answer, created_at |
| `effort_actuals` | project_id, month, role, hours, source (manual / csv) |

Add to `tenders`: country, funding_agency, procurement_method, language, original_text, translated_text, currency, eligibility_notes, source_timezone.
Add to `opportunities`: source_detail (JSON: referrer, partner, event, etc.).

## B.11 Changes to existing sections

- **Section 2:** add one sentence: "Addendum B adds learning (win/loss), client growth, a response library, international tenders, instant lead response, referrals and partners, a question assistant and pricing intelligence."
- **Section 3 goals:** add KPIs **G9** win rate by quarter (target set after 2 quarters of debriefs); **G10** support contract coverage of delivered projects (target 70%); **G11** median speed to lead under 15 business minutes; **G12** questionnaire turnaround time (baseline, then −50%); **G13** share of revenue from referrals and partners.
- **Section 3 constraints:** add to C6: "Exception: SL-03 auto-acknowledgement with a Director-approved fixed template, disabled by default."
- **Section 4 roles:** add a **Project Manager** role (Client Growth projects, effort actuals, NPS for own projects). Update the permission matrix for the new modules: Directors and Admins see all; Architects and BD see WL, CG, RL, RP, AR within their permissions; Marketing sees RL (read), RP (read), references; Project Managers see CG and PI for their projects.
- **Section 5 module map:** add rows M10–M17.
- **Section 6.3:** TR-08 shows WL-07 history and IR-06 checklist; TR-09 uses RL-07.
- **Section 6.6:** AA-01 records SL-01 timings; AA-06 uses RL-07 and PI-03.
- **Section 7 AI tasks:** add `winloss_analyze`, `upsell_suggest`, `qa_extract`, `qa_match`, `translate_tender`, `ask_radar` (tool-calling, read-only tools only). All use the rate limiter, cache and Redactor.
- **Section 8:** add the tables and columns in B.10.
- **Section 10 API:** add endpoint groups `/debriefs`, `/competitors`, `/winloss/*`, `/client-projects`, `/client-health`, `/nps` (including a public token endpoint), `/references`, `/response-library/*`, `/questionnaires/*` (upload, autofill, export), `/markets/checklists`, `/inquiries/{id}/timings`, `/referrals`, `/partners`, `/ask` (chat), `/effort-actuals`, `/pricing/*`. **UI:** Win/Loss dashboard and debrief form; Clients (health, projects, renewals); Response Library and Questionnaire workspace; International filters on Tenders; Speed-to-lead widget; Referrals and Partners; Ask Radar chat panel; Pricing reports.
- **Section 11 NFR:** add NFR-16: the public NPS form and any public token endpoint are rate-limited, accept only signed single-use tokens, and expose no other data.
- **Section 12 phases:** add a **Pilot gate (4–6 weeks)** after Phase 5 with real users; no Addendum B work starts until the pilot report is reviewed. Then:
    - **Phase 6 (about 4 weeks):** M10 Win/Loss, M11 Client Growth, M14 Instant Lead Response.
    - **Phase 7 (about 5 weeks):** M12 Response Library, M13 International Tender Radar.
    - **Phase 8 (about 4 weeks):** M15 Referrals and Partners, M16 Ask Radar, M17 Pricing Intelligence.
- **Section 14 risks:** add (a) "Team skips debriefs" → mandatory debrief tasks, Today screen, Director review; (b) "Auto-acknowledgement seen as spam or wrong" → off by default, fixed approved template, once per 30 days, audit log; (c) "Ask Radar leaks data across roles" → read-only tools with the same permission checks as the API, role tests; (d) "International portals change terms or need login" → terms check per source, manual add and email-alert ingestion. Add open questions: "Which countries to target first (UAE, Saudi Arabia, UK, other)?" and "Referral reward policy (amount, when paid)?"

## B.12 Acceptance criteria

**Phase 6**
- [ ] Moving a tender or opportunity to Won or Lost creates a debrief task; the debrief form saves reasons, competitor and prices; overdue debriefs show on Today.
- [ ] Win/Loss dashboard shows win rate by sector, source and competitor on seeded data; Go/No-Go shows history for the same agency.
- [ ] A Won opportunity creates a client project; a go-live without support contract after 14 days creates a task; renewals alert at 60 and 30 days.
- [ ] Client health scores compute nightly with visible reasons; NPS public form works with a signed single-use token and stores the response.
- [ ] Reference consent is enforced: a reference without valid consent cannot be inserted into a proposal or bid.
- [ ] Speed to lead is recorded for every inquiry; escalation alerts fire at 15 and 60 business minutes.
- [ ] With `AUTO_ACK_ENABLED=false` nothing is sent. With it true and an approved template, exactly one acknowledgement is sent within 2 minutes (tested with mock SMTP), not repeated within 30 days, and logged.

**Phase 7**
- [ ] Q&A pairs are extracted from a sample past proposal and questionnaire as drafts and can be approved.
- [ ] A sample XLSX and a sample DOCX questionnaire are autofilled with confidence levels and exported in their original layout; low-confidence items are flagged.
- [ ] An answer linked to an expired certificate is flagged and blocked from autofill.
- [ ] At least 3 international sources run (or are ingested via email alerts) with fixture tests; tenders show country, funding agency and method; an Arabic sample is translated with the original kept.
- [ ] Deadlines from other time zones display correctly in PKT.

**Phase 8**
- [ ] Opportunities record detailed source; referrals and partners can be created and linked; source dashboard shows pipeline and revenue by source.
- [ ] Ask Radar answers 10 scripted questions correctly from seeded data, cites records, says "no data" when appropriate, and role tests prove a BD Executive cannot see proposal content or confidential records through it.
- [ ] Effort actuals can be entered or imported; estimate-vs-actual report and tender price benchmarks show on seeded data.
