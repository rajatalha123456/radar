# Addendum A — Multi-industry coverage

> Insert this section into `docs/BRD.md` as **Section 6.10** (after 6.9 M8 Analytics). Apply the "Changes to existing sections" list below to the rest of the BRD in the same commit. Requirement IDs here are new and stable.

NovuLabs sells software services to every industry, not only finance. The system must find, score and route opportunities for any sector, driven by configuration and the knowledge base rather than hard-coded finance rules.

## A.1 Principles

1. **No sector is hard-coded.** Sectors, account types, regulators and sector owners are data in settings or tables, editable by an Admin without code changes.
2. **The knowledge base decides fit.** AI scoring for any sector uses only the services and case studies stored in the knowledge base. A sector with no case studies scores lower, and the UI says why.
3. **Same pipeline for every sector.** Tenders, regulatory items, signals and inquiries all flow into the same Account Map, alerts and analytics.

## A.2 Sector configuration (SEC)

| ID | Requirement | Priority |
| --- | --- | --- |
| SEC-01 | A `sectors` table managed in Admin → Sectors: name, slug, description, keywords (for the free pre-filter), active flag. Seed list below. | P1 |
| SEC-02 | Each sector has one or more owners (users). Alerts for a sector go to its owners; if none, to all Directors and BD Executives. Replaces the `tender_radar.sector_owners` setting (migrate existing values). | P1 |
| SEC-03 | Account types are a managed list (`account_types` table), not an enum. Seed list below. Existing values are migrated. | P1 |
| SEC-04 | Every tender, regulatory item, signal, account, opportunity and knowledge-base item can be tagged with one or more sectors. AI extraction suggests the sector; users can correct it. | P1 |
| SEC-05 | Knowledge-base coverage report: per sector, number of services, case studies and products, with a warning for sectors that have none. | P2 |

**Seed sectors:** Banking and Fintech; Insurance; Capital Markets; Healthcare and Pharma; Education; Government and Public Sector; Telecom; Energy and Utilities; Manufacturing; Logistics and Transport; Retail and E-commerce; Real Estate and Construction; Agriculture and Food; Hospitality and Travel; Media; Legal and Professional Services; NGOs and Development; Other.

**Seed account types:** Bank; Microfinance Bank; DFI; Exchange Company; NBFC; Insurer; Broker; Government Department; Autonomous Body; Hospital; Clinic Chain; Pharma Company; University; School; School Chain; Telecom Operator; Utility; Manufacturer; Logistics Company; Retailer; E-commerce Brand; Real Estate Developer; Hotel / Travel Company; Law Firm; NGO / Development Agency; Startup; Enterprise; Other.

## A.3 Regulatory Watch for all industries (RW additions)

| ID | Requirement | Priority |
| --- | --- | --- |
| RW-07 | Regulator sources are configured per sector through the existing source registry (RW-01). Each regulatory source is tagged with sectors and the account types it affects. | P1 |
| RW-08 | Add adapters (or generic sources) for these candidate regulators. The developer verifies each URL, robots.txt and terms before enabling: DRAP (pharma and medical devices), Pakistan Medical and Dental Council and provincial healthcare commissions (healthcare), HEC (higher education), PTA (telecom), NEPRA (power), OGRA (oil and gas), Ministry of IT and Telecom and PSEB (IT and data policy), Federal Board of Revenue (tax and e-invoicing rules that drive ERP/POS work), State Bank, SECP, FMU (already present). | P2 |
| RW-09 | `reg_summarize` uses the sector list and account-type list from the database, not a fixed finance list, when naming affected entity types. | P1 |

## A.4 M9 Private-Sector Signals (SG)

Government tenders cover the public sector. This module finds private-sector companies in any industry that are likely to need software now.

| ID | Requirement | Priority |
| --- | --- | --- |
| SG-01 | Signal sources use the same adapter model and polite fetcher as Tender Radar (robots.txt, at least 3 s per host, cache, no login, no CAPTCHA bypass). Only sources whose terms allow automated reading are enabled; this is recorded per source in `docs/ADAPTERS.md`. No LinkedIn. | P1 |
| SG-02 | Signal types: (a) **hiring signal** — a public job post for developers, IT managers, ERP or digital roles; (b) **website signal** — the company website is outdated, slow, not mobile-friendly or has no HTTPS; (c) **growth signal** — public news of funding, expansion, new branches or new product launch; (d) **directory signal** — a company newly listed in a public business directory relevant to a sector. | P1 |
| SG-03 | Website checker: for any account with a website, a scheduled job (monthly) records HTTPS status, response time, mobile viewport tag, last-modified hints and detected technology from public HTML. Flags issues as website signals. | P2 |
| SG-04 | AI `signal_score` task: input = signal plus account data plus knowledge-base chunks; output = sector, likely need (for example "ERP", "e-commerce site", "mobile app", "HMIS"), 0–100 opportunity score, reason, suggested opening line. Uses the same rate limiter, cache and Redactor as other AI tasks. | P1 |
| SG-05 | Every signal creates or links an account (with sector and account type) and appears on the account timeline. Signals scoring at or above the threshold (default 70) alert the sector owners and create a task. | P1 |
| SG-06 | Signals inbox screen: filter by sector, type, score, city and date; actions: "Create opportunity", "Add to Product Lane list", "Dismiss" with reason (reasons are kept to tune scoring). | P1 |
| SG-07 | Manual signal entry (for example something a team member heard at an event), with the same scoring. | P2 |

## A.5 Data model additions

| Table | Key fields |
| --- | --- |
| `sectors` | name, slug, description, keywords[], is_active |
| `sector_owners` | sector_id, user_id |
| `account_types` | name, slug, is_active |
| `entity_sectors` | entity_type, entity_id, sector_id, source (ai / user) |
| `signals` (extend existing) | add: signal_type (hiring / website / growth / directory / manual / tender / regulatory / inquiry), source_id, url, raw_text, likely_need, opportunity_score, reason, opening_line, status (new / actioned / dismissed), dismiss_reason |
| `website_checks` | account_id, checked_at, https, response_ms, mobile_ready, technologies[], issues[] |

Replace `accounts.type` (enum) with `accounts.account_type_id`. Keep `sector` text columns only until migration, then use `entity_sectors`.

## A.6 Changes to existing sections

- **Section 2 (business context):** add one line: "NovuLabs serves all industries; the system is sector-neutral and driven by the knowledge base."
- **Section 3 (scope):** add "Private-sector signals (M9)" and "sector configuration" to In scope. Add KPI **G8**: "Opportunities created per sector per month — every active sector has at least one source of leads."
- **Section 5 (module map):** add row `M9 | Private-Sector Signals | Finds private companies in any industry that likely need software now`.
- **Section 6.3 TR-06:** alerts route through sector owners (SEC-02).
- **Section 6.5 AM-01:** account type comes from the managed list (SEC-03); sectors from SEC-04.
- **Section 6.7 PL-02:** signals can be added to Product Lane lists (SG-06).
- **Section 7 (AI tasks table):** add `signal_score`. Update `tender_score`, `reg_summarize` and `account_brief` prompts to receive the sector list from the database.
- **Section 8 (data model):** add the tables in A.5.
- **Section 10 (API):** add `GET/POST/PATCH /sectors`, `GET/POST /sectors/{id}/owners`, `GET/POST/PATCH /account-types`, `GET /signals`, `PATCH /signals/{id}`, `POST /signals/{id}/opportunity`, `POST /signals/manual`, `GET /kb/coverage`. **UI:** Admin → Sectors, Admin → Account types, Signals inbox, KB coverage report.
- **Section 12 (phases):** SEC-01 to SEC-04, RW-07 and RW-09 go into **Phase 2** (with Account Map and Regulatory Watch). RW-08 and M9 (SG-01 to SG-07) become a new **Phase 2b (about 2 weeks)** between Phase 2 and Phase 3.
- **Section 14:** add risk "Some sectors have no case studies, so AI scores them low" → mitigation: KB coverage report (SEC-05) and management fills gaps. Add open question: "Which 3–5 sectors should get signal sources first?"

## A.7 Acceptance criteria

**Phase 2 additions**
- [ ] An Admin can add a new sector, its keywords and owners in the UI, and the next crawled tender in that sector alerts those owners — with no code change.
- [ ] Account types are editable in the UI; existing accounts keep their type after migration.
- [ ] A regulatory item from a non-finance regulator (configured as a generic source) is summarised with affected account types taken from the database list.

**Phase 2b (new)**
- [ ] At least 2 signal sources with permissive terms run on schedule with fixture-based tests.
- [ ] Website checker runs on all accounts with websites and records issues.
- [ ] Signals are scored with `signal_score`, linked to accounts, and those at 70+ alert the right sector owners.
- [ ] Signals inbox actions (create opportunity, add to Product Lane, dismiss with reason) work end to end.
- [ ] KB coverage report shows every active sector and flags sectors with no case studies.
