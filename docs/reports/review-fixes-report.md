# Consolidated review fixes: report (2026-12-13)

For management. No new features. All four fixes are done and committed; nothing has been pushed.

## What was asked and what was done

| # | Fix | Result | Commit |
| --- | --- | --- | --- |
| 1 | Self-contained e2e | Each run has its own run ID, database, Redis, mock server and app servers, and removes them afterwards | 73c1542 |
| 2a | Confidential data never reaches AI; Redactor | Proved by tests, including Groq transcription. **One gap found and fixed:** the research brief ignored a confidential *opportunity*. CNIC numbers are now redacted too | 8d77d67 |
| 2b | Forced password change; no default passwords | Seeded and Admin-set passwords must be replaced at first login. Production refuses default or short admin passwords | 4684fc4 |
| 3 | Outreach safety | With sending off, SMTP is never reached. With it on, approval, daily limit, window, unsubscribe and suppression all hold. No gap found | 3595a13 |
| 4 | `docs/DEPLOYMENT.md` | Server install, HTTPS, first admin, keys, backups, restore test, two-week pilot checklist. **Two bugs found and fixed:** the backup scripts would have failed on a real server, and Ubuntu cron ignores the time zone setting used | 7692858 |

## Test results

| Check | Result |
| --- | --- |
| Backend tests | 479 passed, 0 failed; 89% coverage |
| ruff, mypy, TypeScript, ESLint | clean |
| Frontend unit tests | 57 passed |
| End-to-end (fresh build and stack) | 42 passed |
| Python dependency audit (pip-audit) | no known vulnerabilities |

## Not verified

- DEPLOYMENT.md, the Docker files and the fixed backup scripts have not been run on a real Ubuntu server or with Docker (neither is available on the build machine). The first installation is the test.
- AI, SMTP and the crawlers were tested against mocks, not live services or real keys.

## Decisions needed

1. **The GitHub repository is public**, so Phase 5 and these fixes were not pushed. Phases 0 to 4 are already public. Make it private (GitHub → Settings → Danger Zone → Change visibility), then approve the push.
2. The open questions of Phases 3, 4 and 5 in DECISIONS.md are still unanswered.
