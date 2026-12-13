import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, buildUrl, parseError, readCookie } from "@/lib/api";

describe("buildUrl", () => {
  it("prefixes /api/v1 and drops empty values", () => {
    expect(buildUrl("/kb/items", { type: "", page: 2, q: undefined, sector: null })).toBe("/api/v1/kb/items?page=2");
  });
  it("repeats array values", () => {
    expect(buildUrl("/kb/search", { q: "aml", type: ["product", "capability"] })).toBe(
      "/api/v1/kb/search?q=aml&type=product&type=capability",
    );
  });
});

describe("readCookie", () => {
  it("reads one cookie from a cookie string", () => {
    expect(readCookie("ndr_csrf", "a=1; ndr_csrf=abc%3D; b=2")).toBe("abc=");
    expect(readCookie("missing", "a=1")).toBeUndefined();
  });
});

describe("parseError", () => {
  it("reads the backend error format", async () => {
    const res = new Response(JSON.stringify({ error: { code: "forbidden", message: "No", details: { a: 1 } } }), {
      status: 403,
    });
    const err = await parseError(res);
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code, err.message, err.details]).toEqual([403, "forbidden", "No", { a: 1 }]);
  });
  it("falls back for non-JSON bodies", async () => {
    const err = await parseError(new Response("oops", { status: 502, statusText: "Bad Gateway" }));
    expect([err.status, err.code, err.message]).toEqual([502, "http_error", "Bad Gateway"]);
  });
});

describe("api", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends the CSRF header on unsafe methods only", async () => {
    vi.stubGlobal("document", { cookie: "ndr_csrf=tok123" });
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await api("/settings", { method: "PATCH", body: { a: 1 } });
    await api("/settings");

    const calls = fetchMock.mock.calls as unknown as [string, RequestInit][];
    const [patchUrl, patchInit] = calls[0]!;
    const [, getInit] = calls[1]!;
    expect(patchUrl).toBe("/api/v1/settings");
    expect((patchInit.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
    expect(patchInit.body).toBe('{"a":1}');
    expect((getInit.headers as Record<string, string>)["X-CSRF-Token"]).toBeUndefined();
  });

  it("returns undefined for 204 and throws ApiError on failure", async () => {
    vi.stubGlobal("document", { cookie: "" });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
    await expect(api("/auth/logout", { method: "POST" })).resolves.toBeUndefined();

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ error: { code: "unauthorized", message: "Not logged in" } }), { status: 401 })),
    );
    await expect(api("/auth/me")).rejects.toMatchObject({ status: 401, code: "unauthorized" });
  });
});
