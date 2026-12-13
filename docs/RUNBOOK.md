# Runbook

How to install, run, back up and restore Novu Deal Radar. Written for the NovuLabs Admin (IT lead). Times are Pakistan time (PKT) unless stated.

## 1. Install on a fresh Ubuntu 24.04 server

The step-by-step guide, with the pilot checklist, is [DEPLOYMENT.md](DEPLOYMENT.md). The short version:

Requirements: 2+ CPU cores, 4+ GB RAM, 50+ GB SSD, a second disk or mount for backups (BRD Section 9).

```bash
# 1. Docker Engine and the compose plugin
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker
sudo apt-get install -y make git

# 2. Get the code
sudo mkdir -p /opt/novu && sudo chown $USER /opt/novu
git clone <repository-url> /opt/novu && cd /opt/novu

# 3. Configure
make setup              # creates .env from .env.example and builds the images
nano .env               # fill in at least: APP_SECRET_KEY, POSTGRES_PASSWORD, ADMIN_PASSWORD,
                        # SITE_ADDRESS, APP_BASE_URL, GEMINI_API_KEY, GROQ_API_KEY, SMTP_*, TELEGRAM_BOT_TOKEN

# 4. Start
make up                 # = docker compose -f infra/docker-compose.yml --env-file .env up -d
curl -s http://localhost/api/v1/health | python3 -m json.tool
```

The backend container applies migrations (`alembic upgrade head`) and loads the seed data each time it starts. Both steps are safe to repeat. The first Admin account is `ADMIN_EMAIL` / `ADMIN_PASSWORD`. The first login asks for a new password before anything else works; the same applies to every password an Admin sets. In production a known default or a password under 12 characters stops the start. If `ADMIN_PASSWORD` is empty, a one-time password is printed in `docker compose -f infra/docker-compose.yml --env-file .env logs backend`.

**HTTPS:** point a DNS name (for example `deals.novulabs.net`) at the server, put it in `SITE_ADDRESS` and `APP_BASE_URL`, and open ports 80 and 443. Caddy gets a free Let's Encrypt certificate automatically. If the server is internal only, reach it over WireGuard. In that case set `SITE_ADDRESS=:80` and `COOKIE_SECURE=false`, which is acceptable only inside the VPN.

### Generating secrets

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # APP_SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # POSTGRES_PASSWORD
```

Changing `APP_SECRET_KEY` later logs everyone out and invalidates all two-factor enrolments: users must set up 2FA again.

## 2. AI keys (free tiers only)

- Gemini: create a key in Google AI Studio (aistudio.google.com/apikey) in a Google Cloud project **with no billing account**. Without billing, going over a limit returns HTTP 429 instead of a charge.
- Groq: create a key in the Groq console (console.groq.com/keys). Do not add a payment method.
- After deploying, open the current rate-limit pages for both providers. Then check **Admin → Settings → ai**: set `models` to models that are currently free, and set `limits` (requests per minute, tokens per minute, requests per day) to the published free limits. The system enforces 80% of these numbers.
- Check: **Admin → AI usage → Run test**. It should return `ok` with provider `gemini`.

## 3. Notification channels

- **Email:** set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `SMTP_FROM` for an existing mailbox.
- **Telegram:** create a bot with @BotFather and put its token in `TELEGRAM_BOT_TOKEN`. Each user opens a chat with the bot and sends `/start`. To find their chat id, open `https://api.telegram.org/bot<TOKEN>/getUpdates` once. Users enter the id in **My profile**.
- **Slack (optional):** an incoming webhook URL in `SLACK_WEBHOOK_URL`.
- Check: **Admin → Settings → Send a test notification**, then look at the user's **Notifications** page. Failed deliveries show status `failed` with the error.

After changing `.env`, restart: `make up` (Compose recreates the changed containers).

## 4. Daily operation

| What | Where |
| --- | --- |
| Is everything up? | `curl -s https://<host>/api/v1/health`: `db`, `redis`, `workers` and `ai` must all be `ok` |
| Background jobs, failures, re-runs | Admin → Job monitor ("Run now", "Retry") |
| AI quota | Admin → AI usage. An alert is sent when 80% of a daily cap is used |
| Who changed what | Admin → Audit log |
| Sources working? | Admin → Sources (tabs: tender portals, regulators, account lists): health, last run, last error, "Run now". Admins get an alert after 3 empty runs in a row or a failed run |
| Mailboxes polling? | Admin → Mailboxes: last poll, last error, whether the password variable is set. Admins get one alert when polling starts to fail |
| Logs | `make logs` or `docker compose -f infra/docker-compose.yml --env-file .env logs -f backend worker-ai` (JSON lines with `request_id`) |

Changing a schedule in Settings → `schedules`, or a source's schedule, adding a source or enabling/disabling one, takes effect after `docker compose -f infra/docker-compose.yml --env-file .env restart beat`.

### Tender Radar settings (Settings → `tender_radar`)

| Key | Meaning |
| --- | --- |
| `it_keywords` | Words that mark a tender as possibly IT. Documents are downloaded only for matching tenders. Write `IT`, `AI`, `ERP` in capitals to match them case-sensitively. |
| `reminder_days` | Days before closing for deadline reminders (default `[7, 3, 1, 0]`). |
| `max_document_pages`, `max_attachments` | Limits per tender (20 pages, 3 files). |

The alert and digest thresholds are in Settings → `thresholds` (`tender_alert_score` 70, `tender_digest_score` 40, `regulatory_task_score` 60, `signal_alert_score` 70).

### Sectors, account types and owners (Admin → Sectors and account types)

Sectors and account types are data, not code (SEC-01..SEC-04). Adding one takes effect at once in AI prompts, keyword tagging, alerts and filters. Each sector has keywords (a tender or notice that mentions one is tagged with the sector) and owners (they get the alerts; with no owner, all Directors and BD Executives do). The slug is fixed when the sector is created (D-82); rename freely, and deactivate rather than delete.

### Mailboxes (Admin → Mailboxes)

1. Add the password to `.env` under a name of your choice, for example `MAILBOX_SALES_PASSWORD=...`, and restart: `make up`.
2. In Admin → Mailboxes add the address, IMAP host and port (993) and that variable name. The password is never stored in the database.
3. "Poll now" checks it. The first poll only records where to start; later polls (every 5 minutes) log e-mails with known contacts on the account timeline. Messages are only read, never changed.

### Signals (Signals screen; Admin → Sources → Signal sources)

- Before enabling a source, read the site's terms of use and robots.txt. Do not add LinkedIn or any site that forbids automated reading; record the check in docs/ADAPTERS.md.
- Signal sources run at 08:00 and 16:00; restart `beat` after changing a schedule.
- The website check runs on the 1st of each month (job `website_check`) and can be run from Admin → Job monitor or "Check now" on an account.
- "Add to Product Lane list" needs at least one knowledge-base item of type Product.
- Knowledge base → "Coverage by sector" shows the sectors with no material for the AI.

### Architect Assist (Admin → Architect Assist; Inquiries; opportunity workspace)

- **Website form.** Set `INQUIRY_WEBHOOK_SECRET` in `.env` (`openssl rand -hex 32`) and restart: `make up`. Give the website's developer the URL `https://<host>/api/v1/inbound/inquiry` and the secret, sent as the `X-Webhook-Secret` header from the website's server. Test: `curl -X POST https://<host>/api/v1/inbound/inquiry -H "X-Webhook-Secret: $SECRET" -H "Content-Type: application/json" -d '{"name":"Test","email":"test@example.com","message":"test"}'` should answer 202, and the inquiry appears under Inquiries.
- **info@ mailbox.** Add it in Admin → Mailboxes with purpose "Inquiries mailbox". New senders become inquiries; replies from known senders are only logged.
- **Templates.** Download the built-in NDA and proposal templates, put in the approved text and branding in Word, keep the `{{ ... }}` and `{%p ... %}` tags, and upload. Set the NDA signatory, the proposal currency and the SLA days on the same page.
- **Holidays.** Add public holidays (and Eid dates once announced) before they happen; the SLA skips them.
- **Recordings.** Need `GROQ_API_KEY` (free tier) and ffmpeg (in the Docker image). Do not upload recordings of confidential clients: the system refuses them for confidential accounts. If transcripts wait for quota, they retry automatically the next day.
- **PDF.** The Docker image converts with LibreOffice; if a PDF looks plain, LibreOffice is missing and the PyMuPDF fallback was used.
- Jobs: `proposal_sla_check` (hourly at :15) and `inquiry_brief_pending` (hourly at :40) in Admin → Job monitor.

### Product Lane outreach (Product Lane; Admin → Mailboxes; Settings → `outreach`)

Sending is **off** until `OUTREACH_SENDING_ENABLED=true` is set in `.env` and the services are restarted (`make up`). While it is off, approved sequences run and every message is stored as *simulated* (Product Lane → Outbox). Read a simulated batch before switching on.

1. **Sending domain.** Set up SPF, DKIM and DMARC for the domain of the outreach mailbox. Without them messages go to spam and can harm the main domain; a subdomain such as `hello.novulabs.net` is safer.
2. **Mailbox.** Put the password in `.env` (for example `MAILBOX_OUTREACH_PASSWORD=...`), restart, and in Admin → Mailboxes add the address with SMTP host and port (465 or 587), IMAP host (for reading replies), the variable name, a daily limit (default 40) and tick "Use for Product Lane outreach". A mailbox without an IMAP host only sends; paste replies on the enrolment instead.
3. **Footer.** Settings → `company_profile.address` and `outreach.footer` appear in every e-mail with the unsubscribe link. Set `APP_BASE_URL` to the public https address, or the link will not work.
4. **Window.** Settings → `outreach`: `window_start`/`window_end` (10:00/17:00 PKT), `working_days` (0 = Monday … 6 = Sunday), `skip_holidays` (holidays from Admin → Architect Assist), `min_gap_minutes`, `max_jitter_minutes`, `max_per_run`.
5. **Approval.** Marketing or BD writes a sequence and clicks "Ask for approval"; a Director or Admin approves it. Any edit sends it back to draft. "Pause" stops sending at once.
6. **Stopping.** Any reply or bounce stops the contact's sequences. The unsubscribe link, an Unsubscribe reply or a manual entry adds the address to the suppression list. To stop everything at once, set `OUTREACH_SENDING_ENABLED=false` and restart, or pause the sequences.

Jobs: `outreach_send` (every 5 minutes) and `outreach_ai_pending` (hourly at :20, retries reply classification and content drafts that waited for AI quota).

| Symptom | Check |
| --- | --- |
| Nothing sent | Is the sequence approved? Is it inside the window and a working day? Is the mailbox active, ticked for outreach, with SMTP host and its password variable set? Has today's limit been reached (Outbox)? |
| Messages "failed" | Outbox shows the SMTP error. Wrong password, port or blocked login; after 3 failures the enrolment stops. |
| Replies not seen | Mailbox needs an IMAP host; Admin → Mailboxes shows the last poll error. |
| Replies "AI pending" | AI quota used; `outreach_ai_pending` retries hourly. Set the category by hand meanwhile. |

### Content Studio

Drafts come from regulatory items, case studies (client name replaced by [CLIENT]; NDA case studies are refused), products or your own angle. A Director or Admin approves; then "Copy" and post by hand, and mark it Published with the link. The system never posts anywhere.

### Analytics and the Monday digest

Analytics (every role) shows the numbers for 30 days, 90 days, 12 months or a custom range, in Pakistan time. Every chart has a **Table** view and a **CSV** download; every list has **Export CSV** (the same search and status filter as the screen). Each export is in the audit log with the user, the list, the filters and the row count. Counting rules are in docs/DECISIONS.md (D-144..D-147): tenders are counted by the date they were found; PKR and USD are never added together; simulated outreach is shown apart from sent.

The Monday digest goes out at 09:00 PKT to every active Director (job `weekly_digest`; Admin → Job monitor). It is sent once per week even if the job runs again. **Analytics → Monday digest → Preview** shows the text without sending. A Director who gets no e-mail: check SMTP (section 3) and the Director's notification settings in My profile.

### Metabase (optional, AN-04)

For ad-hoc reports. Metabase reads the database as `metabase_ro`, which can only read business tables (not users, settings, mailboxes, audit, AI results, call transcripts or proposal text) and cannot write.

```bash
# 1. In .env set METABASE_DB_PASSWORD to a long random string, then:
make up                 # postgres picks up the new variable
make metabase-user      # creates/refreshes metabase_ro; run again after every upgrade
make metabase           # starts Metabase on 127.0.0.1:3001 (server only)
# 2. From your PC: ssh -L 3001:127.0.0.1:3001 user@server, open http://localhost:3001
# 3. Add a database: PostgreSQL, host "postgres", port 5432, database novu,
#    user metabase_ro, password = METABASE_DB_PASSWORD. Use the metabase_users view for names.
```

Metabase shows every business record, including confidential accounts, to anyone who can log in to it: give Metabase accounts to Admins and Directors only.

### When a tender source breaks

1. Admin → Sources shows the error. Open the site in a browser: has the layout changed, or is the site down?
2. While it is broken, staff add tenders by hand (Tenders → "Add tender" or "Upload advert"). They go through the same AI scoring.
3. A layout change needs an adapter fix with a new fixture (see docs/ADAPTERS.md). A simple table listing can instead be set up as a `generic_table` source in the UI.
4. Disable a source you cannot fix (edit → untick Enabled) so it stops alerting, then restart `beat`.

## 5. Backups (NFR-08)

`infra/backup.sh` writes one archive per night into `$BACKUP_DIR/daily/` holding:

- `db.dump`: `pg_dump -Fc` of the whole database
- `files.tar`: the uploaded-files volume

It keeps 14 daily and 8 weekly (Sunday) copies. Put `BACKUP_DIR` on a **second disk**.

Install the nightly job (02:00 PKT):

```bash
sudo mkdir -p /mnt/backup/novu && sudo chown $USER /mnt/backup/novu
crontab -e
# add this line (set the server to Pakistan time first: sudo timedatectl set-timezone Asia/Karachi;
# Ubuntu's cron ignores CRON_TZ):
0 2 * * * cd /opt/novu && BACKUP_DIR=/mnt/backup/novu bash infra/backup.sh >> /mnt/backup/novu/backup.log 2>&1
```

Run one now with `make backup` (uses `BACKUP_DIR` from the environment). Copy the backup directory off-site regularly, for example with `rsync` to another office machine.

## 6. Restore

Run a test restore every month (NFR-08), ideally on a spare machine:

```bash
cd /opt/novu
ls -1t /mnt/backup/novu/daily/ | head          # pick an archive
make restore f=/mnt/backup/novu/daily/novu-2026-12-11T0200.tar.gz
# asks you to type RESTORE, then: stops app containers, pg_restore --clean, replaces files, starts again
curl -s http://localhost/api/v1/health
```

Then log in, open a knowledge-base item with an uploaded file and download it, and check the audit log for recent entries. Record the date and result of every restore test in the table below.

To restore onto a **new server**, follow section 1 (same `.env`, including the same `APP_SECRET_KEY`), run `make up` once so the volumes exist, then run `make restore`.

### Monthly restore test without stopping anything

`make restore-check f=<archive>` restores the archive into a **scratch** database (`novu_restore_check`) inside the postgres container, checks the schema version, compares every table's row count with the live database, counts the files, and drops the scratch database again. The live system keeps running and is never changed. It ends with `OK: … tables restored, … differ from live` (tables that changed since the backup was taken are listed) or `FAILED: <reason>` and exit code 1.

```bash
make restore-check f=$(ls -1t /mnt/backup/novu/daily/*.tar.gz | head -1)
```

Do this every month, and a full `make restore` on a spare machine at least twice a year.

| Date | Archive | Restored by | Result |
| --- | --- | --- | --- |
| 2026-12-13 | local dev backup (`backup.sh`, 38 MB) | build team, `restore-check.sh` with local PostgreSQL 16 | OK: 44 tables, 0 differ, 167 files, schema 0006 (Phase 5 test) |

### Performance check (NFR-09)

Run before go-live and after big changes, on the server or a copy of it. It never touches the real database:

```bash
make perf-seed     # creates database novu_perf with 50,000 tenders, 20,000 contacts, ...
make perf-check    # times 19 list and dashboard requests; every one must stay under 2 s
```

Drop it afterwards: `docker compose -f infra/docker-compose.yml --env-file .env exec postgres dropdb -U novu novu_perf`.

## 7. Upgrades

```bash
cd /opt/novu && git pull
make setup     # rebuilds images (keeps .env)
make up        # migrations run automatically on backend start
make metabase-user   # only if you use Metabase: re-grant read access to new tables
```

Take a backup before every upgrade.

## 8. Troubleshooting

| Symptom | Check |
| --- | --- |
| `/health` shows `workers.ok: false` | `docker compose ... ps`; `logs worker-default worker-ai` |
| `ai.gemini.ok: false` | Key set? `docker compose ... exec backend env \| grep GEMINI`. Key revoked or project has billing issues |
| Knowledge-base items stay `waiting_quota` | Embedding quota used; they are re-queued hourly and after the daily reset (midnight US Pacific time) |
| Tenders stay `waiting_quota` | Generation quota used; the hourly `tender_ai_pending` job re-queues them. Check Admin → AI usage |
| Tenders show `AI unavailable` | No working AI key. Add `GEMINI_API_KEY` / `GROQ_API_KEY`, restart, then "Run AI again" on the tender |
| A source fails with "robots.txt disallows" | The site now forbids crawling that page. Do not work around it; disable the source and add tenders by hand |
| No new tenders for days | Admin → Tender sources: check the last run and the job monitor; run it now and read the error |
| Login says too many attempts | Wait 15 minutes, or clear: `docker compose ... exec redis redis-cli --scan --pattern 'auth:attempts:*' \| xargs redis-cli del` |
| Unsubscribe link opens a wrong host | `APP_BASE_URL` in `.env` must be the public https address |
| Cookies not kept over plain HTTP | `COOKIE_SECURE=true` needs HTTPS; see section 1 |
