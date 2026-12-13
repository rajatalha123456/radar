# Source adapters

Every external website the system reads is an adapter in `backend/app/adapters/<module>/` (BRD Section 13, rule 4). No site-specific code lives anywhere else. Adding a source must not need changes to core code (TR-01).

## Status

| Adapter key | Module | Source | Status |
| --- | --- | --- | --- |
| `ppra_epms` | tender | Federal PPRA, EPMS public tender list (`epms.ppra.gov.pk`) | Working. Seeded and enabled, hourly Mon–Sat 09:00–18:00 PKT, 06:00 and 14:00 on Sundays (D-78). |
| `kppra` | tender | Khyber Pakhtunkhwa PPRA (`kppra.gov.pk`) | Working. Seeded and enabled, same schedule. |
| `generic_table` | tender | Any public listing that is a plain HTML table | Working. Admins configure it in Admin → Sources, no code needed. |
| `generic_regulatory:sbp` | regulatory | State Bank of Pakistan circulars (`sbp.org.pk/circulars`) | Working. Seeded and enabled, daily 07:00 PKT. |
| `generic_regulatory:fmu` | regulatory | Financial Monitoring Unit circulars (`fmu.gov.pk`) | Working. Seeded and enabled, daily 07:00 PKT. |
| `generic_regulatory` | regulatory | Any regulator's public notice list (any industry: DRAP, PTA, NEPRA, HEC…) | Working. Configured in Admin → Sources → Regulators. |
| `generic_account_list` | account_list | Any public list of licensed institutions as an HTML table | Working. Configured in Admin → Sources → Account lists. |
| `generic_regulatory:drap` | regulatory | Drug Regulatory Authority (`dra.gov.pk`) | Working. Seeded and enabled, daily. |
| `generic_regulatory:pmdc` | regulatory | Pakistan Medical and Dental Council (`pmdc.pk`) | Working. Seeded and enabled, daily. |
| `generic_regulatory:hec` | regulatory | Higher Education Commission (`hec.gov.pk`) | Working. Seeded and enabled, daily. No dates on the list. |
| `generic_regulatory:nepra` | regulatory | NEPRA news (`nepra.org.pk`) | Working. Seeded and enabled, daily. |
| `generic_regulatory:ogra` | regulatory | OGRA public hearing notices (`ogra.org.pk`) | Working. Seeded and enabled, daily. |
| `generic_rss:propakistani` | signal | ProPakistani RSS feed | Working. Seeded and enabled, 08:00 and 16:00. |
| `generic_rss:techjuice` | signal | TechJuice RSS feed | Working. Seeded and enabled, 08:00 and 16:00. |
| `generic_rss` | signal | Any public RSS or Atom feed | Working. Admin → Sources → Signal sources. |
| `generic_signal_list` | signal | Any public job board, directory or news page that is plain HTML | Working. Configured by the Admin. None seeded. |
| — | regulatory | PTA (`pta.gov.pk`), MoITT (`moitt.gov.pk`) | Blocked: incomplete TLS certificate chain. Verification is not turned off. Seeded disabled. |
| — | regulatory | FBR SROs (`fbr.gov.pk/sros`) | Not crawlable: the list is loaded by script. Seeded disabled. |
| — | signal | PSX, PSEB member directory, Business Recorder, Dawn, Rozee | Not used: terms forbid it, or HTTP 403. See [Signal sources](#signal-sources-sg-01). |
| — | regulatory | SECP notifications (`secp.gov.pk`) | Blocked: HTTP 403 to our honest user agent. Seeded disabled, not worked around (C5). |
| — | regulatory | FATF publications (`fatf-gafi.org`) | Blocked: HTTP 403. Seeded disabled, not worked around (C5). |
| — | account_list | SBP lists of licensed banks, MFBs, DFIs, exchange companies | Not crawled: published as PDFs and changing pages. Load by CSV import (D-94). |
| — | tender | Sindh PPRA (`pprasindh.gov.pk`) | Blocked. See [Sindh](#sindh-pprasindhgovpk-blocked). |
| — | tender | Punjab PPRA (`eproc.punjab.gov.pk`, `ep.punjab.gov.pk`) | Blocked. See [Punjab](#punjab-blocked). |
| — | tender | Federal e-PADS (`eprocure.gov.pk`) | Not used. See [e-PADS](#federal-e-pads-eprocuregovpk-not-used). |
| — | tender | Balochistan PPRA | Not reachable when checked (2026-12-12). |

## Interface

Defined in `backend/app/adapters/base.py`:

```python
class BaseAdapter:
    key: str                      # e.g. "ppra_epms"
    module: str                   # "tender", later "regulatory", "directory", "account_list"
    name: str                     # shown in Admin → Tender sources
    config_help: dict[str, str]   # config keys the Admin can set, with help text

    def __init__(self, source, fetcher): ...          # source.base_url, source.config
    async def fetch_list(self, since: datetime | None) -> list[ListItem]: ...
    async def fetch_detail(self, item: ListItem) -> RawDocument: ...
    def parse(self, raw: RawDocument) -> ParsedItem: ...
```

Register an adapter with the `@register` decorator; `load_adapters()` imports every module under `app/adapters/` so the source registry can find it by `key`. A `ParsedItem` carries the tender fields, the page text and a list of `Attachment(url, kind, name)`.

All HTTP goes through `app/adapters/http.py` (`Fetcher`). Adapters never open their own connections.

## Rules every adapter follows (C5, NFR-05)

The `Fetcher` enforces these, so an adapter cannot skip them:

- Public pages only. Never log in, solve CAPTCHAs or get around paywalls.
- `robots.txt` is read (cached 24 hours) and respected. A disallowed URL raises `RobotsDisallowed` and the run fails visibly.
- At least `rate_limit_seconds` (minimum 3) between requests to the same host, tracked in Redis so parallel workers share the limit.
- Identify with `USER_AGENT` from `base.py`.
- HTML pages are cached for 12 hours so the same page is not requested twice. The crawler drops the cache entry of a detail page before checking it for a corrigendum.
- Responses over 25 MB are refused.
- TLS certificates are always verified. The only exception is an explicit certificate pin (`tls_pin_sha256` in the source config): the connection is accepted only if the server's certificate has exactly that SHA-256 fingerprint, checked before any request is sent. This is for a government site with a self-signed certificate, after a person has checked the certificate.
- Ship with fixture-based tests: saved HTML or PDF samples in `backend/tests/fixtures/<adapter_key>/`. Tests never call live websites.

## What the crawler does with the items (TR-02, TR-03)

`app/services/crawl_service.py` runs one source per job (`tender_crawl`, one beat entry per enabled source):

1. `fetch_list` → for each item, `fetch_detail` → `parse`.
2. Dedupe by a hash of the source reference, or of normalised title + agency + closing date when there is no reference.
3. New item: create the tender, link or create the agency account (TR-13), and download up to `max_attachments` (3) documents, but only when the title or text matches the IT keywords (Settings → `tender_radar.it_keywords`) or the source has `always_download_documents: true`. Text is extracted from the first 20 pages, with OCR for scanned pages.
4. Known item: compare the parsed fields with the stored snapshot. A changed closing or opening date, title, tender fee or bid security is a corrigendum (TR-11): logged in the timeline, and the owner and Bid Coordinators are alerted.
5. Record the run on the source (last run, status, error). After 3 empty runs in a row the Admins get one `source_health` alert (TR-14).

## Federal PPRA, EPMS (`ppra_epms`)

- **Pages used:** list `https://epms.ppra.gov.pk/public/tenders/active-tenders?page=N`, detail `/public/tenders/tender-details/<ref>`, documents `/pdf?file=...`. Public, no login.
- **Checked:** 2026-12-12. robots.txt is enforced at run time by the Fetcher. Terms of use were not found on the site; management should confirm (see DECISIONS.md, Phase 1 open questions).
- **List page:** a table of active tenders. Each row has the reference (`TS…E`), title, agency, closing date and time, and a link to the detail page. Pagination uses `?page=N`.
- **Detail page:** a label/value grid (`.detail-label`) with publication date, closing and opening date-time, procurement method, category, location and the advert PDF link. The page text given to the AI is built from these label lines, because the rest of the page is navigation.
- **Fields:** external_ref, title, agency_name, published_at, closing_at, opening_at, method, category, location, url, advert attachment.
- **Config:** `max_pages` (default 3), `procurement_category` (optional filter).
- **Fixtures:** `tests/fixtures/ppra_epms/list_page1.html` (3 real rows), `detail_TS0000082373E.html`, `advert_TS0000082373E.pdf` (text PDF).
- **Quirks:** dates are written like `Jan 18, 2027 13:00`; times without a date default to 23:59 for deadlines and 00:00 for publication dates (Pakistan time).

## Khyber Pakhtunkhwa PPRA (`kppra`)

- **Pages used:** list `https://kppra.gov.pk/activetenders`, next pages via the pagination link (`activetenders.php/?&sort=&order=&&p=N`), advert PDFs linked from each row. Public, no login.
- **Checked:** 2026-12-12. robots.txt is enforced at run time. Terms of use were not found on the site; management should confirm.
- **List page:** one row per tender with reference number, title, agency, publication and closing dates, and the advert link. Corrigenda appear in a hidden table `tr#item_temp_section_<ref>` under the row.
- **Detail:** there is no separate detail page; `fetch_detail` returns the listing data. `parse` applies the latest corrigendum closing date.
- **Fields:** external_ref, title, agency_name, published_at, closing_at, url (the advert), advert attachment.
- **Config:** `max_pages` (default 4). The seeded source sets `always_download_documents: true`, because KP adverts are usually scanned images (CamScanner), so the listing title alone says too little and the advert must be read with OCR.
- **Fixtures:** `tests/fixtures/kppra/list_page1.html` (refs 33681, 33677, 33674), `advert_33681_scanned.pdf`.

## Generic HTML table (`generic_table`)

For any public listing that is a plain HTML table. The Admin sets the config in Admin → Sources; each new generic source gets the key `generic_table:2`, `generic_table:3`, …

| Config key | Meaning |
| --- | --- |
| `list_url` | Path or URL of the listing page. |
| `row_selector` | CSS selector matching one tender row. |
| `fields` | Map of tender field → CSS selector relative to the row. Fields: `external_ref`, `title`, `agency_name`, `reference_no`, `category`, `location`, `published_at`, `closing_at`, `opening_at`. |
| `attachments` | Map of kind (`advert`, `document`) → selector ending in `::attr(href)`. |
| `detail_url` | Optional selector for the tender's own page link. |
| `required_field` | Rows without this field are skipped (default `external_ref`). |
| `required_pattern` | Optional regex the required field must match (skips header and nested rows). |
| `next_page` | Optional selector for the next-page link. |
| `max_pages` | Listing pages per run (default 3). |
| `tls_pin_sha256` | Only for a site with a self-signed certificate (see the rules above). |

Add `::attr(name)` to any selector to read an attribute instead of the text. Example: the docstring in `app/adapters/tenders/generic_table.py`; `tests/test_adapters.py` runs it against the KPPRA fixture.

## Generic regulator notices (`generic_regulatory`)

For a regulator's public list of circulars or notices, in any industry (RW-01, RW-07). Each new source gets the key `generic_regulatory:2`, `generic_regulatory:3`, … The source's **sectors** are given to every item it finds, and its **account types** are used when the AI names no account type we know (D-84).

| Config key | Meaning |
| --- | --- |
| `regulator` | Short name shown on items, for example `SBP`, `DRAP`. |
| `list_url` | Path or URL of the list page (a query string is kept). |
| `row_selector` | CSS selector matching one notice. |
| `fields` | Map of field → selector relative to the row: `title`, `url`, `ref_no`, `published_at`, `category`. |
| `required_field`, `required_pattern` | Skip rows without this field (default `title`) or not matching the regex. |
| `attachments` | Selector (ending `::attr(href)`) for documents on the list row. |
| `fetch_detail` | `true` to open each notice's page for its text and documents. |
| `detail_text` | Selector of the notice text on that page. |
| `detail_attachments` | Selector for documents on that page (default every `a[href$='.pdf']`). |
| `next_page`, `max_pages` | Paging (default 1 page). |
| `carry_down` | Fields written once for a group of rows (a date cell with rowspan): later rows inherit them. |
| `max_items` | Newest notices read per run (default 50). There is no date cut-off; notices already stored are skipped (D-97). |

Up to 2 documents per notice are downloaded and their text extracted (with OCR for scans).

### SBP circulars (`generic_regulatory:sbp`)

`https://www.sbp.org.pk/circulars/index.asp`: one `div.publication-box-new` per circular (title link, department, date). The detail page has the text in `.circular-body` and the PDF and annexures under `.related-links`. Sectors: Banking and Fintech. Account types: bank, microfinance bank, DFI, exchange company. Fixtures: `backend/tests/fixtures/sbp/`.

### FMU circulars (`generic_regulatory:fmu`)

`https://www.fmu.gov.pk/circulars-notifications/fmu-circulars/`: a table, one row per circular with its number, title and PDF links in the second cell (`td:nth-child(2) li a`). Rows without a number are skipped (`required_field: ref_no`, pattern `\d`). Fixture: `backend/tests/fixtures/fmu/circulars.html`.

### SECP and FATF (blocked)

Both answered HTTP 403 to the honest user agent on 2026-12-12. Under C5 we do not change the user agent or work around a block. Both are seeded disabled with a note. Notices can be added by hand (Regulatory → "Add notice").

### Other regulators (RW-08)

Checked on 2026-12-12 with the honest user agent. None of the enabled sites publishes terms that forbid automated reading; **management should confirm this list**. Fixtures are under `backend/tests/fixtures/<key>/`.

| Source | List page and structure | Sectors / account types |
| --- | --- | --- |
| DRAP | `/category/news_updates/regulatory_updates/` (WordPress): one `article`; title and link `h2.entry-title a`, date `time.entry-date`. The post page has the text in `div.entry-content` and PDF links. | Healthcare and Pharma / pharma company |
| PMDC | `/home/PublicAnnouncement`: one `div.announcements_content`; title `h1`, date `p.postdate` (dd/mm/yyyy), PDF links `li a`. | Healthcare, Education / hospital, university |
| HEC | `/english/HECAnnouncements/Pages/Announcements.aspx`: one `li.card.card-info-listing`; title `div.desc`, link `a.read-more-arrow`, text `div.ms-rtestate-field`. No dates. | Education / university |
| NEPRA | `/news.php`: a table with the date written once per group of rows (dd-mm-yyyy). Cells are counted from the end and the date is carried down (`carry_down`). | Energy and Utilities / utility |
| OGRA | `/public-hearing-notices`: one `li.dd-item`; title and date in `div.dowload-title p`, document `a.download-pdf`. | Energy and Utilities / utility |

PTA and MoITT send an incomplete certificate chain, so the certificate cannot be verified; FBR's SRO list is filled by JavaScript. All three are seeded disabled with a note, and their notices can be added by hand.

## Signal sources (SG-01)

Only sources whose terms allow automated reading are enabled. No LinkedIn.

| Site | Checked 2026-12-12 | Result |
| --- | --- | --- |
| ProPakistani (`propakistani.pk/feed/`) | Public RSS; robots.txt allows; only a privacy policy, no terms against it | Enabled |
| TechJuice (`techjuice.pk/feed/`) | Same | Enabled |
| Business Recorder, Dawn | Terms allow personal, non-commercial use only | Not used |
| PSX | Terms prohibit robots and spiders | Not used |
| PSEB member directory (`techdestination.com`) | Terms forbid copying without consent | Not used |
| Rozee | HTTP 403 | Not used, not worked around (C5) |

No job board or business directory with permissive terms was found, so hiring and directory signals currently come from hand entry or from a source the Admin adds after checking its terms.

### Feed adapter (`generic_rss`)

Config: `feed_url`, `signal_type` (hiring, website, growth, directory, news), `source_name`, `include_keywords`, `exclude_keywords` (whole words; a trailing `*` matches a prefix), `max_items` (default 30). Only the headline, summary and categories are stored; articles are not downloaded. Feeds containing a DTD or entity declarations are refused.

### List adapter (`generic_signal_list`)

Like the regulator adapter, with fields `title`, `url`, `company`, `city`, `published_at`, plus `include_keywords`.

### Website checker (SG-03)

The monthly `website_check` job (and "Check now" on an account) makes one request to the home page of each account that has a website: HTTPS, load time over 3 s, mobile viewport tag, latest copyright year and outdated technology. robots.txt is respected. Problems create one signal per account per month.

## Generic account list (`generic_account_list`)

For a public HTML table of licensed institutions (AM-01). Config: `regulator`, `list_url`, `row_selector`, `fields` (`name` required; `website`, `city`, `phone`, `email`, `type`), `next_page`, `max_pages`. Each row becomes an account (or fills empty fields of an existing one, D-86), with the source's first account type, its sectors and the regulator.

Phase 4 (PL-02): add `"product_kb_id": <id of a KB Product item>` to the config and each listed company is also added to that product's Product Lane lead list (source "directory"), once per company.

## Sindh, `pprasindh.gov.pk` (blocked)

Checked 2026-12-12. The site serves a self-signed certificate for `CN=localhost`, expiring 2026-07-22 (SHA-256 `6995ea3ce2e0261c57306e31477b42e74e1ae67cfcf1f756125f85b26bd8080b`). With management's approval the certificate was fetched once and pinned, and the pin mechanism (`tls_pin_sha256`) was built for this. But every HTTPS request, even over the pinned connection, gets `400 Bad Request` from nginx. No tender data can be read, so no adapter was written. When the site is fixed, a `generic_table` source (with the pin if the certificate is still self-signed) or a small adapter can be added.

## Punjab (blocked)

Checked 2026-12-12. `eproc.punjab.gov.pk` fails the TLS handshake ("record layer failure"), also with legacy renegotiation allowed. `ep.punjab.gov.pk` is an Angular single-page app that loads tenders from an internal API; reading that API is not a public page and was not used. **Management decision pending** on whether the API may be used (DECISIONS.md D-47). Until then, Punjab tenders are added by hand.

## Federal e-PADS, `eprocure.gov.pk` (not used)

A single-page app backed by an internal API, like Punjab. Federal tenders are covered by the EPMS list above.

## Adding a source, step by step

**First, for every new site** (C5, NFR-05): open its terms of use and `robots.txt`. Do not add it if the terms forbid automated reading, the pages need a login or CAPTCHA, or the site answers 403 to our user agent. Write the check date in the status table above.

**A. No code (most sites).** If the site lists tenders, notices or news as a plain HTML table, a repeated block or an RSS feed:

1. Admin → Sources → choose the tab (Tender, Regulatory, Signal, Account list) → **Add source**.
2. Pick the generic adapter: `generic_table` (tenders), `generic_regulatory` (notices), `generic_rss` or `generic_signal_list` (signals), `generic_account_list` (licensed-institution lists).
3. Base URL = the site's address. Fill the config from the tables in this file. Find the CSS selectors with the browser's "Inspect" tool: one selector that matches each row, then one per field inside the row.
4. Set the sectors (and account types for regulators), the schedule and the rate limit (at least 3 s). Save with Enabled unticked.
5. Click **Run now**. Admin → Job monitor shows what was found; Admin → Sources shows the error if any. Check a few items against the website, fix the selectors, run again.
6. When the items look right, tick Enabled and restart `beat` (RUNBOOK section 4).

**B. A code adapter** (when the site needs paging rules, PDF parsing or detail pages that the generic adapters cannot handle):

1. Save sample pages first: the list page and one or two detail pages (and a PDF advert if the site has them) under `backend/tests/fixtures/<adapter_key>/`. Tests use only these files.
2. Copy the closest adapter (`app/adapters/tenders/kppra.py` is a small example) to `app/adapters/<module>/<adapter_key>.py`. Set `key`, `module`, `name` and `config_help`, keep the `@register` decorator, and implement `fetch_list`, `fetch_detail` and `parse` with the `Fetcher` you are given (never your own HTTP client).
3. Add tests to `backend/tests/test_adapters.py` that parse the saved fixtures (see the `test_kppra_*` tests) and check every field you extract.
4. Run `make test` and `make lint`. The adapter appears in Admin → Sources → Add source on the next start; continue with A.4 above.
5. Document it here (next section).

## Documenting a new adapter

Add a row to the status table and a section with: the source URL and the pages used, the date its terms of use and robots.txt were checked, the list and detail page structure, the fields extracted, the fixtures saved, and known quirks (scanned PDFs, Urdu text, pagination).

## Company websites for research briefs (Phase 3, AA-02)

Not an adapter: when an inquiry arrives, `brief_service` reads the company's public home page and at most one "About" page on the same site, with the polite fetcher (honest user agent, robots.txt, at least 3 s per host, cached 12 hours). Nothing behind a login is read. Because the address comes from a public form, only public `http`/`https` addresses on ports 80 and 443 are fetched and every redirect is re-checked; loopback, private, link-local and reserved addresses are refused (D-113). A site that refuses or fails is noted in the brief ("Website not read: …") and the brief is written from the inquiry alone.

## Lead websites for Product Lane enrichment (Phase 4, PL-03)

Not an adapter: "Enrich" on a lead reads the company's own public home page and at most one same-site Contact page with the polite fetcher (honest user agent, robots.txt, at least 3 s per host) and the same public-address guard as research briefs. It keeps the page description and the e-mail addresses and Pakistani phone numbers published there; placeholder addresses are dropped and no address is guessed. A found address becomes a contact only when a user clicks "Add as contact"; its data source is the page it came from. No directory, social network or data broker is read.
