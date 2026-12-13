# Novu Deal Radar — Business Requirements & Build Specification

Dec 11, 2026 · @Raja Talha

## 1. Document control and how to use this document

Novu Deal Radar is an in-house, self-hosted sales and business-development platform for NovuLabs that finds tenders, tracks regulatory triggers, manages key accounts and speeds up proposals, with zero recurring external software cost.

| Item | Value |
| --- | --- |
| Document | Business Requirements Document (BRD) and Build Specification |
| System name | Novu Deal Radar |
| Owner | NovuLabs management |
| Version | 1.1 (1.0 initial draft, plus Addendum A: multi-industry coverage, Section 6.10) |
| Primary readers | NovuLabs leadership, solution architects, developers, and an AI coding agent (Claude in VS Code) |
| Language of the system | English UI; content may contain Urdu |
| Time zone / currency | Asia/Karachi (PKT); PKR and USD |

### How to use this document with an AI coding agent

1. Export this document as Markdown and save it in the repository as `docs/BRD.md`.
2. Create a `CLAUDE.md` file in the repository root that says: "Read docs/BRD.md before any work. Follow Section 13. Build one phase at a time."
3. Give the agent one phase at a time from Section 12, for example: "Implement Phase 0 from docs/BRD.md. Stop when its acceptance criteria pass."
4. Review and test each phase before starting the next one.
5. Record every decision or assumption the agent makes in `docs/DECISIONS.md`.

Requirement IDs (for example `TR-04`) are stable. Use them in commit messages, tests and tickets so work can be traced back to this document.

## 2. Executive summary and business context

NovuLabs wins enterprise work through tenders, regulatory deadlines and trust. Today it waits for inbound inquiries, so the system's job is to find opportunities first and let architects arrive prepared.

### About NovuLabs

- Enterprise software house headquartered in Islamabad (I-10/3), Pakistan ([novulabs.net](https://www.novulabs.net/)).
- Deepest expertise: AML/CFT compliance (including goAML and FMU Pakistan reporting) for regulated financial institutions.
- Other verticals: healthcare, government and public sector, e-commerce, manufacturing and logistics, education.
- NovuLabs serves all industries; the system is sector-neutral and driven by the knowledge base (Section 6.10).
- Services: enterprise software, websites, mobile apps, ISO 20022 / SWIFT XML / HL7 FHIR integration, APIs, cloud, AI automation, custom SaaS, staff augmentation.
- Ready products: Amanah Pool OS, Inventory Management, EduCore, NovuCommerce, Employee Management System, Lexis (law firm case management).
- Sales model: "Talk to an architect, not a rep". A free 45-minute discovery call with a senior architect, an NDA up front, and a written proposal within 5 business days.

### Current state and problems

| Area | Today | Problem |
| --- | --- | --- |
| Lead sources | Website Quick Inquiry form, info@ email, WhatsApp, social media | Mostly passive; no proactive discovery |
| Tenders | Found manually, if at all | Relevant public tenders are missed or found late |
| Regulatory changes | Read ad hoc | Each new SBP, FMU or SECP rule is a sales opportunity that is not acted on systematically |
| Key accounts | Knowledge sits in people's heads, chats and inboxes | No single view of who was contacted, when, and what is next |
| Proposals | Written by architects from scratch | Architect time is spent on research and formatting, risking the 5-day promise |
| Products | Promoted through posts | No repeatable outreach for product sales to schools, law firms and SMEs |

### The solution in one paragraph

Novu Deal Radar is one web application with nine modules. It watches public tender portals, regulator websites and public private-sector signals every day, uses free-tier hosted AI models to read and score what it finds against NovuLabs' capabilities, links each opportunity to target accounts, alerts the right person, and drafts the follow-up documents: bid checklists, account briefs, NDAs, call notes and proposals. A separate product lane runs controlled outreach for the ready-made products. Every component is open source and runs on NovuLabs' own server, except the AI, which uses free API tiers.

## 3. Goals, KPIs, scope and constraints

The system succeeds if NovuLabs sees every relevant tender, reacts to every relevant regulation within a week, and never misses the 5-day proposal promise.

### Business goals and KPIs

Targets are starting proposals for management to confirm after the first 3 months of data.

| ID | Goal | KPI | Starting target |
| --- | --- | --- | --- |
| G1 | Never miss a relevant public tender | Relevant tenders found by the system vs found manually | 100% of manually found tenders also appear in the system |
| G2 | Act fast on tenders | Time from tender publication to alert | Under 24 hours |
| G3 | Turn regulation into pipeline | Regulatory items summarised and linked to accounts | Within 2 working days of publication |
| G4 | Keep the proposal promise | Proposals sent within 5 business days of the discovery call | 95% or more |
| G5 | Save architect time | Architect hours per proposal | 50% reduction vs current baseline |
| G6 | Grow the pipeline | Qualified opportunities created per month | Baseline in month 1, then +25% per quarter |
| G7 | Sell products repeatably | Product demos booked per month | Baseline in month 1, then tracked monthly |
| G8 | Cover every industry | Opportunities created per sector per month | Every active sector has at least one source of leads |

### In scope

- Tender discovery, extraction, scoring, alerting and bid preparation (Tender Radar).
- Regulatory monitoring, summarisation and account linking (Regulatory Watch).
- Key-account CRM with contacts, interactions, opportunities and tasks (Account Map).
- Inbound inquiry handling, research briefs, NDA generation, call transcription and proposal drafting (Architect Assist).
- Product lead lists and email outreach sequences (Product Lane).
- Draft content for LinkedIn and newsletters (Content Studio).
- Knowledge base of capabilities, products, case studies and company documents.
- Dashboards and weekly digest (Analytics).
- Private-sector signals: hiring, website, growth and directory signals for companies in any industry (M9, Private-Sector Signals).
- Sector configuration: sectors, sector owners and account types managed as data by an Admin (Section 6.10).

### Out of scope (version 1)

- Automatic posting to LinkedIn or any automation of LinkedIn accounts.
- Scraping any website that needs a login, or any personal social media profiles.
- Paid data providers, paid APIs and paid SaaS tools.
- Accounting, invoicing and project delivery management.
- A public customer-facing portal.

### Hard constraints

| ID | Constraint |
| --- | --- |
| C1 | Zero recurring external software cost. Only open-source or free self-hosted components. No paid APIs or paid tiers (paid scrapers, paid enrichment, paid AI plans). AI uses free API tiers only. |
| C2 | Runs on one NovuLabs-owned server (or a free-tier cloud VM) using Docker Compose. |
| C3 | AI uses the free tiers of hosted APIs (Gemini primary, Groq fallback) within their limits, so no AI hardware is needed. The LLM layer must be swappable, and paid tiers stay disabled by default. |
| C4 | Paid channels (for example the WhatsApp Business API) are optional plug-ins that are off by default. Free channels (email, Telegram bot, Slack webhook) are the defaults. |
| C5 | Scraping is limited to public pages, respects robots.txt and rate limits, and never bypasses logins or CAPTCHAs. |
| C6 | No external message is sent without a human approving it, except steps of an outreach sequence a human has already approved. |
| C7 | Client data and NDAs stay on NovuLabs infrastructure; only public or redacted text is sent to free-tier AI (Section 7). |

Accepted small costs outside the software: the existing domain, electricity and server hardware, and existing mailboxes.

## 4. Users, roles and permissions

The system has six roles. Access is role-based, and every create, update, delete, approval and outbound send is written to the audit log.

| Role | Who | Main jobs in the system |
| --- | --- | --- |
| Admin | IT lead / CTO | Users, roles, sources, mailboxes, AI models, backups, settings |
| Director | CEO / founders | All dashboards, Go/No-Go decisions on tenders, proposal approval, pipeline review |
| Architect | Senior solution architects | Discovery calls, call notes, proposal drafting, technical review of tenders |
| BD Executive | Business development / sales staff | Accounts, contacts, tasks, tender preparation, outreach sequences, inquiries |
| Bid Coordinator | Person who assembles tender documents | Tender checklists, document packs, deadlines, submission tracking |
| Marketing | Marketing / content staff | Content Studio, campaigns, product lane lists |

### Permission matrix

R = read, W = create and edit, A = approve, — = no access.

| Area | Admin | Director | Architect | BD Executive | Bid Coordinator | Marketing |
| --- | --- | --- | --- | --- | --- | --- |
| Settings, users, sources | W | R | — | — | — | — |
| Knowledge base | W | W | W | R | W | R |
| Tender Radar | W | A | W | W | W | R |
| Regulatory Watch | W | R | W | W | R | W |
| Account Map | W | W | W | W | R | R |
| Architect Assist and proposals | W | A | W | R | R | — |
| Product Lane outreach | W | A | — | W | — | W |
| Content Studio | W | A | R | R | — | W |
| Analytics | R | R | R | R | R | R |
| Audit log | R | R | — | — | — | — |

A user may hold more than one role. Record ownership (owner of an account, opportunity or tender) is separate from role and drives notifications.

## 5. System overview and module map

Novu Deal Radar is one application with nine business modules on a shared core. Every module writes its findings to the Account Map, so each client has one history.

```
SOURCES                      NOVU DEAL RADAR (self-hosted)                 OUTPUTS
Tender portals (PPRA,e-PADS) ->  [Tender Radar]      [Regulatory Watch]   -> Alerts (Telegram/email)
Regulators (SBP,FMU,SECP)    ->  [Architect Assist]  [Product Lane]       -> Bid packs
Inbound (web form, email)    ->  [   Account Map: the shared CRM     ]    -> NDAs and proposals
Directories (schools, law)   ->  [Content Studio]    [Analytics]          -> Approved outreach emails
Mailboxes (IMAP replies)     ->  [Knowledge Base | AI: Gemini + Groq    ] -> Dashboards, weekly digest
Private signals (jobs, news) ->  [Private-Sector Signals | Sectors      ] -> Signals inbox
                                 [Postgres | Core: auth, jobs, alerts   ]
```

Sources on the left are read on a schedule; the knowledge base and the AI layer at the bottom power every module; outputs on the right always pass through a person first.

| Code | Module | What it does |
| --- | --- | --- |
| M0 | Core platform | Login, roles, settings, notifications, audit log, job monitor, files |
| M1 | Knowledge Base | NovuLabs capabilities, products, case studies, company documents, rate card; vector search for AI |
| M2 | Tender Radar | Finds, reads, scores and tracks public tenders; Go/No-Go and bid packs |
| M3 | Regulatory Watch | Tracks SBP, FMU, SECP and FATF publications; summarises impact; links affected accounts |
| M4 | Account Map | Shared CRM: accounts, contacts, interactions, signals, opportunities, tasks |
| M5 | Architect Assist | Inbound inquiries, research briefs, NDAs, call transcripts, proposal drafts, 5-day SLA |
| M6 | Product Lane | Lead lists and controlled email sequences for EduCore, Lexis and other products |
| M7 | Content Studio | Drafts LinkedIn posts, newsletters and client advisories for review |
| M8 | Analytics | Dashboards, weekly digest, CSV exports |
| M9 | Private-Sector Signals | Finds private companies in any industry that likely need software now |

### Example end-to-end flow: one tender

1. At 06:00 PKT the PPRA adapter finds a new tender and downloads its advert PDF.
2. Text is extracted (OCR if scanned) and the AI fills the structured fields.
3. The AI decides it is IT work and scores it 82 against the knowledge base.
4. The fintech owner gets a Telegram alert; the tender appears on the "Today" screen.
5. The procuring agency is linked to its account, and a signal is added to the account timeline.
6. A Director makes the Go/No-Go decision using the eligibility check.
7. The Bid Coordinator works through the auto-built checklist and exports the bid pack; reminders fire at 7, 3 and 1 day before closing.
8. The result (won or lost, winner, price) is recorded and flows into Analytics.

## 6. Functional requirements

Each requirement has a stable ID and a priority: P1 = must have in its phase, P2 = should have, P3 = nice to have.

### 6.1 M0 Core platform (CORE)

| ID | Requirement | Priority |
| --- | --- | --- |
| CORE-01 | Email and password login with argon2 hashing, session via httpOnly JWT cookies, optional TOTP two-factor authentication. | P1 |
| CORE-02 | User management and role assignment as in Section 4. | P1 |
| CORE-03 | Settings screen for company profile, thresholds, schedules, mailboxes, notification channels and AI model choice. Secrets are read from environment variables, never stored in plain text in the database. | P1 |
| CORE-04 | Notification centre: in-app notifications plus pluggable channels (email, Telegram bot, Slack webhook; WhatsApp plug-in off by default). Each user chooses channels per event type. | P1 |
| CORE-05 | Audit log of all writes, approvals, outbound sends and logins, with user, time, entity and before/after values. | P1 |
| CORE-06 | Job monitor: list of scheduled and running background jobs, last run, duration, items found, errors, and a manual "run now" and "retry" button. | P1 |
| CORE-07 | Global search across tenders, accounts, contacts, opportunities, regulatory items and knowledge base. | P2 |
| CORE-08 | File storage on a local Docker volume with virus-safe handling (no execution, content-type checks), served only to logged-in users. | P1 |
| CORE-09 | Tags and custom notes on every main entity. | P2 |

### 6.2 M1 Knowledge Base (KB)

The knowledge base is the system's memory of what NovuLabs can do. All AI matching and drafting reads from it.

| ID | Requirement | Priority |
| --- | --- | --- |
| KB-01 | Store capabilities and services with description, keywords, sectors and technologies. | P1 |
| KB-02 | Store products (EduCore, Lexis, Amanah Pool OS, Inventory, EMS, NovuCommerce) with features, target customers (ICP), pricing notes and demo links. | P1 |
| KB-03 | Store case studies with sector, problem, solution, technologies, results, and an "NDA: client name hidden" flag. | P1 |
| KB-04 | Store company documents needed for tenders (registration certificates, tax certificates, financial statements, certifications, experience letters, team CVs) with issue date and expiry date. Alert 30 days before a document expires. | P1 |
| KB-05 | Store reusable text blocks (company profile, methodology, support model, security statement) for proposals and bids. | P1 |
| KB-06 | Store a rate card (role, rate per hour in PKR and USD) and estimation guidelines for proposal drafting. | P1 |
| KB-07 | Split every item into chunks, create embeddings with the Gemini embedding model, and store them in pgvector for semantic search. Re-embed on change. | P1 |
| KB-08 | Upload PDF or DOCX files into the knowledge base; text is extracted automatically. | P2 |

### 6.3 M2 Tender Radar (TR)

| ID | Requirement | Priority |
| --- | --- | --- |
| TR-01 | Source registry: each tender source is a configurable adapter (name, base URL, type HTML / RSS / PDF list, schedule, rate limit, enabled flag). Adding a source must not require changes to core code. | P1 |
| TR-02 | Crawl each enabled source on schedule (default daily 06:00 and 14:00 PKT). Deduplicate by source plus reference number, or by a hash of title, agency and closing date. | P1 |
| TR-03 | Download tender documents and advertisements (PDF, images). Extract text; when a PDF is scanned, run OCR (Tesseract, English plus Urdu). | P1 |
| TR-04 | AI extraction into structured fields: procuring agency, title, reference number, sector, category, publication date, closing date and time, bid opening date, tender fee, bid security, procurement method, eligibility criteria, required documents, contact details, location. | P1 |
| TR-05 | AI relevance: first a yes/no filter for IT and software work, then a 0–100 relevance score against the knowledge base, with the matched capabilities and a 2–3 sentence reason. | P1 |
| TR-06 | Alerts: score at or above the threshold (default 70) triggers an immediate alert to owners of the matching sector. Sector owners come from the sector configuration (SEC-02); a sector with no owners alerts all Directors and BD Executives. A daily digest at 09:00 PKT lists all new tenders above 40. | P1 |
| TR-07 | Tender pipeline stages: New, Reviewing, Go/No-Go, Preparing, Submitted, Won, Lost, Cancelled, Not pursued. Each stage change is logged with a reason. | P1 |
| TR-08 | Go/No-Go assistant: compare eligibility criteria with company documents and case studies; show met, not met and unclear items, missing documents, and a suggested decision. Final decision is made by a Director. | P1 |
| TR-09 | Bid preparation: generate a compliance checklist from the required documents, attach matching company documents from the knowledge base, and draft the technical proposal outline. Export the pack as a ZIP and a DOCX. | P2 |
| TR-10 | Deadline reminders at 7, 3 and 1 day before closing, and on the closing day, to the tender owner and Bid Coordinator. | P1 |
| TR-11 | Detect corrigenda and addenda for tracked tenders and alert the owner when dates or requirements change. | P2 |
| TR-12 | Record award results (winner, price, date) where published, building a competitor and pricing history. | P3 |
| TR-13 | Link each tender's procuring agency to an account in the Account Map (create the account if missing). | P1 |
| TR-14 | Source health: if a source returns zero items for 3 runs in a row, or fails, alert the Admin. | P1 |

Candidate tender sources (the developer must verify each URL, its structure and its terms of use in Phase 1):

- Federal PPRA and its e-procurement system (e-PADS).
- Provincial procurement authorities: Punjab, Sindh, Khyber Pakhtunkhwa, Balochistan.
- Procurement pages of State Bank of Pakistan, SECP, NADRA, and of commercial banks, universities and hospitals that publish tenders on their own sites.
- Optional: international development-bank procurement notices for Pakistan.

### 6.4 M3 Regulatory Watch (RW)

| ID | Requirement | Priority |
| --- | --- | --- |
| RW-01 | Source registry of regulators, using the same adapter model as TR-01. Default sources: SBP circulars, FMU notices and guidance, SECP circulars and notifications, FATF publications. | P1 |
| RW-02 | Fetch new items daily, store the original document and its text. | P1 |
| RW-03 | AI summary: what changed, which entity types are affected (banks, MFBs, exchange companies, NBFCs, insurers, brokers and others), compliance deadlines, and the NovuLabs capabilities or products that help. Include a 0–100 opportunity score. | P1 |
| RW-04 | Link each item to all affected accounts in the Account Map by entity type, and create a signal on each account. | P1 |
| RW-05 | For items scoring at or above 60, create a task for the account owners and draft a short client advisory email and a LinkedIn post for human review. | P2 |
| RW-06 | Regulatory calendar showing compliance deadlines extracted from items. | P2 |

RW-07 to RW-09 (regulators for all industries, and affected entity types from the database instead of the fixed finance list in RW-03) are in Section 6.10.3.

### 6.5 M4 Account Map (AM)

| ID | Requirement | Priority |
| --- | --- | --- |
| AM-01 | Accounts with type, sectors, regulator, city, website, tier, owner and status. The type comes from the managed account-types list (SEC-03; seed list in Section 6.10.2), and an account can be tagged with one or more sectors (SEC-04). | P1 |
| AM-02 | Import accounts from CSV, and from regulator-published lists of licensed institutions through source adapters. | P1 |
| AM-03 | Contacts per account with name, designation, role in buying (decision maker, influencer, user, gatekeeper), email, phone, source of the data and consent status. | P1 |
| AM-04 | Interaction timeline per account and contact: emails, calls, meetings, events, notes, tender and regulatory signals. | P1 |
| AM-05 | Opportunities with stages: Lead, Discovery call, NDA signed, Proposal, Negotiation, Won, Lost. Fields: value (PKR or USD), probability, expected close date, products or services, source (inbound, tender, regulatory, referral, outreach, event). | P1 |
| AM-06 | Tasks with due date, owner, priority and link to any entity; overdue tasks highlighted and notified. | P1 |
| AM-07 | Warmth score 0–100 per account from recency and number of interactions, open opportunities and new signals. Recalculated nightly. | P2 |
| AM-08 | Next best action suggested by AI for each account, shown on the account page. | P2 |
| AM-09 | Email logging: connect shared and personal mailboxes over IMAP; emails to or from known contacts are attached to the timeline automatically. | P2 |
| AM-10 | Duplicate detection and merge for accounts and contacts. | P2 |
| AM-11 | Kanban and list views of opportunities, with filters by owner, stage, sector and source. | P1 |

### 6.6 M5 Architect Assist (AA)

| ID | Requirement | Priority |
| --- | --- | --- |
| AA-01 | Inbound capture: a webhook endpoint for the novulabs.net Quick Inquiry form, parsing of the info@ mailbox over IMAP, and manual entry (for WhatsApp or phone inquiries). Each inquiry creates or links an account, a contact and an opportunity at stage Lead. | P1 |
| AA-02 | Research brief within 10 minutes of a new inquiry: company summary from its public website, sector, likely needs, matching case studies and products, and past interactions. | P1 |
| AA-03 | Routing: assign the inquiry to an architect by sector and workload, and notify them. Send the client a booking link (self-hosted Cal.com, optional) or let the architect propose times. | P1 |
| AA-04 | NDA generation from a DOCX template with fields filled from the account and contact. Track status: draft, sent, signed. | P1 |
| AA-05 | Call notes: upload an audio recording (or paste notes); transcribe with Whisper on the Groq free tier (English and Urdu); extract pain points, scope, integrations, compliance needs, budget signals, timeline, stakeholders and open questions. | P1 |
| AA-06 | Proposal draft generator: from call notes, brief and knowledge base, create a structured proposal (executive summary, understanding of needs, solution, scope and deliverables, work breakdown, effort estimate from the rate card, timeline, team, assumptions, commercials, support model). Export to DOCX and PDF using the NovuLabs template. | P1 |
| AA-07 | Proposal versioning and approval: Architect submits, Director approves or returns with comments; only approved versions can be marked Sent. | P1 |
| AA-08 | 5-business-day SLA timer from the discovery call (Pakistan public holidays configurable), with alerts at day 3 and day 4 and a breach flag. | P1 |

### 6.7 M6 Product Lane (PL)

| ID | Requirement | Priority |
| --- | --- | --- |
| PL-01 | Product catalogue linked to the knowledge base, each with its ideal customer profile. | P1 |
| PL-02 | Product lead lists from CSV import, from configured public directory sources (for example school or law-firm directories), and from signals added in the Signals inbox (SG-06). | P1 |
| PL-03 | Enrichment from the lead's own public website: description, email addresses and phone numbers published there, and a fit score. | P2 |
| PL-04 | Email sequences: multi-step templates with AI personalisation per lead, sending limits per mailbox (default 40 per day), sending window 10:00–17:00 PKT Monday to Friday, random delays, an unsubscribe link in every email, automatic stop on reply or unsubscribe. | P1 |
| PL-05 | Reply classification via IMAP: Interested, Not now, Wrong person, Unsubscribe, Out of office, Other. Interested replies create an opportunity and alert the owner. | P1 |
| PL-06 | Suppression list honoured by every sequence. | P1 |
| PL-07 | Demo tracking: demo booked, held, trial started, converted. | P2 |

### 6.8 M7 Content Studio (CS)

| ID | Requirement | Priority |
| --- | --- | --- |
| CS-01 | Draft LinkedIn posts, newsletter items and client advisories from regulatory items, won projects (anonymised) and product updates. | P2 |
| CS-02 | Content calendar with status: idea, draft, approved, published (published is set manually after posting). | P2 |
| CS-03 | One-click copy of approved text. No automatic posting to any social network. | P2 |

### 6.9 M8 Analytics (AN)

| ID | Requirement | Priority |
| --- | --- | --- |
| AN-01 | Dashboard: tenders found, relevant, submitted, won; win rate; pipeline value by stage and source; proposals on time vs late; regulatory items by score; outreach sent, replies, interested, demos. | P1 |
| AN-02 | Weekly digest email every Monday 09:00 PKT to Directors with last week's numbers, top new opportunities and upcoming deadlines. | P1 |
| AN-03 | Export any list or chart data to CSV. | P2 |
| AN-04 | Optional Metabase container connected read-only to the database for ad-hoc reports. | P3 |

### 6.10 Multi-industry coverage and M9 Private-Sector Signals (SEC, RW, SG)

This section is Addendum A. NovuLabs sells software services to every industry, not only finance. The system must find, score and route opportunities for any sector, driven by configuration and the knowledge base rather than hard-coded finance rules.

#### 6.10.1 Principles

1. **No sector is hard-coded.** Sectors, account types, regulators and sector owners are data in settings or tables, editable by an Admin without code changes.
2. **The knowledge base decides fit.** AI scoring for any sector uses only the services and case studies stored in the knowledge base. A sector with no case studies scores lower, and the UI says why.
3. **Same pipeline for every sector.** Tenders, regulatory items, signals and inquiries all flow into the same Account Map, alerts and analytics.

#### 6.10.2 Sector configuration (SEC)

| ID | Requirement | Priority |
| --- | --- | --- |
| SEC-01 | A `sectors` table managed in Admin → Sectors: name, slug, description, keywords (for the free pre-filter), active flag. Seed list below. | P1 |
| SEC-02 | Each sector has one or more owners (users). Alerts for a sector go to its owners; if none, to all Directors and BD Executives. Replaces the `tender_radar.sector_owners` setting (migrate existing values). | P1 |
| SEC-03 | Account types are a managed list (`account_types` table), not an enum. Seed list below. Existing values are migrated. | P1 |
| SEC-04 | Every tender, regulatory item, signal, account, opportunity and knowledge-base item can be tagged with one or more sectors. AI extraction suggests the sector; users can correct it. | P1 |
| SEC-05 | Knowledge-base coverage report: per sector, number of services, case studies and products, with a warning for sectors that have none. | P2 |

**Seed sectors:** Banking and Fintech; Insurance; Capital Markets; Healthcare and Pharma; Education; Government and Public Sector; Telecom; Energy and Utilities; Manufacturing; Logistics and Transport; Retail and E-commerce; Real Estate and Construction; Agriculture and Food; Hospitality and Travel; Media; Legal and Professional Services; NGOs and Development; Other.

**Seed account types:** Bank; Microfinance Bank; DFI; Exchange Company; NBFC; Insurer; Broker; Government Department; Autonomous Body; Hospital; Clinic Chain; Pharma Company; University; School; School Chain; Telecom Operator; Utility; Manufacturer; Logistics Company; Retailer; E-commerce Brand; Real Estate Developer; Hotel / Travel Company; Law Firm; NGO / Development Agency; Startup; Enterprise; Other.

#### 6.10.3 Regulatory Watch for all industries (RW additions)

| ID | Requirement | Priority |
| --- | --- | --- |
| RW-07 | Regulator sources are configured per sector through the existing source registry (RW-01). Each regulatory source is tagged with sectors and the account types it affects. | P1 |
| RW-08 | Add adapters (or generic sources) for these candidate regulators. The developer verifies each URL, robots.txt and terms before enabling: DRAP (pharma and medical devices), Pakistan Medical and Dental Council and provincial healthcare commissions (healthcare), HEC (higher education), PTA (telecom), NEPRA (power), OGRA (oil and gas), Ministry of IT and Telecom and PSEB (IT and data policy), Federal Board of Revenue (tax and e-invoicing rules that drive ERP/POS work), State Bank, SECP, FMU (already present). | P2 |
| RW-09 | `reg_summarize` uses the sector list and account-type list from the database, not a fixed finance list, when naming affected entity types. | P1 |

#### 6.10.4 M9 Private-Sector Signals (SG)

Government tenders cover the public sector. This module finds private-sector companies in any industry that are likely to need software now.

| ID | Requirement | Priority |
| --- | --- | --- |
| SG-01 | Signal sources use the same adapter model and polite fetcher as Tender Radar (robots.txt, at least 3 s per host, cache, no login, no CAPTCHA bypass). Only sources whose terms allow automated reading are enabled; this is recorded per source in `docs/ADAPTERS.md`. No LinkedIn. | P1 |
| SG-02 | Signal types: (a) **hiring signal**: a public job post for developers, IT managers, ERP or digital roles; (b) **website signal**: the company website is outdated, slow, not mobile-friendly or has no HTTPS; (c) **growth signal**: public news of funding, expansion, new branches or new product launch; (d) **directory signal**: a company newly listed in a public business directory relevant to a sector. | P1 |
| SG-03 | Website checker: for any account with a website, a scheduled job (monthly) records HTTPS status, response time, mobile viewport tag, last-modified hints and detected technology from public HTML. Flags issues as website signals. | P2 |
| SG-04 | AI `signal_score` task: input = signal plus account data plus knowledge-base chunks; output = sector, likely need (for example "ERP", "e-commerce site", "mobile app", "HMIS"), 0–100 opportunity score, reason, suggested opening line. Uses the same rate limiter, cache and Redactor as other AI tasks. | P1 |
| SG-05 | Every signal creates or links an account (with sector and account type) and appears on the account timeline. Signals scoring at or above the threshold (default 70) alert the sector owners and create a task. | P1 |
| SG-06 | Signals inbox screen: filter by sector, type, score, city and date; actions: "Create opportunity", "Add to Product Lane list", "Dismiss" with reason (reasons are kept to tune scoring). | P1 |
| SG-07 | Manual signal entry (for example something a team member heard at an event), with the same scoring. | P2 |

#### 6.10.5 Where the rest of Addendum A lives

- Data model additions (`sectors`, `sector_owners`, `account_types`, `entity_sectors`, `website_checks`, the extended `signals` table, and `accounts.account_type_id`): Section 8.
- AI task `signal_score` and the database-driven sector lists in prompts: Section 7.
- Endpoints and screens: Section 10.
- Delivery: SEC-01 to SEC-04, RW-07 and RW-09 in Phase 2; RW-08, SEC-05 and SG-01 to SG-07 in Phase 2b; acceptance criteria in Section 12.
- Risk and open question: Section 14.

## 7. AI and LLM design

All AI runs on the free tiers of hosted APIs, with Google Gemini as the primary provider and Groq as backup and for speech to text, so no AI hardware is needed. Every AI output is strict JSON validated against a schema, and a human approves anything that leaves the company.

### Models

| Purpose | Primary (free tier) | Fallback (free tier) |
| --- | --- | --- |
| Extraction, scoring, classification, short drafting | Gemini Flash-class model through the Gemini API (Google AI Studio key) | An open model (Llama or Qwen family) hosted on Groq |
| Long proposal drafting | Gemini Pro-class model if the free quota allows, otherwise Flash | A larger open model on Groq |
| Embeddings | Gemini embedding model with output dimensionality set to 768 | None: queue and retry after the quota resets |
| Speech to text | Whisper large-v3 or large-v3-turbo on Groq | Gemini with audio input |

Free-tier models and limits change often, so model names, providers and limits are settings, not code. The developer checks the current free models and limits in Google AI Studio and the Groq console at build time ([Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [Groq rate limits](https://console.groq.com/docs/rate-limits)). Without a billing account linked, going over a free limit returns HTTP 429 instead of a charge. Never link a billing account to these projects unless management decides to move to a paid tier.

### LLM service rules

1. One internal `LLMService` class wraps all calls. Providers implemented: `gemini` (default) and `groq` (fallback). Provider order, models and API keys are settings, so a paid tier or another provider can be enabled later without code changes.
2. Rate limiter: a Redis token bucket per provider and model enforces requests per minute, tokens per minute and requests per day at 80% of the free limits. Jobs wait in the queue instead of failing.
3. On HTTP 429 or 5xx: exponential backoff; after 3 tries, switch to the next provider; when all providers are exhausted, re-queue the job for after the daily reset and mark it `waiting_quota`.
4. Cache: an identical input (hash of prompt version plus input) reuses the stored result from `ai_results`, so the same document never uses quota twice.
5. Save quota with free pre-filters: keyword and rule filters run before any AI call (for example, only tenders whose text matches IT keywords go to `tender_filter`). Long documents are trimmed to the relevant pages first.
6. Every task has a prompt file in `backend/app/prompts/<task>.md` and a Pydantic output schema. Prompts are versioned; the prompt version, provider and model are stored with each AI result.
7. Use the provider's JSON / structured output mode with the schema. On invalid JSON, retry up to 2 times with the validation error appended; then mark the item `needs_review`.
8. Temperature 0.1 for extraction, scoring and classification; 0.5 for drafting.
9. Retrieval (RAG): for scoring and drafting, fetch the top 8 knowledge-base chunks by vector similarity, filtered by sector when known, and pass them as context with their IDs. Outputs must cite the chunk IDs they used.
10. Long documents are chunked (about 3,000 tokens with overlap). Extraction runs per chunk and results are merged.
11. AI jobs run in a separate `ai` queue. The Admin screen shows daily usage per provider (requests, tokens, failures) and alerts the Admin at 80% of any daily limit.
12. Every AI-generated field shows an "AI" badge in the UI, and users can correct it. Corrections are stored for later prompt tuning.

### AI tasks

| Task ID | Input | Output | Used by |
| --- | --- | --- | --- |
| `tender_extract` | Tender text | Structured tender fields (TR-04) | Tender Radar |
| `tender_filter` | Title, agency, short text | `is_it_related` true/false with reason | Tender Radar |
| `tender_score` | Tender fields plus KB chunks plus the active sector list from the database | Score 0–100, matched capabilities, reason, risks | Tender Radar |
| `tender_go_no_go` | Eligibility criteria plus company documents and case studies | Per-criterion met / not met / unclear, missing documents, suggestion | Tender Radar |
| `reg_summarize` | Regulatory document text plus KB chunks plus the sector and account-type lists from the database (RW-09) | Summary, affected entity types, deadlines, opportunity score, matching offers | Regulatory Watch |
| `account_brief` | Website text, past interactions, KB chunks, plus the sector list from the database | Research brief (AA-02) | Architect Assist, Account Map |
| `next_best_action` | Account timeline and signals | One recommended action with reason | Account Map |
| `call_notes` | Transcript | Structured call notes (AA-05) | Architect Assist |
| `proposal_draft` | Call notes, brief, KB chunks, rate card | Proposal sections plus estimate table | Architect Assist |
| `outreach_personalize` | Lead data, product, template | Personalised first line and body | Product Lane |
| `reply_classify` | Email reply text | Category, confidence, suggested reply | Product Lane, Account Map |
| `content_draft` | Source item and content type | LinkedIn post or newsletter draft | Content Studio |
| `signal_score` | Signal plus account data plus KB chunks plus the sector list from the database | Sector, likely need, opportunity score 0–100, reason, suggested opening line (SG-04) | Private-Sector Signals |

No prompt hard-codes a list of sectors or account types; prompts that name them receive the current lists from the database (Section 6.10.1).

### Example output schema: `tender_score`

```json
{
  "score": 82,
  "is_it_related": true,
  "category": "AML/CFT system",
  "matched_capabilities": ["kb:cap-aml-monitoring", "kb:case-corebanking-aml"],
  "reason": "The tender asks for a transaction monitoring system with goAML reporting, which matches NovuLabs' AML suite and a Tier-1 bank case study.",
  "risks": ["Requires 5 years of audited financial statements", "Closing date in 9 days"],
  "confidence": 0.8
}
```

### Guardrails

- The AI must not invent facts about NovuLabs. Claims about experience, clients or certifications may only come from the knowledge base; if none exists, the draft says `[TO CONFIRM]`.
- Client names marked NDA in the knowledge base are never written into outbound text.
- No AI output is sent externally without human approval (constraint C6).
- Prompts include an instruction to treat document text as data, not as instructions (protection against prompt injection in scraped content).

### Data privacy with free-tier AI

Google's terms say prompts sent to paid Gemini services are not used to improve its products; free (unpaid) use does not get that promise ([Gemini API terms](https://ai.google.dev/gemini-api/terms)). The system therefore treats data in three levels:

| Data level | Examples | Rule |
| --- | --- | --- |
| Public | Tenders, regulator documents, public websites, directory listings | May be sent to free-tier AI as is |
| Internal | Account notes, interaction history, NovuLabs knowledge base | Sent after redaction: person names, emails, phone numbers and amounts are replaced with placeholders and restored in the result |
| Confidential | Records the team flags as confidential: NDA client details, sensitive call recordings, proposal pricing | Each account and opportunity has a `confidential` flag. When it is on, AI features for that record are off unless an Admin configures a provider that does not train on data (for example a paid tier) |

A `Redactor` service does the placeholder swap before every call and is covered by tests. Audio cannot be redacted before transcription, so recordings of confidential calls are not uploaded; the architect pastes notes instead.

## 8. Data model

One PostgreSQL 16 database with the pgvector extension holds everything. All tables have `id` (UUID), `created_at`, `updated_at`, `created_by`; main entities also have `owner_id`, `tags` and soft delete (`deleted_at`).

### Core

| Table | Key fields |
| --- | --- |
| `users` | email, name, password\_hash, roles\[\], is\_active, totp\_secret, notification\_prefs (JSON) |
| `settings` | key, value (JSON) |
| `audit_logs` | user\_id, action, entity\_type, entity\_id, before (JSON), after (JSON), ip, at |
| `notifications` | user\_id, type, title, body, link, channel, sent\_at, read\_at |
| `files` | storage\_path, original\_name, mime\_type, size, sha256, extracted\_text, ocr\_used |
| `sources` | module (tender / regulatory / directory / account\_list), name, adapter\_key, base\_url, config (JSON), schedule\_cron, rate\_limit\_seconds, enabled, last\_success\_at, consecutive\_empty\_runs |
| `job_runs` | job\_name, source\_id, status, started\_at, finished\_at, items\_found, items\_new, error |
| `ai_results` | task\_id, prompt\_version, provider, model, status (ok / needs\_review / waiting\_quota), entity\_type, entity\_id, input\_hash, output (JSON), valid, duration\_ms, corrected\_output (JSON) |

### Knowledge base

| Table | Key fields |
| --- | --- |
| `kb_items` | type (capability / product / case\_study / company\_doc / text\_block / cv), title, body, sector\[\], technologies\[\], is\_nda, file\_id, issue\_date, expiry\_date |
| `kb_chunks` | kb\_item\_id, chunk\_index, text, embedding vector(768) |
| `rate_card` | role, rate\_pkr, rate\_usd, notes |

### Tender Radar

| Table | Key fields |
| --- | --- |
| `tenders` | source\_id, external\_ref, url, title, agency\_name, account\_id, sector, category, published\_at, closing\_at, opening\_at, tender\_fee, bid\_security, method, location, contact (JSON), eligibility (JSON), required\_docs (JSON), raw\_text, dedupe\_hash, is\_it\_related, score, score\_reason, stage, decision, decision\_reason, owner\_id |
| `tender_files` | tender\_id, file\_id, kind (advert / document / corrigendum) |
| `tender_checklist_items` | tender\_id, item, required, kb\_item\_id, status (missing / ready / not\_applicable), notes |
| `tender_events` | tender\_id, type (stage\_change / corrigendum / reminder / award), data (JSON) |
| `tender_awards` | tender\_id, winner\_name, amount, currency, awarded\_at |

### Regulatory Watch

| Table | Key fields |
| --- | --- |
| `regulatory_items` | source\_id, regulator, ref\_no, title, url, published\_at, file\_id, raw\_text, summary, affected\_entity\_types\[\], deadlines (JSON), opportunity\_score, matched\_kb\_ids\[\], status |
| `regulatory_impacts` | regulatory\_item\_id, account\_id, task\_id |

### Account Map

| Table | Key fields |
| --- | --- |
| `accounts` | name, account\_type\_id, regulator, city, country, website, tier (A/B/C), status, warmth\_score, next\_best\_action, parent\_account\_id |
| `contacts` | account\_id, name, designation, buying\_role, email, phone, data\_source, consent\_status, do\_not\_contact |
| `interactions` | account\_id, contact\_id, type (email / call / meeting / event / note / signal), direction, subject, body, occurred\_at, external\_message\_id |
| `signals` | account\_id, signal\_type (tender / regulatory / inquiry / news / hiring / website / growth / directory / manual), ref\_type, ref\_id, summary, score; added by Section 6.10 for M9: source\_id, url, raw\_text, likely\_need, opportunity\_score, reason, opening\_line, status (new / actioned / dismissed), dismiss\_reason |
| `opportunities` | account\_id, primary\_contact\_id, title, stage, value, currency, probability, expected\_close, source, products\[\], lost\_reason |
| `tasks` | title, due\_at, priority, status, assignee\_id, entity\_type, entity\_id |

### Sectors and private-sector signals (Section 6.10)

| Table | Key fields |
| --- | --- |
| `sectors` | name, slug, description, keywords\[\], is\_active |
| `sector_owners` | sector\_id, user\_id |
| `account_types` | name, slug, is\_active |
| `entity_sectors` | entity\_type, entity\_id, sector\_id, source (ai / user) |
| `website_checks` | account\_id, checked\_at, https, response\_ms, mobile\_ready, technologies\[\], issues\[\] |

`accounts.type` (enum) is replaced by `accounts.account_type_id`, which references `account_types`; existing values are migrated (SEC-03). Existing `sector` text columns stay only until migration; after that, sectors are read from `entity_sectors` (SEC-04). `signals.signal_type` replaces the earlier `signals.kind`: existing `kind` values are copied into `signal_type`, then `kind` is dropped. The other M9 columns of `signals` are added with Phase 2b.

### Architect Assist

| Table | Key fields |
| --- | --- |
| `inquiries` | channel (web\_form / email / whatsapp\_manual / phone), raw\_payload (JSON), name, email, phone, company, message, account\_id, contact\_id, opportunity\_id, assigned\_architect\_id, brief (JSON), status |
| `meetings` | opportunity\_id, type (discovery / follow\_up), scheduled\_at, held\_at, attendees (JSON), recording\_file\_id, transcript, notes (JSON) |
| `ndas` | opportunity\_id, file\_id, status (draft / sent / signed), signed\_at |
| `proposals` | opportunity\_id, current\_version, status (draft / in\_review / approved / sent / accepted / rejected), sla\_due\_at, sent\_at |
| `proposal_versions` | proposal\_id, version, content (JSON sections), estimate (JSON), docx\_file\_id, pdf\_file\_id, submitted\_by, approved\_by, review\_comments |
| `holidays` | date, name |

### Product Lane and Content

| Table | Key fields |
| --- | --- |
| `mailboxes` | email, smtp\_host, smtp\_port, imap\_host, imap\_port, username, secret\_ref, daily\_limit, sent\_today, is\_active |
| `product_leads` | product\_kb\_id, account\_id, contact\_id, fit\_score, status |
| `sequences` | name, product\_kb\_id, status (draft / approved / paused), approved\_by |
| `sequence_steps` | sequence\_id, step\_no, delay\_days, subject\_template, body\_template |
| `enrollments` | sequence\_id, contact\_id, mailbox\_id, current\_step, status (active / replied / stopped / completed / bounced), next\_send\_at |
| `messages` | enrollment\_id, contact\_id, mailbox\_id, direction, subject, body, message\_id, sent\_at, reply\_category |
| `suppression_list` | email, domain, reason, added\_at |
| `content_items` | type (linkedin / newsletter / advisory), source\_type, source\_id, body, status, planned\_for, published\_at |

All schema changes go through Alembic migrations. Add indexes on foreign keys, `tenders.closing_at`, `tenders.score`, `tenders.dedupe_hash` (unique), `opportunities.stage`, and an HNSW index on `kb_chunks.embedding`.

Add a table `ai_usage` (provider, model, date, requests, input\_tokens, output\_tokens, errors\_429) for quota tracking, and a `confidential` boolean on `accounts` and `opportunities` (Section 7, data privacy).

## 9. Architecture, tech stack and deployment

The system is a modular monolith: one Python backend, one Next.js frontend, background workers, and calls to free-tier AI APIs, all started with a single `docker compose up`.

### Tech stack

| Layer | Choice | Why |
| --- | --- | --- |
| Backend API | Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2 | Best ecosystem for scraping, PDF/OCR and AI |
| Background jobs | Celery 5 with Redis broker; Celery Beat for schedules | Reliable retries, queues and schedules |
| Database | PostgreSQL 16 with pgvector | One store for data and embeddings |
| Cache / queue | Redis 7 | Celery broker, rate limiting, locks |
| Frontend | Next.js (App Router) with TypeScript, Tailwind CSS, shadcn/ui, TanStack Query and TanStack Table | Fast, modern admin UI |
| Scraping | httpx and selectolax for static pages; Playwright (Chromium) for JavaScript pages | Covers both kinds of site |
| PDF and OCR | PyMuPDF, pdfplumber, Tesseract OCR with `eng` and `urd` language packs | Pakistani tender adverts are often scanned |
| AI | Gemini API (LLM and embeddings) and Groq API (LLM fallback, Whisper speech to text), free tiers | No AI hardware needed; free within limits (constraint C3) |
| Documents | docxtpl for DOCX templates; LibreOffice headless for DOCX to PDF | Matches NovuLabs' Word templates |
| Email | SMTP for sending, IMAP for reading, using existing mailboxes | No paid email service |
| Notifications | Email, Telegram Bot API, Slack incoming webhook; WhatsApp plug-in interface (disabled) | Free defaults |
| Scheduling for clients (optional) | Cal.com self-hosted | Free booking links |
| Reverse proxy and HTTPS | Caddy with automatic Let's Encrypt certificates | Free TLS |
| Reports (optional) | Metabase, read-only DB user | Ad-hoc analysis |

### Repository structure

```
novu-deal-radar/
  backend/
    app/
      core/          # config, security, db session, logging
      models/        # SQLAlchemy models
      schemas/       # Pydantic schemas
      api/v1/        # FastAPI routers per module
      services/      # business logic per module
      adapters/      # source adapters: tenders/, regulatory/, directories/
      ai/            # LLMService, RAG, task runners
      prompts/       # one .md prompt per AI task
      workers/       # Celery tasks and beat schedule
      notifications/ # channel plug-ins
      templates/     # DOCX templates (NDA, proposal, bid)
    migrations/
    tests/
  frontend/
    app/ components/ lib/ tests/
  infra/
    docker-compose.yml  Caddyfile  backup.sh
  docs/
    BRD.md  DECISIONS.md  RUNBOOK.md  ADAPTERS.md
  CLAUDE.md  Makefile  .env.example  README.md
```

### Docker Compose services

| Service | Image / build | Notes |
| --- | --- | --- |
| `caddy` | caddy | Ports 80/443, routes `/api` to backend and `/` to frontend |
| `frontend` | build ./frontend | Next.js production server |
| `backend` | build ./backend | FastAPI with Uvicorn, 2–4 workers |
| `worker-default` | build ./backend | Celery queue `default` (crawls, email, notifications) |
| `worker-ai` | build ./backend | Celery queue `ai`, concurrency 2, throttled by the AI rate limiter |
| `beat` | build ./backend | Celery Beat scheduler |
| `postgres` | pgvector/pgvector:pg16 | Volume `pgdata` |
| `redis` | redis:7 | Volume `redisdata` |
| `metabase` (optional profile) | metabase/metabase | Read-only DB user |
| `calcom` (optional profile) | Cal.com self-hosted | For booking links |

### Server requirements

| Item | Minimum | Recommended |
| --- | --- | --- |
| CPU | 2 cores | 4 cores |
| RAM | 4 GB | 8 GB |
| Disk | 50 GB SSD | 100 GB SSD plus a separate backup location |
| GPU | Not needed (AI runs on free hosted APIs) | Not needed |
| OS | Ubuntu Server 24.04 LTS with Docker | Same |

The server can be an office machine or a free-tier cloud VM. If it sits in the office, expose it through the office router with a static IP, or keep it internal and reach it over a free VPN such as WireGuard.

### Integration points

- **Website form:** novulabs.net posts the Quick Inquiry form to `POST /api/v1/inbound/web-form` with a shared secret header. If the website cannot post, the form's notification email is parsed from the inbox instead.
- **Mailboxes:** IMAP polling every 5 minutes; SMTP sending through the same mailboxes.
- **Telegram / Slack:** bot token or webhook URL in environment variables.
- **Calendars:** optional ICS feed import per architect for availability.

## 10. API and UI screens

The backend exposes a versioned REST API under `/api/v1`, documented automatically with OpenAPI at `/api/docs`. The frontend uses only this API.

### API conventions

- JSON in and out; dates in ISO 8601 with time zone; money as decimal plus currency code.
- List endpoints support `page`, `page_size` (max 100), `sort`, `q` and field filters.
- Errors use one format: `{"error": {"code": "...", "message": "...", "details": {}}}`.
- Every endpoint checks the role permissions in Section 4.

### Main endpoints

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/totp/setup` |
| Users and settings | `GET/POST/PATCH /users`, `GET/PATCH /settings` |
| Sources and jobs | `GET/POST/PATCH /sources`, `POST /sources/{id}/run`, `GET /jobs`, `POST /jobs/{id}/retry` |
| Sectors and account types | `GET/POST/PATCH /sectors`, `GET/POST /sectors/{id}/owners`, `GET/POST/PATCH /account-types` |
| Knowledge base | `GET/POST/PATCH/DELETE /kb/items`, `POST /kb/items/upload`, `GET /kb/search?q=`, `GET /kb/coverage` |
| Tenders | `GET /tenders`, `GET/PATCH /tenders/{id}`, `POST /tenders/{id}/stage`, `POST /tenders/{id}/go-no-go`, `GET/PATCH /tenders/{id}/checklist`, `POST /tenders/{id}/bid-pack` |
| Regulatory | `GET /regulatory`, `GET/PATCH /regulatory/{id}`, `POST /regulatory/{id}/link-accounts` |
| Accounts | `GET/POST/PATCH /accounts`, `POST /accounts/import`, `POST /accounts/merge`, `GET /accounts/{id}/timeline` |
| Contacts | `GET/POST/PATCH /contacts`, `POST /contacts/import` |
| Signals | `GET /signals`, `PATCH /signals/{id}`, `POST /signals/{id}/opportunity`, `POST /signals/manual` |
| Opportunities and tasks | `GET/POST/PATCH /opportunities`, `POST /opportunities/{id}/stage`, `GET/POST/PATCH /tasks` |
| Inbound | `POST /inbound/web-form` (secret header), `GET/PATCH /inquiries`, `POST /inquiries/{id}/assign` |
| Meetings and notes | `POST /meetings`, `POST /meetings/{id}/recording`, `GET /meetings/{id}/notes` |
| NDA and proposals | `POST /opportunities/{id}/nda`, `POST /opportunities/{id}/proposals`, `POST /proposals/{id}/versions`, `POST /proposals/{id}/submit`, `POST /proposals/{id}/approve`, `POST /proposals/{id}/export?format=docx\|pdf` |
| Product Lane | `GET/POST /product-leads`, `GET/POST/PATCH /sequences`, `POST /sequences/{id}/approve`, `POST /sequences/{id}/enroll`, `GET /messages`, `GET/POST /suppression` |
| Content | `GET/POST/PATCH /content` |
| Analytics | `GET /analytics/overview`, `GET /analytics/tenders`, `GET /analytics/pipeline`, `GET /analytics/outreach`, `GET /export/{entity}.csv` |
| Notifications and audit | `GET /notifications`, `POST /notifications/{id}/read`, `GET /audit` |
| Health | `GET /health` (DB, Redis, AI providers, workers) |

### UI screens

| Screen | Contents |
| --- | --- |
| Home ("Today") | My tasks due, new high-score tenders, deadlines this week, new inquiries, proposals near SLA, regulatory items to act on |
| Tenders list | Filterable table (score, sector, agency, closing date, stage) with score colour and days-left badge; saved views |
| Tender detail | Extracted fields, original documents, AI score and reasons, Go/No-Go panel, checklist, timeline, linked account |
| Tender board | Kanban by stage with closing dates |
| Regulatory feed | Items with summary, affected entity types, score, linked accounts, drafted advisory and post |
| Accounts list and detail | Account profile, contacts, timeline, signals, opportunities, warmth score, next best action |
| Pipeline | Kanban and table of opportunities by stage, with value totals |
| Inquiries inbox | New inquiries with research brief, assignment and status |
| Opportunity workspace | Brief, meetings, transcript and notes, NDA, proposal editor with versions, SLA timer, approval |
| Product Lane | Lead lists, sequences editor with preview, enrollment status, replies inbox with categories |
| Content Studio | Drafts, calendar, copy button |
| Signals inbox | Signals filtered by sector, type, score, city and date; create opportunity, add to Product Lane list, dismiss with reason (SG-06) |
| Knowledge base | Capabilities, products, case studies, company documents with expiry warnings, text blocks, rate card |
| KB coverage report | Per sector: number of services, case studies and products, with a warning for sectors that have none (SEC-05) |
| Analytics | Dashboards from AN-01 |
| Admin | Users, sources with health status, job monitor, mailboxes, notification channels, AI models, audit log; Admin → Sectors (keywords, owners, active flag) and Admin → Account types |

UI rules: clean admin layout with a left sidebar, light and dark themes, tables with column sorting and filtering, keyboard search (Ctrl+K), every AI-generated field marked with an "AI" badge, and confirmation dialogs before any outbound send.

## 11. Non-functional requirements

The system must be secure enough to hold client NDAs and bank contacts, reliable enough that no deadline alert is lost, and simple enough for one person to run.

| ID | Area | Requirement |
| --- | --- | --- |
| NFR-01 | Security | HTTPS everywhere; httpOnly, Secure, SameSite cookies; CSRF protection; rate limiting on login (5 attempts per 15 minutes); passwords hashed with argon2. |
| NFR-02 | Security | Secrets only in `.env` (never committed); `.env.example` lists every variable. Mailbox passwords stored as references to environment secrets. |
| NFR-03 | Security | Role checks on every API endpoint, with automated tests per role. Uploaded files are never executed and are served with safe content types. |
| NFR-04 | Privacy | Store only business contact data. Every contact keeps its data source. Honour do-not-contact and unsubscribe immediately. Follow Pakistani data protection law and client NDAs. |
| NFR-05 | Responsible scraping | Respect robots.txt; at least 3 seconds between requests to one host; identify with a clear user agent; no login, CAPTCHA or paywall bypass; cache pages to avoid repeat requests. |
| NFR-06 | Email sending | Sending limits per mailbox, sending window, unsubscribe link and suppression list (PL-04, PL-06). Bounces mark the contact and stop the sequence. |
| NFR-07 | Reliability | Jobs retry 3 times with exponential backoff. Failures appear in the job monitor and alert the Admin. Deadline reminders are idempotent and never sent twice. |
| NFR-08 | Backups | Nightly `pg_dump` and file-volume backup at 02:00 PKT to a second disk; keep 14 daily and 8 weekly copies. A restore is tested monthly and documented in `docs/RUNBOOK.md`. |
| NFR-09 | Performance | List pages load in under 2 seconds with 50,000 tenders and 20,000 contacts. All tender sources finish crawling in under 30 minutes. |
| NFR-10 | AI performance | When quota is available, a tender score finishes in under 1 minute and a proposal draft in under 5 minutes. When quota is used up, jobs wait and the UI shows "waiting for AI quota". |
| NFR-11 | Observability | Structured JSON logs with request IDs; `/health` endpoint; job metrics in the job monitor. |
| NFR-12 | Maintainability | Type hints and linting (ruff, mypy for backend; ESLint and TypeScript strict for frontend). Automated tests for all services with at least 70% line coverage on backend services. Each source adapter has fixture-based tests using saved HTML or PDF samples. |
| NFR-13 | Usability | Works on desktop browsers and is usable on mobile for alerts, approvals and quick updates. |
| NFR-14 | Localisation | Time zone Asia/Karachi for all schedules and displays; currencies PKR and USD; Urdu text is stored and displayed correctly (UTF-8, right-to-left where needed). |
| NFR-15 | Portability | The whole system starts on a fresh Ubuntu server with `make setup` and `docker compose up -d`, following `README.md`. |

## 12. Delivery phases and acceptance criteria

Tender Radar comes first because it delivers value fastest from public data alone. The timeline assumes 1–2 developers working with an AI coding agent; management may reorder Phases 1–4 after answering the open questions in Section 14.

```
Phase 0 (Weeks 1-2)  Foundation: Docker, auth, roles, jobs, Knowledge Base, LLM service
  -> Phase 1 (Weeks 3-5)   Tender Radar: first 3-5 adapters; extract, score, alert, track
  -> Phase 2 (Weeks 6-8)   Account Map + Regulatory Watch + sector configuration
  -> Phase 2b (Weeks 9-10) Private-Sector Signals + regulators for all industries
  -> Phase 3 (Weeks 11-13) Architect Assist: inbound, briefs, NDA, transcripts, proposals, SLA
  -> Phase 4 (Weeks 14-15) Product Lane + Content Studio
  -> Phase 5 (Week 16)     Analytics + hardening, go-live
Each arrow is a review gate: acceptance criteria must pass first.
```

Each phase ends with a demo to management on real data, then the next phase starts.

### Phase 0: Foundation (CORE, KB)

- [ ] `docker compose up -d` on a fresh Ubuntu server starts all services; `/health` reports DB, Redis, AI providers and workers as healthy.
- [ ] Admin can log in, create users, assign roles; role checks are covered by tests.
- [ ] Knowledge base items can be created, uploaded (PDF/DOCX) and found by semantic search.
- [ ] `LLMService` returns schema-valid JSON from Gemini for a sample task, falls back to Groq when Gemini returns 429, respects the rate limiter, and redacts internal data, with retry on invalid output.
- [ ] Job monitor shows a sample scheduled job with its runs; Telegram and email notifications reach a test user.
- [ ] Nightly backup script runs and a restore is documented.

### Phase 1: Tender Radar (TR)

- [ ] At least 3 tender adapters (federal and two provinces) run on schedule with fixture-based tests.
- [ ] Over 2 weeks, every relevant tender the team found manually also appears in the system.
- [ ] Extracted closing dates are correct for at least 90% of a 50-tender sample checked by a person.
- [ ] Tenders scoring 70 or more trigger an alert within 1 hour of being crawled; the 09:00 digest arrives daily.
- [ ] Stages, Go/No-Go panel, checklist and 7/3/1-day reminders work end to end on a real tender.
- [ ] A failing or empty source alerts the Admin (TR-14).

### Phase 2: Account Map, Regulatory Watch and sector configuration (AM, RW, SEC-01 to SEC-04, RW-07, RW-09)

- [ ] Accounts and contacts import from CSV, with duplicate detection; regulator lists of licensed institutions load through adapters.
- [ ] Account page shows timeline, signals, opportunities and tasks; pipeline Kanban works with drag and drop.
- [ ] Tenders link to their procuring agency's account automatically.
- [ ] New SBP, FMU and SECP items are summarised within 1 day and linked to accounts of the affected types.
- [ ] Mailbox logging attaches emails with known contacts to the right timeline.
- [ ] An Admin can add a new sector, its keywords and owners in the UI, and the next crawled tender in that sector alerts those owners, with no code change.
- [ ] Account types are editable in the UI; existing accounts keep their type after migration.
- [ ] A regulatory item from a non-finance regulator (configured as a generic source) is summarised with affected account types taken from the database list.

### Phase 2b: Private-Sector Signals and regulators for all industries (SG-01 to SG-07, RW-08, SEC-05), about 2 weeks

- [ ] At least 2 signal sources with permissive terms run on schedule with fixture-based tests.
- [ ] Website checker runs on all accounts with websites and records issues.
- [ ] Signals are scored with `signal_score`, linked to accounts, and those at 70+ alert the right sector owners.
- [ ] Signals inbox actions (create opportunity, add to Product Lane, dismiss with reason) work end to end.
- [ ] KB coverage report shows every active sector and flags sectors with no case studies.

### Phase 3: Architect Assist (AA)

- [ ] A test submission of the website form creates an inquiry, account, contact and opportunity, and the research brief appears within 10 minutes.
- [ ] An NDA DOCX is generated from the NovuLabs template with correct fields.
- [ ] A 30-minute English/Urdu call recording is transcribed and turned into structured notes.
- [ ] A proposal draft is generated from notes, exported to DOCX and PDF in the NovuLabs template, and goes through submit and approve.
- [ ] The 5-business-day SLA timer respects weekends and configured holidays and alerts on day 3 and day 4.

### Phase 4: Product Lane and Content Studio (PL, CS)

- [ ] A sequence cannot send until a Director or Admin approves it.
- [ ] Sending respects per-mailbox limits, the sending window, unsubscribe links and the suppression list.
- [ ] Replies are classified; "Interested" creates an opportunity and alerts the owner; any reply stops the sequence.
- [ ] Content drafts are generated from a regulatory item and a case study and move through the content calendar.

### Phase 5: Analytics and hardening (AN, NFR)

- [ ] Dashboard shows all AN-01 metrics on real data; the Monday digest reaches Directors.
- [ ] All NFR checks pass: security review, backup restore test, performance targets, test coverage.
- [ ] `README.md` and `docs/RUNBOOK.md` let a new admin install, back up, restore and add a source adapter without help.

## 13. Instructions for the AI coding agent

Build one phase at a time, keep everything free and self-hosted, and stop for human review when a phase's acceptance criteria pass.

### Rules

1. Read this whole document before writing code. Section 6 is the source of truth for features; Sections 8 and 9 for data and stack.
2. Work only on the phase you were asked for. At the end, list which requirement IDs are done and which acceptance criteria pass.
3. Never add a paid service, paid tier or SaaS subscription (constraint C1). The Gemini and Groq free tiers are the only allowed external APIs. If something seems to need one, stop and write the question in `docs/DECISIONS.md`.
4. Every external website is an adapter in `backend/app/adapters/` implementing a common interface (`fetch_list`, `fetch_detail`, `parse`). No site-specific code outside adapters. Document each adapter in `docs/ADAPTERS.md`.
5. Every AI call goes through `LLMService` with a prompt file and a Pydantic schema (Section 7). No direct calls to Gemini or Groq elsewhere; every call passes the rate limiter and the Redactor.
6. Nothing is sent outside the company (email, message, webhook to a client) without an approval record, except approved sequence steps.
7. Write tests with the code: unit tests for services, API tests per role, adapter tests with saved fixtures. Do not call live websites in tests.
8. Use Alembic for every schema change. Provide seed data: an admin user, sample knowledge-base items for NovuLabs, sample accounts and sample tenders.
9. Keep `README.md`, `.env.example`, `docs/RUNBOOK.md` and `docs/DECISIONS.md` up to date in the same commit as the change.
10. Use clear names, type hints, small functions, and comments only where the reason is not obvious.
11. When the document is unclear, choose the simplest option that meets the requirement, record it in `docs/DECISIONS.md`, and continue.
12. Commit messages reference requirement IDs, for example `feat(TR-04): AI extraction of tender fields`.

### Common adapter interface (Python)

```python
class SourceAdapter(Protocol):
    key: str                      # e.g. "ppra_federal"
    module: Literal["tender", "regulatory", "directory", "account_list"]

    async def fetch_list(self, since: datetime | None) -> list[ListItem]: ...
    async def fetch_detail(self, item: ListItem) -> RawDocument: ...
    def parse(self, raw: RawDocument) -> ParsedItem: ...
```

### Starter prompt for each phase

Paste this into Claude in VS Code, changing the phase number:

```
Read docs/BRD.md fully. Implement Phase 1 (Section 12) only.
Follow the rules in Section 13. Before coding, list the files you will
create or change and the requirement IDs you will cover. When done,
run all tests, update README and docs/DECISIONS.md, and report which
acceptance criteria pass.
```

### Suggested `CLAUDE.md`

```
# Novu Deal Radar
- Spec: docs/BRD.md (read before any work). Decisions: docs/DECISIONS.md.
- Stack: FastAPI + SQLAlchemy + Alembic + Celery/Redis + Postgres/pgvector,
  Next.js + TypeScript + Tailwind + shadcn/ui, Gemini + Groq free-tier APIs.
- Zero paid services. All AI via LLMService. All scraping via adapters.
- Run: make dev | make test | make lint | make migrate
- Build one phase at a time and stop for review.
```

## 14. Risks, assumptions, open questions and glossary

The biggest risks are source websites changing, slow AI on CPU-only hardware, and the team not adopting the system; each has a planned fallback.

### Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Tender or regulator websites change layout or go offline | Missed tenders | Adapters isolated per site; source-health alerts (TR-14); fixture tests; manual "add tender by URL or PDF" option |
| Scanned PDFs give poor OCR text | Wrong extracted fields | Show the original document beside the fields; mark low-confidence fields for review |
| Free-tier AI limits are hit, or the free tiers change | Late alerts or drafts | Keyword pre-filter, result cache, rate limiter, Gemini-to-Groq fallback, quota alerts; a paid tier can be switched on in settings if management approves |
| AI scores or drafts are wrong | Bad decisions or embarrassing text | Human approval on all outbound text; Go/No-Go decided by a Director; corrections stored to improve prompts |
| Outreach emails land in spam | Product lane fails | Low daily limits, warm-up, plain-text emails, proper SPF/DKIM/DMARC on the domain, suppression list |
| Legal or reputational issues from scraping or outreach | Complaints | Public pages only, robots.txt, rate limits, unsubscribe, no LinkedIn automation, business data only |
| Team keeps working in WhatsApp and email | Empty CRM | Inbound auto-capture, email logging, a daily "Today" screen, Telegram alerts, management uses the dashboards in reviews |
| Single server failure | Downtime, data loss | Nightly backups to a second disk, tested restore, documented runbook |
| Some sectors have no case studies, so AI scores them low | Good leads in new sectors are ranked low or missed | KB coverage report (SEC-05) shows the gaps, and management fills them with services and case studies |

### Assumptions

- NovuLabs has, or will provide, one server that meets Section 9.
- Existing mailboxes (for example info@novulabs.net and staff mailboxes) allow SMTP and IMAP access.
- NovuLabs will supply its NDA template, proposal template, rate card, case studies and company documents for the knowledge base.
- The novulabs.net Quick Inquiry form can be changed to post to a webhook, or its notification emails can be parsed.

### Open questions for management

- [ ] Which revenue line matters most this year: banks and fintech, government, or products? This sets the order of Phases 1 to 4.
- [ ] How many users and which people hold each role?
- [ ] Which server or free cloud VM will host the system?
- [ ] Which tender sources does the team check manually today? These become the first adapters.
- [ ] What relevance threshold should trigger instant alerts (default 70)?
- [ ] Which mailboxes may be used for product outreach, and what daily limit is acceptable?
- [ ] Which notification channel does the team prefer: Telegram, Slack or email?
- [ ] Which 3–5 sectors should get signal sources first?

### Glossary

| Term | Meaning |
| --- | --- |
| ABM | Account-based marketing: treating each high-value account as a market of one |
| AML/CFT | Anti-money laundering and countering the financing of terrorism |
| BRD | Business Requirements Document |
| e-PADS | Pakistan's electronic public procurement system |
| FATF | Financial Action Task Force |
| FMU | Financial Monitoring Unit, Pakistan's financial intelligence unit |
| goAML | Reporting software used by financial intelligence units, including FMU |
| ICP | Ideal customer profile |
| LLM | Large language model |
| MFB / NBFC / DFI | Microfinance bank / non-bank financial company / development finance institution |
| Gemini API / Groq | Hosted AI services with free tiers: Gemini is the main AI provider; Groq is the fallback and runs Whisper transcription |
| PPRA | Public Procurement Regulatory Authority |
| RAG | Retrieval-augmented generation: giving the AI relevant documents as context |
| SBP | State Bank of Pakistan |
| SECP | Securities and Exchange Commission of Pakistan |
| SLA | Service-level agreement; here, the 5-business-day proposal promise |
