# Addendum C — Sales and marketing automation (M18 to M24)

> **Do not build until the pilot review is done and Addendum B Phase 6 is complete, unless management decides otherwise.** When approved, insert as BRD **Section 6.12** and apply C.10. Existing IDs stay unchanged.

Addendum C automates the repeatable parts of marketing and selling. The rule stays the same everywhere: **AI prepares, a person approves with one click.** Nothing goes out without an approval record, except approved sequence steps and the SL-03 acknowledgement.

## C.1 Module overview

| Code | Module | Main benefit |
| --- | --- | --- |
| M18 | Regulatory Newsletter (NL) | Regular, expert updates to opted-in bank and fintech contacts |
| M19 | Content Engine (CE) | One project or circular becomes posts, blog, newsletter and case study drafts |
| M20 | Lead Magnets (LM) | Downloadable guides that capture leads into the system |
| M21 | Events (EV) | Event lists, attendee follow-up and pre-event briefs |
| M22 | One-Click Outreach (OC) | Daily approved outreach for high-score signals, with follow-ups |
| M23 | Meeting Cycle (MC) | Briefs before meetings, follow-up drafts and tasks after |
| M24 | Deal Nudges (DN) | No stalled deal or unanswered proposal goes unnoticed |

## C.2 M18 Regulatory Newsletter (NL)

| ID | Requirement | Priority |
| --- | --- | --- |
| NL-01 | Self-hosted newsletter sending (Listmonk or the existing mail layer) with lists per sector and account type. Sends only from the configured newsletter mailbox, within mailbox limits. | P1 |
| NL-02 | Double opt-in: a contact joins a list only after confirming by email, or after a team member records explicit consent with date and source. Every email has a working unsubscribe link; unsubscribes sync to the suppression list. | P1 |
| NL-03 | Draft from Regulatory Watch: for items with opportunity score ≥ 60, the system drafts a short issue (what changed, who is affected, deadlines, practical steps, one soft line on how NovuLabs helps). Marketing edits and approves; a Director approves the first 3 issues. | P1 |
| NL-04 | Issue schedule: weekly digest or single-item alert (setting). No issue is sent without approval. | P1 |
| NL-05 | Metrics: sent, delivered, bounced, replies, unsubscribes; open and click tracking is optional (setting, default off) and disclosed in the privacy notice. Replies create interactions on the account timeline. | P2 |

## C.3 M19 Content Engine (CE)

| ID | Requirement | Priority |
| --- | --- | --- |
| CE-01 | From a source item (won project marked publishable, case study, regulatory item, product release), generate drafts: 2 LinkedIn posts (company and founder voice), 1 blog article outline + draft, 1 newsletter block, 1 tender-ready case study page. | P1 |
| CE-02 | NDA protection: client names and identifying details are removed unless a client reference with "public" consent exists (CG-06). | P1 |
| CE-03 | Content calendar with approval workflow (draft → review → approved → scheduled → published). | P1 |
| CE-04 | Publishing: blog via the website's API if it has one, otherwise export HTML/Markdown; LinkedIn only through the official LinkedIn API for the company page if approved by LinkedIn, otherwise copy-to-clipboard. No unofficial automation of LinkedIn accounts. | P2 |
| CE-05 | Brand voice settings (tone, banned phrases, standard sign-offs) applied to every draft. | P2 |

## C.4 M20 Lead Magnets (LM)

| ID | Requirement | Priority |
| --- | --- | --- |
| LM-01 | Lead magnet library: title, sector, file, landing text, status. | P1 |
| LM-02 | Public download form (name, company, email, role, consent checkbox) with rate limiting and a captcha that runs self-hosted or free; each submission creates or updates contact and account with source = lead magnet. | P1 |
| LM-03 | The download link is emailed (single-use, expiring) so the email address is confirmed. | P1 |
| LM-04 | Optional follow-up: enrol the contact into an approved sector sequence only if they ticked consent for follow-up emails. | P2 |
| LM-05 | Report: downloads per magnet and sector, conversion to meetings and opportunities. | P2 |

## C.5 M21 Events (EV)

| ID | Requirement | Priority |
| --- | --- | --- |
| EV-01 | Events with date, location, type (conference, webinar, meeting day), and target account list. | P1 |
| EV-02 | Pre-event pack: one-page brief per target account (from account brief, signals, open opportunities). | P1 |
| EV-03 | Import attendee or lead lists (CSV) and business-card notes; create or link contacts. | P1 |
| EV-04 | Post-event follow-up drafts: separate approved templates for met, attended, registered-not-attended; tasks for owners. | P2 |

## C.6 M22 One-Click Outreach (OC)

| ID | Requirement | Priority |
| --- | --- | --- |
| OC-01 | Daily outreach queue at 09:30 PKT: signals and product leads with score ≥ 70 (setting), each with a personalised first email draft, the reason for outreach and the matched offer. | P1 |
| OC-02 | Reviewer actions per row: Approve, Edit and approve, Skip (with reason), Never contact. Bulk approve allowed only for SME account types (setting). Banks, government and enterprise accounts always need individual approval. | P1 |
| OC-03 | Approved rows are sent from the outreach domain mailboxes (MK-01) using existing Product Lane rules: limits, sending window, unsubscribe, suppression, stop on reply or bounce. | P1 |
| OC-04 | Optional autopilot for SME segments only: a Director-approved sequence may auto-enrol new matching signals without daily approval; off by default; weekly report of everything sent. | P2 |
| OC-05 | Region rules: contacts in the UK/EU are excluded from autopilot and need individual approval; region rules are configurable. | P1 |

## C.7 M23 Meeting Cycle (MC)

| ID | Requirement | Priority |
| --- | --- | --- |
| MC-01 | Read meetings from the system and optional calendar feeds (ICS); 60 minutes before a meeting, send the owner a brief (account summary, last interactions, open opportunity, signals, suggested questions). | P1 |
| MC-02 | After a meeting (notes or transcript saved), draft a follow-up email and create next-step tasks with due dates; the owner approves. | P1 |
| MC-03 | If the client has not replied 7 days after the follow-up, remind the owner with a short nudge draft. | P2 |

## C.8 M24 Deal Nudges (DN)

| ID | Requirement | Priority |
| --- | --- | --- |
| DN-01 | Proposal sent and no reply in 5 business days → follow-up draft and task for the owner. | P1 |
| DN-02 | Opportunity in the same stage for 30 days (setting per stage) → alert owner; 45 days → alert Directors. | P1 |
| DN-03 | Weekly "at-risk deals" list in the Monday digest with the reason for each. | P2 |
| DN-04 | Optional engagement alerts (proposal link opened, newsletter clicked) only when tracking is enabled (NL-05). | P3 |

## C.9 Data model additions

| Table | Key fields |
| --- | --- |
| `newsletter_lists` | name, sectors[], account_types[], mailbox_id |
| `newsletter_subscribers` | list_id, contact_id, status (pending / confirmed / unsubscribed), consent_source, consent_at, confirm_token_hash |
| `newsletter_issues` | list_id, source_type, source_id, subject, body, status, approved_by, scheduled_at, sent_at, metrics (JSON) |
| `content_sources` | source_type, source_id, publishable, consent_reference_id |
| `content_items` (extend) | add channel (linkedin_company / linkedin_founder / blog / newsletter / case_study), brand_voice_version, scheduled_at, external_url |
| `lead_magnets` | title, sector_id, file_id, landing_text, status |
| `lead_magnet_downloads` | lead_magnet_id, contact_id, consent_followup, token_hash, downloaded_at |
| `events` | name, type, date, location, target_account_ids[] |
| `event_attendees` | event_id, contact_id, status (met / attended / registered / no_show), notes |
| `outreach_queue` | date, entity_type, entity_id, contact_id, score, reason, draft_subject, draft_body, status, reviewer_id, skip_reason |
| `meeting_briefs` | meeting_id, sent_at, content (JSON) |
| `deal_nudges` | opportunity_id, kind, triggered_at, resolved_at |

## C.10 Changes to existing sections

- **Section 3:** add KPIs G14 newsletter subscribers in target banks; G15 meetings from outreach per month; G16 stalled deals older than 45 days (target: zero). Add to In scope: M18–M24. Keep out of scope: unofficial LinkedIn automation, buying contact lists.
- **Section 4:** Marketing gets W on NL, CE, LM, EV; BD gets W on OC, EV; Architects and BD get R/W on MC and DN for their own deals; Directors approve first newsletter issues, autopilot sequences and bulk approval settings.
- **Section 5:** add M18–M24.
- **Section 7:** add AI tasks `newsletter_draft`, `content_repurpose`, `outreach_draft`, `meeting_brief`, `followup_draft`, `nudge_draft`. All use the rate limiter, cache and Redactor; confidential deals are excluded from AI drafts unless an approved provider setting allows it.
- **Section 8:** add C.9 tables.
- **Section 10:** add endpoint groups `/newsletter/*` (including public confirm/unsubscribe), `/content/*`, `/lead-magnets/*` (including public download form), `/events/*`, `/outreach-queue/*`, `/meetings/{id}/brief`, `/nudges`. UI: Newsletter, Content calendar, Lead magnets, Events, Outreach queue (daily review screen), Meeting briefs, At-risk deals.
- **Section 11:** NFR-17: all public endpoints (newsletter confirm/unsubscribe, lead magnet form, download links) use signed, expiring tokens, rate limiting and a free/self-hosted captcha, and expose no other data.
- **Section 12:** add **Phase 9 (about 4 weeks):** M18, M19, M23, M24. **Phase 10 (about 3 weeks):** M20, M21, M22. Order may change after the pilot review.
- **Section 14:** risks: emails marked spam (separate domain, warm-up, limits, double opt-in); off-brand AI content (brand voice settings, approval); privacy rules in UK/EU (region rules, individual approval, legal advice before targeting).

## C.11 Acceptance criteria

**Phase 9**
- [ ] A regulatory item with score ≥ 60 produces a newsletter draft; it cannot be sent without approval; only confirmed subscribers receive it; unsubscribe works and syncs to suppression.
- [ ] One case study produces all CE-01 drafts; NDA client names are removed unless public consent exists.
- [ ] A meeting 60 minutes away triggers a brief; saving notes after the meeting creates a follow-up draft and tasks.
- [ ] Proposal without reply for 5 business days creates a nudge; a deal stuck 45 days alerts Directors and appears in the Monday digest.

**Phase 10**
- [ ] Lead magnet form creates a contact only after email confirmation via the single-use link; rate limiting and captcha work.
- [ ] Event CSV import links attendees; post-event drafts are created per attendee status.
- [ ] The daily outreach queue lists score ≥ 70 items with drafts; bank and government rows cannot be bulk-approved; approved rows send only from the outreach domain within limits; UK/EU contacts never go on autopilot.
