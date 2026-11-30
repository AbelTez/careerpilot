import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchApi, getMe, uploadCv, type MeResponse } from "@/lib/api";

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

describe("uploadCv", () => {
  beforeEach(() => {
    process.env.NEXT_PUBLIC_API_BASE_URL = "http://localhost:8000";
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends multipart without forcing a JSON content type", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ profile: { id: "p1" }, pages: 1 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = new File([new Uint8Array([37, 80, 68, 70])], "cv.pdf", {
      type: "application/pdf",
    });
    await uploadCv("tok", file);

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/profile/cv");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    // The browser must set multipart/form-data itself, boundary included.
    const headers = init.headers as Record<string, string>;
    expect(headers["Content-Type"]).toBeUndefined();
    expect(headers.Authorization).toBe("Bearer tok");
  });

  it("surfaces the API error envelope on a rejected upload", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: { code: "no_text_in_pdf", message: "Almost no text could be read" },
          }),
          { status: 422, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    const file = new File(["x"], "scan.pdf", { type: "application/pdf" });
    await expect(uploadCv("tok", file)).rejects.toThrow(
      "Almost no text could be read"
    );
  });
});
