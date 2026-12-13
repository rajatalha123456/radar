# Phase 3 report: Architect Assist (AA-01 to AA-08)

Date: 2026-12-12. Scope: BRD v1.1 Section 12, Phase 3. Built per Section 13; stopped for review.

## Requirements delivered

| ID | What was built | Main files |
| --- | --- | --- |
| AA-01 | Website-form webhook `POST /api/v1/inbound/inquiry` (shared secret, rate limit, JSON or form fields, honeypot); `info@` mailbox with purpose "inquiries"; manual WhatsApp/phone entry. Each inquiry creates or links an account, a contact and a Lead opportunity, plus a timeline entry. Duplicates are recognised. | `api/v1/inbound.py`, `services/inquiry_service.py`, `services/mailbox_service.py` |
| AA-02 | Research brief: company summary, sector, likely needs, matching case studies and products (cited KB excerpts only), past interactions, questions to ask. Reads the public home and About pages through the polite fetcher. | `services/brief_service.py`, `prompts/account_brief.md` |
| AA-03 | Routing to an Architect who owns the sector, least busy first, otherwise any Architect, otherwise the Directors. Alerts. Booking link in My profile. Copy-only reply draft. | `inquiry_service.choose_architect`, `reply_draft` |
| AA-04 | NDA DOCX filled from the template (account, contact, company profile, settings). Draft → sent → signed (upload of the signed copy moves the stage to "NDA signed"). | `services/nda_service.py`, `services/documents.py` |
| AA-05 | Upload a recording or paste notes. Transcription with Whisper large-v3-turbo on Groq through LLMService; ffmpeg splits audio into 10-minute parts; English and Urdu. The `call_notes` task extracts pain points, scope, integrations, compliance, budget, timeline, stakeholders, open questions and next steps. | `services/meeting_service.py`, `ai/providers/groq.py`, `prompts/call_notes.md` |
| AA-06 | Proposal draft (all BRD sections). The estimate is computed by code from the rate card. Export to DOCX (template) and PDF (LibreOffice, or a PyMuPDF fallback). | `services/proposal_service.py`, `prompts/proposal_draft.md` |
| AA-07 | Numbered versions. A submitted version is frozen. Architect submits; Director approves, or returns it with required comments. Only an approved version can be marked Sent, which the backend enforces. | `proposal_service.submit/decide/mark_sent` |
| AA-08 | 5-business-day SLA from the discovery call. Weekends and holidays are configurable. Alerts on day 3 and day 4, then a breach flag and alert. Hourly job. | `services/business_days.py`, job `proposal_sla_check` |

UI:
- **Inquiries:** list, filters, manual entry, brief, reply draft, reassign.
- **Opportunity workspace (`/pipeline/<id>`):**
  - the brief, meetings with upload, transcript and notes;
  - the NDA;
  - the proposal editor with versions, estimate, submit, approve or return, export and Sent;
  - the SLA timer.
- **Admin → Architect Assist:** templates, holidays, SLA, NDA and proposal settings.
- **My profile:** booking link and the new notification events.
- **Other:** Admin → Mailboxes "Purpose"; pipeline cards open the workspace.

Schema: migration `0005_phase3_architect_assist`.
- New tables: inquiries, meetings, ndas, proposals, proposal_versions, holidays.
- New columns: `mailboxes.purpose`, `users.booking_url`.

## Acceptance criteria (Section 12, Phase 3)

| Criterion | Result | Evidence |
| --- | --- | --- |
| A test website-form submission creates an inquiry, account, contact and opportunity, and the brief appears within 10 minutes | Met. The brief is ready in about 3 s with the mock AI. With real Gemini it is one fast-model call, well inside 10 minutes when quota is free; otherwise it is retried hourly. | `test_webhook_creates_inquiry_account_contact_opportunity_and_brief`; e2e 06 test 1 |
| The NDA DOCX is generated from the NovuLabs template with correct fields | Met with the built-in **[TO CONFIRM]** template; the real template can be uploaded and is checked on upload | `test_nda_from_template_with_fields_and_status`, `test_nda_escapes_field_values`, `test_holidays_and_templates_admin` |
| A 30-minute English/Urdu recording is transcribed and turned into structured notes | Met in tests with mocked Whisper: the audio is split by ffmpeg, each part is transcribed and the parts are joined. **Not run against real Groq with a real 30-minute recording**: no live calls in tests, and the dev Groq key was not used. | `test_recording_split_transcribed_and_turned_into_notes`, `test_recording_without_ffmpeg_sends_small_file_as_is`; e2e 06 test 3 |
| A proposal draft is generated, exported to DOCX and PDF in the template, and goes through submit and approve | Met | `test_proposal_draft_estimate_from_rate_card`, `test_proposal_edit_submit_return_approve_and_send`, `test_proposal_export_docx_and_pdf`; e2e 06 tests 3–4 |
| The 5-business-day SLA respects weekends and holidays and alerts on day 3 and day 4 | Met | `test_calendar_skips_weekends_and_holidays`, `test_sla_alerts_day_3_and_4_then_breach` |

## Checks

- **Backend:**
  - pytest: **392 passed**, 0 failed. Of these, 28 are new in `tests/test_assist.py`.
  - ruff check, ruff format and mypy (125 files): all clean.
- **Frontend:**
  - tsc, ESLint and `next build`: OK.
  - vitest: **42 passed** (5 new in `tests/assist.test.ts`).
- **E2E (Playwright):**
  - **33/33 passed** in two clean runs: `.localdev/e2e-phase3-3.txt` and `e2e-phase3-4.txt`.
  - The suite includes 5 new tests in `e2e/06-architect-assist.spec.ts`.
  - A run started while the old mock server was still up failed. The mock reused the previous run id, so the tests met their own leftover data.
  - Restart the mock server before every run. Playwright reuses a running mock, and reusing it repeats the run id.

## Security notes

- **Webhook:** the secret is compared in constant time. The webhook is off until the secret is set. It has a per-IP limit and a body cap, and needs no cookies.
- **SSRF guard:** the website URL comes from a public form. The brief reads only public http(s) addresses on ports 80/443, and every redirect is re-checked. The Fetcher gained an optional `url_guard`.
- **File downloads:** recordings, NDAs and proposals can be downloaded only by users with Architect Assist access.
- **Confidential accounts:** recordings are refused, and no AI brief, notes or proposal is produced.
- **Nothing is sent automatically:** reply drafts, NDAs and proposals are sent by people (C6).

## Known limits and open questions

- The built-in NDA and proposal templates and the NDA signatory are **[TO CONFIRM]**. The seeded rate card is zeros, so amounts show 0 until it is filled.
- Whether Saturday is a working day (default: weekend = Sat and Sun). 2027 holidays still need to be entered.
- LibreOffice is not installed on this Windows machine, so local PDFs use the plain PyMuPDF layout. The Docker image installs LibreOffice and ffmpeg (not rebuilt in this session).
- Large uploads through `next start` locally go through the Next.js proxy. In production Caddy forwards `/api` directly. Very large recordings were not tried through the local proxy.
- If the Groq quota runs out partway through a recording, the whole recording is transcribed again later (D-116).

Decisions: D-108 to D-122 in docs/DECISIONS.md. README, RUNBOOK, ADAPTERS, `.env.example` (`INQUIRY_WEBHOOK_SECRET`, `MAX_AUDIO_MB`) and the e2e compose overlay were updated.
