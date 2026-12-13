# Phase 4 report: Product Lane (PL-01 to PL-07) and Content Studio (CS-01 to CS-03)

Date: 2026-12-12. Scope: BRD v1.1 Section 12, Phase 4. Built per Section 13; stopped for review. The Phase 3 review was postponed to 2026-12-13, and its open items stay in docs/DECISIONS.md.

Before starting, I checked that Phase 2b (M9 Signals, SG-01..07, RW-08, SEC-05) was already built and reported (docs/reports/phase-2b-report.md), so Phase 4 was started directly.

## Safety rules from the Phase 4 brief

| Rule | How it is enforced | Evidence |
| --- | --- | --- |
| `OUTREACH_SENDING_ENABLED=false` in `.env.example`. While false, sequences run fully but nothing is sent by SMTP, and messages are marked "simulated". | The setting defaults to `False` in `core/config.py`. `outreach_sender.run_due` calls SMTP only when it is true; otherwise it stores the message with status `simulated`. The e2e compose overlay sets it to `"false"`. Product Lane shows a banner saying which mode is on. | `test_simulated_mode_sends_nothing_and_adds_unsubscribe_link`; e2e 07 test 2 |
| No sequence sends until a Director or Admin approves it | `/approve` needs Product Lane level A (Director or Admin). The sender only picks enrolments of `approved` sequences. Any edit returns the sequence to draft. | `test_sequence_cannot_send_until_director_or_admin_approves`, `test_editing_an_approved_sequence_needs_new_approval`; e2e 07 tests 1–2 |
| Per-mailbox daily limit | Counted per PKT day over sent and simulated messages. When the limit is reached, the step moves to the next opening. | `test_per_mailbox_daily_limit` |
| Sending window 10:00–17:00 PKT on working days from settings | The `outreach.window_*` and `working_days` settings are used, and holidays are skipped. | `test_nothing_is_sent_outside_the_window` (parametrised: Saturday, Friday 17:00, 09:59, a holiday), `test_window_next_open` |
| Unsubscribe link in every e-mail | The footer and a link to `/api/v1/inbound/unsubscribe/{token}` are added by code, not by the template. The `List-Unsubscribe` and `List-Unsubscribe-Post` headers are also set. | `test_unsubscribe_link_confirms_then_suppresses`, `test_real_sending_uses_smtp_with_list_unsubscribe`; e2e 07 test 2 (B unsubscribes through the link) |
| Suppression list | Checked when a lead is enrolled and again at every send. Adding an entry stops matching active enrolments. | `test_enrolment_skips_suppressed_bounced_and_do_not_contact`, `test_suppression_added_later_stops_the_sequence`, `test_suppression_api_and_manual_removal_only` |
| Any reply or bounce stops the sequence | `record_reply` stops every active enrolment of the contact. `record_bounce` marks the address as bounced, suppresses it and stops the enrolments. | `test_any_reply_stops_all_sequences_of_the_contact`, `test_bounce_marks_contact_and_suppresses`; e2e 07 test 3 |
| Tests never send real e-mail | An autouse `fake_smtp` fixture replaces the `smtp_send` hook with a recorder, and IMAP uses a fake client. The e2e stack runs in simulated mode. | `tests/conftest.py` |
| Content Studio never posts anywhere | There is no social-network code. Approved text has a Copy button, and "Published" is set by hand with an optional link. | `test_draft_from_regulatory_item_moves_through_calendar`; e2e 07 test 4 |

## Requirements delivered

| ID | What was built | Main files |
| --- | --- | --- |
| PL-01 | The product catalogue is the KB items of type Product. Each product has an ICP (sectors, account types, cities, keywords, notes) edited in Products & ICP. | `services/product_service.py`, Product Lane → Products & ICP |
| PL-02 | Lead lists come from four places: CSV import (creates or links accounts and contacts), directory sources (`config.product_kb_id` on an account-list source), signals (SG-06, source "signal") and manual entry. There is one lead per company per product. | `product_service.import_leads/add_directory_lead`, `reg_crawl_service.py`, `signal_service.py` |
| PL-03 | The fit score is rule-based, from the ICP. Enrichment reads only the lead's own public site (home page plus one Contact page) through the polite fetcher and the SSRF guard, and keeps the description, e-mail addresses and PK phone numbers. A found address becomes a contact only when a user clicks "Add as contact". | `product_service.fit_score`, `services/lead_enrichment.py` |
| PL-04 | Sequences have up to 10 steps, each with a delay in days. Templates may only use known variables, and there is a live preview. Approval is required. The AI writes a first line once per enrolment (confidential accounts are excluded; the line is left blank if the AI fails). Sending respects the window, working days and holidays, the per-mailbox limit, and a minimum gap plus random jitter. Every e-mail carries the unsubscribe link and headers, and follow-ups are threaded. SMTP uses a verified TLS context (465 or STARTTLS), and failed sends are retried, stopping after 3 failures. | `services/outreach_service.py`, `services/outreach_sender.py`, `prompts/outreach_personalize.md`, job `outreach_send` |
| PL-05 | Replies are read from IMAP on outreach mailboxes, or pasted on an enrolment. They are matched by In-Reply-To/References, or else by the sender. Auto-replies are filed as Out of office. AI classification uses the six categories and gives a copy-only suggested answer; a user can override the category. Interested opens an opportunity (source outreach) and alerts the owner. An Unsubscribe reply suppresses the address. | `services/outreach_replies.py`, `services/mailbox_service.py`, `prompts/reply_classify.md` |
| PL-06 | The suppression list covers single addresses and whole domains, with a reason. The unsubscribe page asks for confirmation on GET and acts on POST (one-click). Only manual entries can be removed. | `outreach_service.suppress`, `api/v1/inbound.py` |
| PL-07 | Demo tracking runs booked → held → trial → converted and only moves forward; no-show and lost are also allowed. History is kept, and converted marks the lead won. | `product_service.set_demo` |
| CS-01 | Drafts for LinkedIn posts, newsletters and advisories, from a regulatory item, a case study, a product or a manual angle. Case studies under NDA are refused; for the others, client names are replaced by [CLIENT] before the AI sees the text. | `services/content_service.py`, `prompts/content_draft.md` |
| CS-02 | The calendar moves idea → draft → approved → published, with a planned date. Directors and Admins approve, and editing approved text sends it back to draft. | Content Studio → Calendar |
| CS-03 | Copy button for approved and published text. Published is set by hand with an https link. | Content Studio |

**Data and setup changes:**
- Migration `0006_phase4_product_lane_content` adds the tables `sequences`, `sequence_steps`, `enrollments`, `messages`, `suppression_list` and `content_items`.
- It also adds columns: product-lead enrichment and demo fields, `contacts.email_bounced_at`, `mailboxes.use_for_outreach` and `mailboxes.last_sent_at`.
- New settings: `outreach` and two new schedules.
- Four new alert events: `sequence_review`, `outreach_reply`, `outreach_interested` and `content_review`.
- Three new AI tasks, each with a prompt file and a Pydantic schema, run through LLMService.

**Frontend:**
- `/product-lane`, with tabs Leads, Sequences, Replies, Outbox, Suppression, and Products & ICP.
- `/content`, with List and Calendar views.
- Admin → Mailboxes gains SMTP and outreach fields; My profile gains the new events.

## Acceptance criteria (Section 12, Phase 4)

| Criterion | Result | Evidence |
| --- | --- | --- |
| A sequence cannot send until a Director or Admin approves it | Met | `test_sequence_cannot_send_until_director_or_admin_approves` (Marketing and BD get 403 on approve, and the job sends nothing before approval), `test_editing_an_approved_sequence_needs_new_approval`; e2e 07 tests 1–2 |
| Sending respects per-mailbox limits, the sending window, unsubscribe links and the suppression list | Met | `test_per_mailbox_daily_limit`, `test_minimum_gap_between_sends_from_one_mailbox`, `test_nothing_is_sent_outside_the_window` ×4, `test_window_next_open`, `test_unsubscribe_link_confirms_then_suppresses`, the suppression tests; e2e 07 test 2 |
| Replies are classified; "Interested" creates an opportunity and alerts the owner; any reply stops the sequence | Met | `test_interested_reply_over_imap_stops_sequence_and_opens_opportunity`, `test_any_reply_stops_all_sequences_of_the_contact`, `test_unsubscribe_reply_and_manual_override`; e2e 07 test 3 |
| Content drafts are generated from a regulatory item and a case study and move through the content calendar | Met | `test_draft_from_regulatory_item_moves_through_calendar`, `test_case_study_is_anonymised_and_nda_refused`; e2e 07 test 4 |

**Not tested:**
- No real e-mail was sent, as the brief requires. The SMTP path is covered only through the replaced hook.
- No real IMAP server was used.
- Delivery (SPF/DKIM/DMARC, spam placement) can only be checked once management picks a mailbox and switches sending on.

## Checks

- **Backend:**
  - Phase 4 tests: `tests/test_product_lane.py` 34 passed (30 functions; the window test is parametrised) and `tests/test_content.py` 4 passed.
  - Full pytest: **429 passed, 0 failed**, exit 0 (`.localdev/p4-full-2.txt`). An earlier run ran out of memory because tsc/eslint ran at the same time, and 2 files (test_tenders_api, test_users_api) failed in it; both pass alone and in the clean rerun.
  - ruff check, ruff format and mypy (136 files): all clean.
- **Frontend:**
  - tsc, ESLint and `next build` (including `/product-lane` and `/content`): OK.
  - vitest: **51 passed** in 8 files, including the new `tests/outreach.test.ts`.
- **E2E (Playwright):**
  - The new spec `e2e/07-product-lane-content.spec.ts` has 4 tests.
  - Full suite, 37 tests: run 1 passed 37/37 (`.localdev/e2e-phase4-1.txt`). Runs 4 and 5 passed 37/37.
  - **Run 2 failed: 4 failed, 24 passed.** **Run 3 failed: 1 failed, 35 passed.** Spec 07 itself passed in both runs. The failures were timeouts in Phase 2b/3 tests waiting for AI results.
  - Cause of runs 2 and 3: the AI rate limiter keeps its daily counters in local Redis. Many e2e runs on the same day had used up the local Gemini budget (80% of the free cap), even though the calls went to the mock. The app then correctly fell back to Groq. The mock had no Groq chat endpoint, which caused 404s in run 2; once that endpoint was added, Groq's token-per-minute limit throttled the worker in run 3.
  - Fix: the mock now answers Groq chat calls, and the local e2e API and worker use their own empty Redis database (`REDIS_URL=redis://127.0.0.1:6379/2`; database 2 was checked empty first, and no other data was touched) (D-142).
  - The rate limiter itself was not changed.

**Bugs found by e2e and fixed:**
- `/products` returned 500 because existing KB products store the ICP as free text. The catalogue now reads it as notes, with a regression test.
- With a single-step sequence, the enrolment was already "completed" when the contact unsubscribed, so the page did not confirm. The unsubscribe page now also checks the suppression list.
- Marketing users were linked to `/pipeline/{id}`, which only Architect Assist users can open. Links and alerts now point to the account page for users without that access.
- Celery routing: the Phase 2b/3 AI tasks were not on the `ai` queue (D-143).

## Security notes

- The SMTP password comes only from the environment variable named in the mailbox; it is never stored in the database. TLS is always verified.
- The unsubscribe endpoint needs no login and uses no cookies. Its token is random (43 characters) and format-checked, it is limited to 120 requests an hour per IP, and a GET changes nothing.
- Enrichment uses the polite fetcher (robots.txt, at least 3 s per host, honest UA) with the public-address SSRF guard. It reads only the lead's own site.
- Confidential accounts get no AI first line and no AI reply classification.
- Suggested replies are copy-only. The only automatic external messages are steps of an approved sequence, and only when sending is switched on (C6).

## Open questions for management

- Which mailbox(es) may send outreach, and with what daily limit (default 40)? A separate sending subdomain is recommended.
- SPF, DKIM and DMARC must be set up for the sending domain before `OUTREACH_SENDING_ENABLED=true`.
- Who reviews the first simulated batch?
- Confirm the window (10:00–17:00 PKT, Mon–Fri) and whether Saturday counts.
- Confirm the footer text and the postal address in `company_profile`.
- Fill in each product's ICP.
- Which case studies may be used in marketing?

Decisions: D-123 to D-143 in docs/DECISIONS.md. README ("What Phase 4 delivers"), RUNBOOK ("Product Lane outreach", "Content Studio"), ADAPTERS (directory `product_kb_id`, lead website enrichment), `.env.example` (`OUTREACH_SENDING_ENABLED=false`) and the e2e compose overlay were updated.
