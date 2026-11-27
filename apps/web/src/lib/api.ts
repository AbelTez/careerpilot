export interface OrganizationSummary {
  id: string;
  name: string;
  kind: string;
  role: string;
}

export interface UserSummary {
  id: string;
  email: string;
  full_name: string | null;
  telegram_linked: boolean;
  created_at: string;
}

export interface MeResponse {
  user: UserSummary;
  organizations: OrganizationSummary[];
  active_organization_id: string | null;
}

function getApiBaseUrl(): string {
  if (typeof window === "undefined") {
    return (
      process.env.API_BASE_URL ||
      process.env.NEXT_PUBLIC_API_BASE_URL ||
      "http://localhost:8000"
    );
  }
  return process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
}

export async function fetchApi<T>(
  path: string,
  accessToken: string,
  init?: RequestInit
): Promise<T> {
  const baseUrl = getApiBaseUrl().replace(/\/$/, "");
  const res = await fetch(`${baseUrl}/api/v1${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${accessToken}`,
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });

  if (!res.ok) {
    let message = `API request failed (${res.status})`;
    try {
      const body = (await res.json()) as {
        error?: { code?: string; message?: string };
      };
      if (body.error?.message) {
        message = body.error.message;
      }
    } catch {
      // Fallback to HTTP status message
    }
    throw new Error(message);
  }

  return (await res.json()) as T;
}

export async function getMe(accessToken: string): Promise<MeResponse> {
  return fetchApi<MeResponse>("/me", accessToken);
}
