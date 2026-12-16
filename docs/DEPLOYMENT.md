# Deployment and pilot guide

For the NovuLabs IT lead: a fresh Ubuntu server to a running, backed-up system, ready for the 4–6 week pilot in [PILOT-PLAN.md](PILOT-PLAN.md). Daily operation is in [RUNBOOK.md](RUNBOOK.md). Replace `deals.novulabs.net` with your name.

> These steps have not yet been run on a real Ubuntu server with Docker (the build machine has neither). Treat the first installation as a test: note anything that differs and correct this file.

## 0. Chosen server

**Server: `[TO CONFIRM by management]`.** Fill in this table once the server is chosen; the rest of this guide works for any of the options below.

| Item | Value |
| --- | --- |
| Option chosen | `[TO CONFIRM]` (A, B or C below) |
| Machine / provider | `[TO CONFIRM]` |
| CPU, RAM, disk | `[TO CONFIRM]` (minimum 2 cores, 4 GB, 50 GB SSD) |
| CPU architecture | `[TO CONFIRM]` (x86-64 or ARM64) |
| Public name | `[TO CONFIRM]`, for example `deals.novulabs.net` |
| Backup location | `[TO CONFIRM]`, a second disk or mount, plus a copy on another machine |
| Who has SSH access | `[TO CONFIRM]` |

| Option | What changes in this guide |
| --- | --- |
| A. Office machine, reachable from the internet (static IP, ports 80 and 443 forwarded) | Nothing: follow every step. The office router must forward 80 and 443 only |
| B. Office machine, internal only, reached over WireGuard | Step 3, "Internal-only server": `SITE_ADDRESS=:80`, `COOKIE_SECURE=false`, no public DNS. The website form (AA-01) then cannot post to the server: use e-mail parsing of the inquiry mailbox instead |
| C. Free-tier cloud VM | Use a provider and VM shape that stay free without a payment method being charged (constraint C1); check the provider's free-tier terms first. Open only 22, 80 and 443 in the provider's firewall as well as `ufw`. On an ARM64 VM all images used (`pgvector/pgvector:pg16`, `redis:7`, `caddy`, Python and Node bases) have ARM64 builds; build on the VM itself |

## 0.1 Before you start

| Need | Detail |
| --- | --- |
| Server | Ubuntu 24.04 LTS, 2+ CPU cores, 4+ GB RAM, 50+ GB SSD |
| Backup disk | A second disk or mount, for example `/mnt/backup` |
| DNS | An `A` record for `deals.novulabs.net` pointing at the server |
| Accounts | Google AI Studio and Groq, **without any billing account or payment method**; one mailbox for notifications |
| Code | Access to the repository. It is **private**: add a read-only deploy key (below) |

## 1. Prepare the server

```bash
sudo apt-get update && sudo apt-get -y upgrade
sudo apt-get install -y make git ufw
sudo timedatectl set-timezone Asia/Karachi        # cron uses the server's time zone

# Firewall: SSH and the web only. Database and Redis are never published.
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
sudo ufw enable

# Docker Engine and the compose plugin
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker
```

## 2. Get the code and configure

```bash
sudo mkdir -p /opt/novu && sudo chown $USER /opt/novu
# Read-only deploy key: add the printed public key under the repository's Settings → Deploy keys
ssh-keygen -t ed25519 -N "" -f ~/.ssh/novu_deploy -C "novu-deploy"
cat ~/.ssh/novu_deploy.pub
GIT_SSH_COMMAND="ssh -i ~/.ssh/novu_deploy" git clone <repository-ssh-url> /opt/novu && cd /opt/novu
git config core.sshCommand "ssh -i ~/.ssh/novu_deploy"
cp .env.example .env && chmod 600 .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # APP_SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # POSTGRES_PASSWORD
nano .env
```

Set at least:

| Variable | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `APP_SECRET_KEY` | the first generated string |
| `POSTGRES_PASSWORD` | the second generated string |
| `SITE_ADDRESS` | `deals.novulabs.net` |
| `APP_BASE_URL` | `https://deals.novulabs.net` |
| `COOKIE_SECURE` | `true` |
| `ADMIN_EMAIL` | the first administrator's address |
| `ADMIN_PASSWORD` | **leave empty** (a random one is printed once), or 12+ characters of your own |
| `OUTREACH_SENDING_ENABLED` | `false` (keep it for the whole pilot) |

In production the system refuses to start with the example `APP_SECRET_KEY`, and with an `ADMIN_PASSWORD` that is a known default or shorter than 12 characters.

Keep a copy of `.env` in a password manager. **Backups do not contain it**, and a restore needs the same `APP_SECRET_KEY`.

## 3. Start with HTTPS

```bash
make setup     # builds the images (first time: several minutes)
make up
docker compose -f infra/docker-compose.yml --env-file .env ps
curl -s https://deals.novulabs.net/api/v1/health | python3 -m json.tool
```

Caddy gets and renews a Let's Encrypt certificate automatically once DNS points at the server and ports 80 and 443 are open. If the certificate fails, check `make logs` for `caddy`.

`db`, `redis` and `workers` must be `ok`. `ai` stays unhealthy until the keys in step 5 are set.

**Internal-only server (VPN):** set `SITE_ADDRESS=:80`, `COOKIE_SECURE=false` and reach it over WireGuard only. Never use this on the public internet.

## 4. First administrator

1. If `ADMIN_PASSWORD` was empty, read the one-time password:
   `docker compose -f infra/docker-compose.yml --env-file .env logs backend | grep -i password`
2. Sign in at `https://deals.novulabs.net`. The system **requires a new password at once**; nothing else works until it is changed. If you set `ADMIN_PASSWORD`, remove it from `.env` now (it is only used to create the account).
3. **My profile → Two-factor authentication**: switch it on.
4. **Admin → Users**: add one account per person with the right roles. The password you type is temporary: each person must replace it at first login. Give it to them in person or by phone, not by e-mail.
5. Create a second Administrator so one lost phone does not lock you out.

## 5. Real keys

Add to `.env`, then `make up`:

| Variable | Where it comes from |
| --- | --- |
| `GEMINI_API_KEY` | aistudio.google.com/apikey, in a project **with no billing account** |
| `GROQ_API_KEY` | console.groq.com/keys, **no payment method** |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | the notification mailbox |
| `TELEGRAM_BOT_TOKEN` | optional, from @BotFather |
| `INQUIRY_WEBHOOK_SECRET` | optional, `openssl rand -hex 32` (website form) |

Then compare the limits shown for your projects in Google AI Studio (Rate limits) and the Groq console (Settings → Limits) with **Admin → Settings → ai → limits**, and correct them there (D-182: Google no longer publishes per-model free numbers). Check that the Groq models in **Admin → Settings → ai → models** are still listed on Groq's models page. Then run **Admin → AI usage → Run test** and **Admin → Settings → Send a test notification**.

Free AI tiers may use the data they receive. Keep the *confidential* flag on sensitive accounts and opportunities: those are not sent to the AI.

## 6. Backups

```bash
sudo mkdir -p /mnt/backup/novu && sudo chown $USER /mnt/backup/novu
cd /opt/novu && BACKUP_DIR=/mnt/backup/novu make backup     # one now, to see it work
crontab -e
```

Add this line (02:00, server time = Pakistan time):

```
0 2 * * * cd /opt/novu && BACKUP_DIR=/mnt/backup/novu bash infra/backup.sh >> /mnt/backup/novu/backup.log 2>&1
```

The next morning, check `backup.log` ends in `done` and a new file is in `daily/`. Copy the backup directory to a second machine regularly (for example with `rsync`).

## 7. Restore test

Do this **before the pilot starts**, then monthly.

```bash
cd /opt/novu
make restore-check f=$(ls -1t /mnt/backup/novu/daily/*.tar.gz | head -1)
```

It restores into a scratch database, compares row counts and files, then removes the scratch copy. The live system is not touched. It must end with `OK:`. Record the date and result in the table in RUNBOOK section 6.

Twice a year also do a full `make restore` on a spare machine (RUNBOOK section 6).

## 8. Ready for the pilot

The pilot itself (users, daily and weekly work, data to load, metrics, report) is in [PILOT-PLAN.md](PILOT-PLAN.md). **Outreach stays disabled** (`OUTREACH_SENDING_ENABLED=false`) for the whole pilot. Sequences may be written, approved and run; every message is only stored as *simulated*.

### Week 0 checklist

- [ ] HTTPS works; health shows `db`, `redis`, `workers`, `ai` all `ok`
- [ ] Every user has signed in and changed their password; Admins use two-factor
- [ ] No shared accounts; roles match the BRD Section 4 matrix
- [ ] `OUTREACH_SENDING_ENABLED=false` confirmed in `.env`
- [ ] Sample data removed or replaced; knowledge base loaded as in PILOT-PLAN.md Section 5
- [ ] Tender and signal sources enabled one by one, after checking each site's terms and robots.txt (ADAPTERS.md)
- [ ] First backup made and restore test `OK:`
- [ ] Alert e-mail works: Admin → Mailboxes → **Send test e-mail to me** (RUNBOOK section 3); `info@` mailbox **Test connection** is green
- [ ] Every pilot user pressed **Send test alert** in My profile and got a green line for each channel they use (ENG-06)
- [ ] Uptime check installed in cron and tested by stopping the API for 10 minutes (RUNBOOK, Uptime check; ENG-07)
- [ ] Data-safety check run with the production `.env`: no FAIL; report saved in `docs/pilot/` (RUNBOOK, Data-safety check; ENG-08)
- [ ] A named owner for the daily check and one for user feedback

The daily Admin check and the weekly work per role are in PILOT-PLAN.md Section 4.

### Before going live after the pilot

- [ ] Pilot report reviewed and decision recorded (PILOT-PLAN.md Section 8)
- [ ] Before any real outreach: approved mailboxes and daily limits, SPF, DKIM and DMARC set for the sending domain, simulated messages reviewed. Only then may `OUTREACH_SENDING_ENABLED=true` be set (RUNBOOK, Outreach).

## 9. Updating

```bash
cd /opt/novu
make backup BACKUP_DIR=/mnt/backup/novu
git pull
make setup && make up          # database migrations run automatically
curl -s https://deals.novulabs.net/api/v1/health
```

If an update goes wrong, check out the previous version (`git checkout <commit>`), rebuild, and restore the backup taken just before.
