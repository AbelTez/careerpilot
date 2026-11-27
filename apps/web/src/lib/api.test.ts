import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchApi, getMe, type MeResponse } from "@/lib/api";

const ORIGINAL_ENV = { ...process.env };

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("fetchApi", () => {
  beforeEach(() => {
    process.env.API_BASE_URL = "http://api:8000";
  });

  afterEach(() => {
    process.env = { ...ORIGINAL_ENV };
    vi.unstubAllGlobals();
  });

  it("calls the versioned path with a bearer token", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    await fetchApi("/me", "token-123");

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api:8000/api/v1/me");
    expect((init.headers as Record<string, string>).Authorization).toBe(
      "Bearer token-123"
    );
    // Session data must never be served from a cache.
    expect(init.cache).toBe("no-store");
  });

  it("strips a trailing slash from the base URL", async () => {
    process.env.API_BASE_URL = "http://api:8000/";
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal("fetch", fetchMock);

    await fetchApi("/me", "t");

    expect(fetchMock.mock.calls[0][0]).toBe("http://api:8000/api/v1/me");
  });

  it("surfaces the message from the API error envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(
          { error: { code: "unauthorized", message: "Session token has expired" } },
          401
        )
      )
    );

    await expect(fetchApi("/me", "stale")).rejects.toThrow(
      "Session token has expired"
    );
  });

  it("falls back to the status code when the body is not our envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("<html>502 Bad Gateway</html>", { status: 502 })
      )
    );

    await expect(fetchApi("/me", "t")).rejects.toThrow(
      "API request failed (502)"
    );
  });

  it("does not swallow a non-ok response with an empty body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(null, { status: 500 }))
    );

    await expect(fetchApi("/me", "t")).rejects.toThrow(
      "API request failed (500)"
    );
  });

  it("returns the parsed /me payload", async () => {
    const payload: MeResponse = {
      user: {
        id: "11111111-1111-1111-1111-111111111111",
        email: "selam@example.com",
        full_name: "Selam Tadesse",
        telegram_linked: false,
        created_at: "2026-11-27T00:00:00Z",
      },
      organizations: [
        {
          id: "22222222-2222-2222-2222-222222222222",
          name: "Selam Tadesse's Workspace",
          kind: "personal",
          role: "owner",
        },
      ],
      active_organization_id: "22222222-2222-2222-2222-222222222222",
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(payload)));

    await expect(getMe("token")).resolves.toEqual(payload);
  });
});
