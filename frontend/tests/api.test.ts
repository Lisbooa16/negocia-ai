import { afterEach, expect, it, vi } from "vitest";
import { z } from "zod";
import { ApiClient, ApiError } from "../src/shared/api";
afterEach(() => vi.unstubAllGlobals());
it("rejects foreign or ambiguous paths before fetching", async () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  for (const path of ["https://evil.test", "/api/v1/../secret"])
    await expect(new ApiClient().request(path, z.unknown())).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});
it("obtains CSRF, sends cookies, stable idempotency and bounded JSON", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ csrf_token: "masked" }))
    .mockResolvedValueOnce(Response.json({ ok: true }));
  vi.stubGlobal("fetch", fetch);
  await new ApiClient().request(
    "/api/v1/auth/login/",
    z.object({ ok: z.boolean() }),
    { method: "POST", key: "same-key", body: { username: "synthetic" } },
  );
  expect(fetch.mock.calls[1][1]).toMatchObject({
    credentials: "same-origin",
    cache: "no-store",
    headers: { "X-CSRFToken": "masked", "Idempotency-Key": "same-key" },
  });
});
it("rejects financial responses with numeric money", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(Response.json({ amount: 1.26 })),
  );
  await expect(
    new ApiClient().request(
      "/api/v1/consumer/debts/",
      z.object({ amount: z.string() }),
    ),
  ).rejects.toMatchObject({ code: "invalid_response" });
});
it("exposes sanitized errors with retry and correlation metadata", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      Response.json(
        { code: "limited", detail: "secret" },
        {
          status: 429,
          headers: { "Retry-After": "30", "X-Correlation-ID": "reference" },
        },
      ),
    ),
  );
  const result = await new ApiClient()
    .request("/api/v1/auth/me/", z.unknown())
    .catch((error) => error);
  expect(result).toBeInstanceOf(ApiError);
  if (!(result instanceof ApiError)) throw new Error("Expected an API error");
  expect(result).toMatchObject({
    status: 429,
    retryAfter: 30,
    correlationId: "reference",
  });
  expect(result.message).not.toContain("secret");
});
it("discards late responses after retirement", async () => {
  let release: (response: Response) => void = () => {};
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(
      () =>
        new Promise<Response>((resolve) => {
          release = resolve;
        }),
    ),
  );
  const api = new ApiClient();
  const result = api.request("/api/v1/auth/me/", z.unknown());
  api.retire();
  release(Response.json({ private: true }));
  await expect(result).rejects.toThrow();
});

it.each([400, 401, 403, 404, 409, 413, 503])(
  "normalizes status %s without exposing internal payload",
  async (status) => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          Response.json(
            { code: "rejected", detail: "database-secret" },
            { status },
          ),
        ),
    );
    const result = await new ApiClient()
      .request("/api/v1/auth/me/", z.unknown())
      .catch((error) => error);
    expect(result).toMatchObject({ status, code: "rejected" });
    expect(String(result)).not.toContain("database-secret");
  },
);
it("preserves only bounded sanitized import errors", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      Response.json(
        {
          code: "invalid_import",
          errors: [
            {
              line: 2,
              field: "cpf",
              code: "invalid_cpf",
              raw: "never-present-this",
            },
          ],
        },
        { status: 400 },
      ),
    ),
  );
  const result = await new ApiClient()
    .request("/api/v1/tenants/synthetic/portfolios/", z.unknown())
    .catch((error) => error);
  expect(result).toMatchObject({
    issues: [{ line: 2, field: "cpf", code: "invalid_cpf" }],
  });
  expect(JSON.stringify(result)).not.toContain("never-present-this");
});
it("honors Retry-After before issuing another request", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValue(
      Response.json(
        { code: "limited" },
        { status: 429, headers: { "Retry-After": "30" } },
      ),
    );
  vi.stubGlobal("fetch", fetch);
  const api = new ApiClient();
  await api.request("/api/v1/auth/me/", z.unknown()).catch(() => {});
  await expect(
    api.request("/api/v1/auth/me/", z.unknown()),
  ).rejects.toMatchObject({ status: 429 });
  expect(fetch).toHaveBeenCalledTimes(1);
});
