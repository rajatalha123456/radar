# Phase 2b report: private-sector signals, more regulators, KB coverage

Date: 2026-12-12. Scope: BRD Section 12, Phase 2b (SG-01 to SG-07, RW-08, SEC-05).

## Checks run

| Check | Result |
| --- | --- |
| Backend tests (`pytest`, real PostgreSQL + pgvector, no live web calls) | 364 passed (28 new) |
| Backend lint and types (`ruff check .`, `mypy app`) | Clean |
| Frontend types, lint, unit tests (`tsc`, ESLint, Vitest) | Clean; 37 unit tests passed |
| Frontend production build (`next build`) | Passed |
| End-to-end (Playwright, mock portal, regulator, news feed, company website and Gemini) | 28 passed, in each of the last two runs |

`make e2e` (the Docker stack) was not run, because Docker is not installed on the build machine (D-69). No AI call was made to the real Gemini or Groq APIs: the local keys are empty, so scoring quality on real news has not been checked.

## Requirements

| ID | Status | Notes |
| --- | --- | --- |
| SG-01 | Done, one gap | RSS and HTML list adapters on the polite fetcher. Two news feeds are enabled. No job board or directory with permissive terms was found (D-107). |
| SG-02 | Partly met in live data | All four signal types are supported. Seeded sources give only growth signals; website signals come from the checker; hiring and directory signals need a permitted source or hand entry. |
| SG-03 | Done | Monthly website check, and "Check now" on an account. |
| SG-04 | Done | `signal_score` task with prompt file, schema and knowledge-base excerpts. |
| SG-05 | Done, with a difference | A real signal that names a company links or creates its account. A signal with no company stays unlinked until a person links it. At score 70 or more: sector-owner alert and one task. |
| SG-06 | Done | Filters by sector, type, score, city and date; create opportunity, add to Product Lane list, dismiss with a reason. |
| SG-07 | Done | Hand entry with the same scoring. |
| RW-08 | Partly met | DRAP, PMDC, HEC, NEPRA and OGRA are enabled. PTA and MoITT (certificate cannot be verified) and FBR (list needs JavaScript) are seeded disabled (D-106). |
| SEC-05 | Done | Knowledge base → Coverage by sector. |

## Acceptance criteria (BRD Section 12, Phase 2b)

| Criterion | Result |
| --- | --- |
| At least 2 signal sources with permissive terms run on schedule with fixture-based tests | Met in tests. Both feeds are scheduled and parsed from saved fixtures, but neither has been crawled live on schedule yet, and "permissive" needs management's confirmation. |
| Website checker runs on all accounts with websites and records issues | Met in tests (mocked sites). A run takes at most 500 accounts; any left over wait for the next run or "Check now". |
| Signals are scored, linked to accounts, and those at 70+ alert the right sector owners | Met with scripted AI answers; not tried with a real model. A signal with no company name is not linked. |
| Signals inbox actions work end to end | Met (`frontend/e2e/05-signals.spec.ts`). |
| KB coverage report shows every active sector and flags sectors with no case studies | Met. |

## Needed from management

1. Confirm that the two news feeds (ProPakistani, TechJuice) and the five new regulator pages may be read automatically.
2. Name a job board or business directory NovuLabs has permission to read.
3. Decide whether PTA notices stay manual or PTA is asked to fix its certificate.
4. Still open from earlier phases: Punjab API use, and Sindh's site fix.
5. Provide free-tier Gemini and Groq keys (no billing linked) so scoring can be checked on real data.

Details: [ADAPTERS.md](../ADAPTERS.md), [DECISIONS.md](../DECISIONS.md) D-100 to D-107.
