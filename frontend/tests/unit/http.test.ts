import { afterEach, describe, expect, it, vi } from "vitest";
import { createHttpApi } from "../../src/api/http/adapter";
import { routes } from "../../src/api/http/routes";
afterEach(() => vi.unstubAllGlobals());
describe("HTTP adapter", () => {
  it("preserves prefix, cookie credentials and idempotency header", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response("{}"));
    vi.stubGlobal("fetch", fetch);
    const signal = new AbortController().signal;
    await createHttpApi("/api/v1").ensureIssue("U_57706", "same-key", signal);
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/companies/U_57706/issues",
      expect.objectContaining({
        credentials: "include",
        signal,
        method: "POST",
        body: "{}",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": "same-key",
        },
      }),
    );
  });
  it("does not fall back to mock on network failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(createHttpApi("/api/v1").me()).rejects.toMatchObject({
      code: "NETWORK_ERROR",
    });
  });
  it("forwards safe status without exposing backend details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            code: "DATABASE_UNAVAILABLE",
            detail: "PRIVATE_SQL",
          }),
          { status: 503 },
        ),
      ),
    );
    await expect(createHttpApi("/api/v1").me()).rejects.toMatchObject({
      code: "DATABASE_UNAVAILABLE",
      status: 503,
      message: "DATABASE_UNAVAILABLE",
    });
  });
  it("propagates abort rather than converting it to a fallback", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new DOMException("Aborted", "AbortError")),
    );
    await expect(createHttpApi("/api/v1").me()).rejects.toMatchObject({
      name: "AbortError",
    });
  });
  it("encodes path segments and never accepts a redirect target", () =>
    expect(routes.issues("//evil.test")).toBe(
      "/companies/%2F%2Fevil.test/issues",
    ));
});
