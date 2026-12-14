// Local stand-in for the outside world during end-to-end tests, so no test touches the internet:
//   /portal/tenders       a public tender listing (an HTML table read by the generic_table adapter)
//   /portal/advert.pdf    the advert PDF (a saved PPRA fixture)
//   /regulator/notices    a regulator's notice list (generic_regulatory); ?type=&sector= are echoed
//                         into the notice text so the fake AI can name this run's account type
//   /regulator/notice/N   a notice page
//   /regulator/licensed   a public list of licensed institutions (generic_account_list)
//   /signals/feed.xml     a business news feed (generic_rss) about one company per run
//   /signals/company      that company's outdated home page (website check)
//   /robots.txt           allows everything
//   /gemini/v1beta/...    the Gemini REST API: generateContent, batchEmbedContents, model list
//   /groq/openai/v1/...   Groq: chat/completions (the fallback LLM) and audio/transcriptions
//   /meta                 the run id, so tests can find the tenders this run created
//
// Start: node e2e/mock-server.mjs (port E2E_MOCK_PORT, default 4010). The stack under test must
// use GEMINI_API_KEY=<anything> and GEMINI_BASE_URL=http://<this host>:4010/gemini/v1beta.

import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.E2E_MOCK_PORT ?? 4010);
const RUN = process.env.E2E_RUN ?? String(Date.now()).slice(-8);
const ADVERT = readFileSync(resolve(here, "../../backend/tests/fixtures/ppra_epms/advert_TS0000082373E.pdf"));

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function pkDate(daysFromNow) {
  const d = new Date(Date.now() + daysFromNow * 86_400_000 + 5 * 3_600_000); // Pakistan time
  return `${String(d.getUTCDate()).padStart(2, "0")}-${MONTHS[d.getUTCMonth()]}-${d.getUTCFullYear()}`;
}

// Two IT tenders (scored, the first is the main test subject) and one civil-works tender.
export const TENDERS = [
  { ref: `E2E-${RUN}-1`, title: `Core banking software and digital channels E2E-${RUN}`, agency: "Bank of Khyber", closes: 12 },
  { ref: `E2E-${RUN}-2`, title: `HR management information system E2E-${RUN}`, agency: "Khyber Pakhtunkhwa Revenue Authority", closes: 25 },
  { ref: `E2E-${RUN}-3`, title: `Construction of boundary wall E2E-${RUN}`, agency: "Communication and Works Department", closes: 18 },
];

function listingHtml() {
  const rows = TENDERS.map(
    (t) => `<tr><td>${t.ref}</td><td>${t.title}</td><td>${t.agency}</td><td>${pkDate(-1)}</td>
      <td>${pkDate(t.closes)}</td><td><a href="/portal/advert.pdf?ref=${t.ref}">Advert</a></td></tr>`,
  ).join("\n");
  return `<!doctype html><html><head><title>E2E tender portal</title></head><body>
    <h1>Active tenders</h1>
    <table id="tenders"><thead><tr><th>Ref</th><th>Title</th><th>Agency</th><th>Published</th>
    <th>Closing</th><th>Advert</th></tr></thead><tbody>${rows}</tbody></table></body></html>`;
}

function isoDate(daysFromNow) {
  return new Date(Date.now() + daysFromNow * 86_400_000).toISOString().slice(0, 10);
}

// A non-finance regulator (Phase 2, RW-07): two notices; the first sets a compliance deadline.
export const NOTICES = [
  { ref: `E2E-REG-${RUN}-1`, title: `Serialisation and track-and-trace for medicines E2E-${RUN}`, deadline: 20 },
  { ref: `E2E-REG-${RUN}-2`, title: `Updated fee schedule for licence renewals E2E-${RUN}`, deadline: null },
];
export const INSTITUTIONS = [`E2E Pharma Alpha ${RUN}`, `E2E Pharma Beta ${RUN}`];

function noticesHtml(query) {
  const rows = NOTICES.map(
    (n, i) => `<tr><td>${n.ref}</td><td><a href="/regulator/notice/${i + 1}${query}">${n.title}</a></td><td>${pkDate(-1)}</td></tr>`,
  ).join("\n");
  return `<!doctype html><html><body><h1>Notices</h1><table id="notices"><tbody>${rows}</tbody></table></body></html>`;
}

function noticeHtml(n, params) {
  const deadline = n.deadline === null ? "" : `<p>All licensed units must comply by ${isoDate(n.deadline)}.</p>`;
  return `<!doctype html><html><body><div class="notice-body"><h1>${n.title}</h1>
    <p>Reference ${n.ref}. Every licensed manufacturer must print a serial code on each pack and report it
    to the central track-and-trace system.</p>${deadline}
    <p>Applies to: ${params.get("type") ?? "unknown"}. Sector: ${params.get("sector") ?? "unknown"}.</p></div></body></html>`;
}

function licensedHtml() {
  const rows = INSTITUTIONS.map((name) => `<tr><td>${name}</td><td>Lahore</td></tr>`).join("\n");
  return `<!doctype html><html><body><table id="licensed"><tbody>${rows}</tbody></table></body></html>`;
}

// Private-sector signals (Phase 2b): one news item and one old-fashioned company website.
export const COMPANY = `E2E Foods ${RUN}`;

function feedXml() {
  const base = `http://127.0.0.1:${PORT}/signals`;
  return `<?xml version="1.0"?><rss version="2.0"><channel><title>E2E business news</title>
    <item><title>${COMPANY} announces two new plants</title><link>${base}/news/${RUN}</link>
    <pubDate>${new Date().toUTCString()}</pubDate>
    <description>The food maker is expanding its factory network in Lahore.</description></item>
    </channel></rss>`;
}

const OLD_SITE = `<!doctype html><html><head><meta name="generator" content="WordPress 4.9"></head>
  <body><h1>Welcome</h1><p>Copyright 2016</p></body></html>`;

// ------------------------------------------------------------------ fake Gemini answers
function bowVector(text, dim) {
  const vec = new Array(dim).fill(0);
  for (const token of text.toLowerCase().split(/[^a-z0-9]+/)) {
    if (token.length < 3) continue;
    let h = 0;
    for (const ch of token) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    vec[h % dim] += 1;
  }
  if (vec.every((v) => v === 0)) vec[0] = 1;
  return vec;
}

const IT_WORDS = /software|system|digital|portal|application|ERP|banking|information/i;

// Phase 3: the inquiring company and what the mock "call" said.
export const BANK = `E2E Bank ${RUN}`;
export const TRANSCRIPT = "Assalam o alaikum. We need a goAML reporting module linked to Temenos T24. Budget is approved.";

function answer(schema, system, prompt) {
  const props = Object.keys(schema?.properties ?? {});
  // Phase 4: outreach first line, reply classification, content drafts.
  if (props.includes("first_line")) {
    return { first_line: "Your recent expansion caught our attention.", confidence: 0.7 };
  }
  if (props.includes("category") && props.includes("suggested_reply")) {
    const interested = /interested|demo|call me|sounds good/i.test(prompt);
    return {
      category: interested ? "interested" : "other",
      confidence: 0.8,
      reason: interested ? "Asks for a demo." : "Unclear.",
      suggested_reply: interested ? "Thank you. Would Tuesday at 11:00 suit you for a short demo?" : "",
    };
  }
  if (props.includes("hashtags")) {
    const source = prompt.match(/Title: (.+)/)?.[1] ?? "our latest work";
    return {
      title: `Update: ${source}`.slice(0, 200),
      body: `Draft based on ${source}. What it means for organisations in Pakistan, and what to do next.`,
      hashtags: ["Compliance", "Pakistan"],
      call_to_action: "Get in touch to discuss what this means for you.",
    };
  }
  if (props.includes("company_summary")) {
    const company = prompt.match(/Company: (.+)/)?.[1] ?? "the company";
    const kbIds = [...prompt.matchAll(/\[(kb:[0-9a-f-]+:\d+)\]/g)].map((m) => m[1]).slice(0, 1);
    return {
      company_summary: `${company} is a mid-sized bank looking for compliance software.`,
      sector: "banking-fintech",
      account_type: null,
      likely_needs: ["goAML reporting", "Core banking integration"],
      matching_offers: kbIds.map((kb_id) => ({ kb_id, offer: "Compliance case study", why: "Same regulator" })),
      history_summary: "",
      questions_to_ask: ["Which core banking system do you use?"],
      confidence: 0.7,
    };
  }
  if (props.includes("pain_points")) {
    return {
      summary: "The bank wants goAML reporting linked to its core banking system.",
      pain_points: ["Manual STR reporting takes two days"],
      scope: ["goAML XML export", "Case management"],
      integrations: [/T24/.test(prompt) ? "Temenos T24" : "Core banking"],
      compliance_needs: ["SBP AML/CFT regulations"],
      budget_signals: ["Budget approved"],
      timeline: "Before June",
      stakeholders: [],
      open_questions: ["Number of users"],
      next_steps: ["Send proposal"],
    };
  }
  if (props.includes("work_breakdown")) {
    const roles = (prompt.split("Rate card roles")[1] ?? "")
      .split("\n")
      .filter((l) => l.startsWith("- "))
      .map((l) => l.slice(2).trim())
      .filter((r) => r && !r.startsWith("("));
    const role = (i) => roles[i] ?? roles[0] ?? "Solution Architect";
    return {
      executive_summary: "NovuLabs proposes a goAML reporting module integrated with the bank's core banking system.",
      understanding_of_needs: "Manual STR reporting is slow and error-prone.",
      solution: "A reporting module that reads core banking data and produces goAML XML.",
      scope_and_deliverables: ["goAML XML export", "Case management screens"],
      work_breakdown: [
        { phase: "Design", task: "Architecture and data mapping", role: role(0), hours: 40 },
        { phase: "Build", task: "Export module and screens", role: role(1), hours: 120 },
      ],
      timeline: [
        { phase: "Design", weeks: 2 },
        { phase: "Build", weeks: 6 },
      ],
      team: [{ role: role(0), responsibility: "Design" }],
      assumptions: ["The bank provides test data"],
      commercials: "50% on signing, 50% on go-live.",
      support_model: "Three months of support included.",
      kb_citations: [],
    };
  }
  if (props.includes("is_signal")) {
    const company = prompt.match(/Company: (.+)/)?.[1] ?? prompt.match(/E2E Foods \d+/)?.[0] ?? null;
    const website = /Signal type: website/.test(prompt);
    return {
      is_signal: true,
      company,
      city: "Lahore",
      sector: "manufacturing",
      account_type: null,
      likely_need: website ? "website redesign" : "ERP",
      opportunity_score: website ? 55 : 82,
      reason: website ? "The website is old." : "Two new plants need one system to run them.",
      opening_line: "Congratulations on the expansion.",
      matched_capabilities: [],
      confidence: 0.8,
    };
  }
  if (props.includes("opportunity_score")) {
    const type = prompt.match(/Applies to: ([a-z0-9-]+)/)?.[1];
    const sector = prompt.match(/Sector: ([a-z0-9-]+)/)?.[1];
    const deadline = prompt.match(/comply by (\d{4}-\d{2}-\d{2})/)?.[1];
    const serialisation = /track-and-trace/i.test(prompt) && Boolean(deadline);
    return {
      summary: serialisation
        ? "Licensed manufacturers must serialise every pack and report codes to the national track-and-trace system."
        : "The regulator has updated its licence renewal fees.",
      what_changed: serialisation ? ["Serial codes on each pack", "Reporting to a central system"] : ["New fee table"],
      affected_account_types: type ? [type] : [],
      sectors: sector ? [sector] : [],
      deadlines: deadline ? [{ date: deadline, description: "Serialisation in place" }] : [],
      opportunity_score: serialisation ? 82 : 20,
      reason: serialisation ? "Manufacturers need software to generate and report serial codes." : "Fees only; no IT work.",
      matching_offers: [],
      advisory_email: serialisation ? "Dear client, the new track-and-trace rules need a serialisation system. We can help." : "",
      linkedin_post: serialisation ? "Track-and-trace is coming for medicines. Is your plant ready?" : "",
      confidence: 0.8,
    };
  }
  if (props.includes("channel")) {
    return {
      action: "Call the account owner's main contact about the track-and-trace deadline",
      reason: "A regulatory deadline affects this account and there is no recent interaction.",
      channel: "call",
      due_in_days: 3,
      confidence: 0.7,
    };
  }
  if (props.includes("suggestion")) {
    const criteria = [...prompt.matchAll(/^- (.+)$/gm)].map((m) => m[1]).slice(0, 4);
    return {
      criteria: criteria.map((c, i) => ({
        criterion: c,
        status: i === 0 ? "met" : "unclear",
        evidence: i === 0 ? "Company registration documents are in the knowledge base." : "",
        kb_ids: [],
      })),
      missing_documents: ["Audited financial statements for the last 3 years"],
      suggestion: "go",
      reason: "Most criteria are met by NovuLabs' documents; confirm the audited accounts.",
      confidence: 0.7,
    };
  }
  if (props.includes("score")) {
    const it = IT_WORDS.test(prompt);
    const kbIds = [...prompt.matchAll(/\[(kb:[0-9a-f-]+:\d+)\]/g)].map((m) => m[1]).slice(0, 2);
    return {
      score: it ? 86 : 10,
      is_it_related: it,
      category: it ? "Software development" : "Civil works",
      matched_capabilities: kbIds,
      reason: it
        ? "Matches NovuLabs' core banking and digital channels capability."
        : "Not software work.",
      risks: it ? ["Short time to the closing date"] : [],
      confidence: 0.8,
    };
  }
  if (props.includes("procuring_agency")) {
    return {
      procuring_agency: null,
      title: null,
      reference_no: "BOK/IT/2026/17",
      sector: "banking-fintech",
      category: "Software development",
      publication_date: null,
      closing_datetime: null,
      bid_opening_datetime: null,
      tender_fee: 2000,
      bid_security: 150000,
      currency: "PKR",
      procurement_method: "Single stage two envelope",
      eligibility_criteria: [
        "Registered with FBR for income tax and sales tax",
        "At least 3 similar projects in the last 5 years",
      ],
      required_documents: ["NTN certificate", "Company profile", "Audited financial statements"],
      contact: { person: null, email: null, phone: null, address: null },
      location: "Peshawar",
    };
  }
  if (props.includes("is_it_related")) {
    const it = IT_WORDS.test(prompt);
    return {
      is_it_related: it,
      reason: it ? "The tender asks for software." : "Civil works, not IT.",
      confidence: 0.9,
    };
  }
  return {};
}

function send(res, status, body, type = "application/json") {
  const data = typeof body === "string" || Buffer.isBuffer(body) ? body : JSON.stringify(body);
  res.writeHead(status, { "Content-Type": type, "Content-Length": Buffer.byteLength(data) });
  res.end(data);
}

const stats = { generate: 0, embed: 0, portal: 0, transcribe: 0 };

const server = createServer((req, res) => {
  const url = new URL(req.url ?? "/", `http://localhost:${PORT}`);
  const path = url.pathname;
  if (path === "/health") return send(res, 200, { ok: true });
  if (path === "/meta") return send(res, 200, { run: RUN, tenders: TENDERS, notices: NOTICES, institutions: INSTITUTIONS, company: COMPANY, bank: BANK, transcript: TRANSCRIPT, stats });
  if (path === "/groq/openai/v1/audio/transcriptions" && req.method === "POST") {
    // Whisper on Groq (AA-05): read the multipart upload and answer like verbose_json.
    req.on("data", () => {});
    req.on("end", () => {
      stats.transcribe += 1;
      send(res, 200, { text: TRANSCRIPT, language: "english", duration: 3 });
    });
    return;
  }
  if (path === "/groq/openai/v1/chat/completions" && req.method === "POST") {
    // The Groq fallback (OpenAI-compatible). The backend puts the JSON Schema at the end of the
    // system message; answer the same way as Gemini. This keeps e2e working when the local
    // rate limiter has used the Gemini daily budget, as production falls back to Groq.
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      const body = raw ? JSON.parse(raw) : {};
      const systemFull = body.messages?.find((m) => m.role === "system")?.content ?? "";
      const marker = "Return only a JSON object that matches this JSON Schema:\n";
      const at = systemFull.lastIndexOf(marker);
      const schema = at >= 0 ? JSON.parse(systemFull.slice(at + marker.length)) : {};
      const system = at >= 0 ? systemFull.slice(0, at) : systemFull;
      const prompt = body.messages?.find((m) => m.role === "user")?.content ?? "";
      stats.generate += 1;
      const out = answer(schema, system, prompt);
      send(res, 200, {
        choices: [{ message: { role: "assistant", content: JSON.stringify(out) }, finish_reason: "stop" }],
        usage: { prompt_tokens: Math.ceil(prompt.length / 4), completion_tokens: 200 },
      });
    });
    return;
  }
  if (path === "/robots.txt") return send(res, 200, "User-agent: *\nAllow: /\n", "text/plain");
  if (path === "/portal/tenders") {
    stats.portal += 1;
    return send(res, 200, listingHtml(), "text/html; charset=utf-8");
  }
  if (path === "/portal/advert.pdf") return send(res, 200, ADVERT, "application/pdf");
  if (path === "/regulator/notices") return send(res, 200, noticesHtml(url.search), "text/html; charset=utf-8");
  if (path.startsWith("/regulator/notice/")) {
    const n = NOTICES[Number(path.split("/").pop()) - 1];
    return n ? send(res, 200, noticeHtml(n, url.searchParams), "text/html; charset=utf-8") : send(res, 404, "not found", "text/plain");
  }
  if (path === "/signals/feed.xml") return send(res, 200, feedXml(), "application/rss+xml; charset=utf-8");
  if (path === "/signals/company") return send(res, 200, OLD_SITE, "text/html; charset=utf-8");
  if (path === "/regulator/licensed") return send(res, 200, licensedHtml(), "text/html; charset=utf-8");
  if (path.startsWith("/gemini/v1beta/models")) {
    if (req.method === "GET") return send(res, 200, { models: [{ name: "models/gemini-3.5-flash-lite" }] });
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      const body = raw ? JSON.parse(raw) : {};
      if (path.endsWith(":batchEmbedContents")) {
        stats.embed += 1;
        const embeddings = (body.requests ?? []).map((r) => ({
          values: bowVector(r.content?.parts?.[0]?.text ?? "", r.outputDimensionality ?? 768),
        }));
        return send(res, 200, { embeddings });
      }
      if (path.endsWith(":generateContent")) {
        stats.generate += 1;
        const system = body.systemInstruction?.parts?.[0]?.text ?? "";
        const prompt = body.contents?.[0]?.parts?.[0]?.text ?? "";
        const out = answer(body.generationConfig?.responseJsonSchema, system, prompt);
        return send(res, 200, {
          candidates: [{ content: { parts: [{ text: JSON.stringify(out) }] }, finishReason: "STOP" }],
          usageMetadata: { promptTokenCount: Math.ceil(prompt.length / 4), candidatesTokenCount: 200 },
        });
      }
      return send(res, 404, { error: { message: "unknown model method" } });
    });
    return;
  }
  send(res, 404, "not found", "text/plain");
});

server.listen(PORT, "0.0.0.0", () => console.log(`e2e mock server on :${PORT}, run ${RUN}`));
