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

async function unwrapError(res: Response): Promise<never> {
  let message = `API request failed (${res.status})`;
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string } };
    if (body.error?.message) message = body.error.message;
  } catch {
    // Fall back to the status line.
  }
  throw new Error(message);
}

/**
 * Calls an endpoint that has no signed-in user yet.
 *
 * Registration and email verification happen before any session exists, so
 * they cannot go through fetchApi -- there is no token to send.
 */
export async function fetchPublicApi<T>(
  path: string,
  body: unknown,
  init?: RequestInit
): Promise<T> {
  const baseUrl = getApiBaseUrl().replace(/\/$/, "");
  const res = await fetch(`${baseUrl}/api/v1${path}`, {
    method: "POST",
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) return unwrapError(res);
  return (await res.json()) as T;
}

export type PendingVerification = {
  email: string;
  expires_in_seconds: number;
  resend_after_seconds: number;
};

/** Creates the account and emails a one-time code over our own SMTP. */
export async function registerAccount(
  email: string,
  password: string
): Promise<PendingVerification> {
  return fetchPublicApi<PendingVerification>("/auth/register", { email, password });
}

export async function resendVerificationCode(email: string): Promise<PendingVerification> {
  return fetchPublicApi<PendingVerification>("/auth/resend", { email });
}

/** Confirms the address. The caller signs in afterwards to get a session. */
export async function verifyEmailCode(
  email: string,
  code: string
): Promise<{ email: string; verified: boolean }> {
  return fetchPublicApi<{ email: string; verified: boolean }>("/auth/verify", {
    email,
    code,
  });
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

/* ---------------------------------------------------------------- profile */

export interface Experience {
  id: string;
  title: string | null;
  company: string | null;
  start_date: string | null;
  end_date: string | null;
  bullets: string[];
  verified: boolean;
}

export interface Project {
  id: string;
  name: string | null;
  description: string | null;
  tech: string[];
  url: string | null;
}

export interface Education {
  id: string;
  institution: string | null;
  degree: string | null;
  field: string | null;
  end_year: number | null;
}

export interface Skill {
  skill_id: number;
  name: string;
  level: number | null;
}

export interface Profile {
  id: string;
  user_id: string;
  headline: string | null;
  summary: string | null;
  location_country: string | null;
  timezone: string | null;
  years_experience: number | null;
  seniority: string | null;
  target_roles: string[];
  min_salary_usd: number | null;
  employment_types: string[];
  phone: string | null;
  has_embedding: boolean;
  updated_at: string | null;
  experiences: Experience[];
  projects: Project[];
  educations: Education[];
  skills: Skill[];
}

export interface CvUploadResponse {
  profile: Profile;
  extracted_characters: number;
  pages: number;
  model: string;
  warnings: string[];
}

export type ProfileUpdate = Partial<{
  headline: string | null;
  summary: string | null;
  location_country: string | null;
  timezone: string | null;
  years_experience: number | null;
  seniority: string | null;
  target_roles: string[];
  min_salary_usd: number | null;
  employment_types: string[];
  phone: string | null;
}>;

export async function getProfile(accessToken: string): Promise<Profile> {
  return fetchApi<Profile>("/profile", accessToken);
}

export async function updateProfile(
  accessToken: string,
  patch: ProfileUpdate
): Promise<Profile> {
  return fetchApi<Profile>("/profile", accessToken, {
    method: "PUT",
    body: JSON.stringify(patch),
  });
}

export async function deleteExperience(
  accessToken: string,
  id: string
): Promise<void> {
  await fetchApiRaw(`/profile/experiences/${id}`, accessToken, {
    method: "DELETE",
  });
}

/**
 * CV upload is multipart, so it must not carry the JSON Content-Type that
 * fetchApi sets: the browser has to add its own multipart boundary.
 */
export async function uploadCv(
  accessToken: string,
  file: File
): Promise<CvUploadResponse> {
  const body = new FormData();
  body.append("file", file);
  const res = await fetchApiRaw("/profile/cv", accessToken, {
    method: "POST",
    body,
  });
  return (await res.json()) as CvUploadResponse;
}

async function fetchApiRaw(
  path: string,
  accessToken: string,
  init: RequestInit
): Promise<Response> {
  const baseUrl = getApiBaseUrl().replace(/\/$/, "");
  const res = await fetch(`${baseUrl}/api/v1${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${accessToken}`, ...(init.headers ?? {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    let message = `API request failed (${res.status})`;
    try {
      const b = (await res.json()) as { error?: { message?: string } };
      if (b.error?.message) message = b.error.message;
    } catch {
      // keep the status-based message
    }
    throw new Error(message);
  }
  return res;
}

/* -------------------------------------------------------------- discovery */

export interface Job {
  id: string;
  title: string;
  company: string | null;
  location_text: string | null;
  remote: boolean | null;
  apply_url: string;
  posted_at: string | null;
  expires_at: string | null;
  status: string;
  source_name: string | null;
  description: string | null;
  description_html?: string | null;
}

export interface DiscoveryRun {
  id: string;
  source_id: number | null;
  source_name: string | null;
  status: string;
  fetched_count: number;
  new_count: number;
  deduped_count: number;
  analysed_count: number;
  excluded_count: number;
  matched_count: number;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface DiscoveryRunAccepted {
  queued: boolean;
  job_id: string | null;
  sources: string[];
  message: string;
}

export async function getJobs(
  accessToken: string,
  limit = 25
): Promise<Job[]> {
  return fetchApi<Job[]>(`/jobs?limit=${limit}`, accessToken);
}

export async function getJob(accessToken: string, id: string): Promise<Job> {
  return fetchApi<Job>(`/jobs/${id}`, accessToken);
}

export async function getDiscoveryRuns(
  accessToken: string,
  limit = 10
): Promise<DiscoveryRun[]> {
  return fetchApi<DiscoveryRun[]>(`/discovery/runs?limit=${limit}`, accessToken);
}

export async function runDiscovery(
  accessToken: string,
  options: { synchronous?: boolean; limitPerSource?: number } = {}
): Promise<DiscoveryRunAccepted> {
  return fetchApi<DiscoveryRunAccepted>("/discovery/run", accessToken, {
    method: "POST",
    body: JSON.stringify({
      synchronous: options.synchronous ?? false,
      limit_per_source: options.limitPerSource ?? 25,
    }),
  });
}

/* ---------------------------------------------------------------- matches */

export interface MatchJobSummary {
  id: string;
  title: string;
  company: string | null;
  location_text: string | null;
  remote: boolean | null;
  apply_url: string;
  posted_at: string | null;
  source_name: string | null;
}

export interface Match {
  id: string;
  job: MatchJobSummary;
  eligibility: "eligible" | "ineligible" | "review";
  eligibility_reasons: string[];
  score: number | null;
  band: string | null;
  score_breakdown: Record<string, number>;
  explanation: string[];
  dismissed: boolean;
  created_at: string;
}

export interface RequirementEvidence {
  field: string;
  quote: string;
}

export interface MatchDetail extends Match {
  description: string | null;
  description_html: string | null;
  required_skills: string[];
  nice_skills: string[];
  matched_skills: string[];
  missing_skills: string[];
  min_years: number | null;
  allowed_countries: string[];
  work_authorization: string | null;
  salary_min_usd: number | null;
  salary_max_usd: number | null;
  evidence: RequirementEvidence[];
}

export interface MatchSummary {
  total?: number;
  excellent?: number;
  strong?: number;
  potential?: number;
  low?: number;
  excluded?: number;
  review?: number;
}

export interface AnalyseSummary {
  queued: boolean;
  job_id: string | null;
  analysed: number;
  matched: number;
  excluded: number;
  failed: number;
  message: string;
}

export async function getMatches(
  accessToken: string,
  params: { band?: string; eligibility?: string; limit?: number } = {}
): Promise<Match[]> {
  const q = new URLSearchParams();
  if (params.band) q.set("band", params.band);
  if (params.eligibility) q.set("eligibility", params.eligibility);
  q.set("limit", String(params.limit ?? 50));
  return fetchApi<Match[]>(`/matches?${q.toString()}`, accessToken);
}

export async function getMatchSummary(
  accessToken: string
): Promise<MatchSummary> {
  return fetchApi<MatchSummary>("/matches/summary", accessToken);
}

export async function getMatch(
  accessToken: string,
  id: string
): Promise<MatchDetail> {
  return fetchApi<MatchDetail>(`/matches/${id}`, accessToken);
}

export async function dismissMatch(
  accessToken: string,
  id: string,
  reason?: string
): Promise<void> {
  await fetchApiRaw(`/matches/${id}/dismiss`, accessToken, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason: reason ?? null }),
  });
}

export async function refreshMatches(
  accessToken: string,
  limit = 15
): Promise<AnalyseSummary> {
  return fetchApi<AnalyseSummary>("/matches/refresh", accessToken, {
    method: "POST",
    body: JSON.stringify({ limit, synchronous: true }),
  });
}

/* ----------------------------------------------------------- applications */

export interface Claim {
  text: string;
  facts: string[];
  verdict: string;
  note?: string | null;
}

export interface ApplicationDocument {
  id: string;
  kind: string;
  content_md: string | null;
  version: number;
  created_at: string;
  fact_check: { claims?: Claim[] } | null;
  has_pdf: boolean;
}

export interface ApplicationEvent {
  from_status: string | null;
  to_status: string | null;
  actor: string | null;
  note: string | null;
  created_at: string;
}

export interface VerifiedFact {
  id: string;
  kind: string;
  text: string;
}

export interface ApplicationSummary {
  id: string;
  match_id: string | null;
  status: string;
  job_title: string | null;
  company: string | null;
  apply_url: string | null;
  score: number | null;
  band: string | null;
  approved_hash: string | null;
  documents_hash: string | null;
  updated_at: string;
}

export interface ApplicationDetail extends ApplicationSummary {
  documents: ApplicationDocument[];
  events: ApplicationEvent[];
  facts: VerifiedFact[];
  unsupported_claims: number;
  can_approve: boolean;
  allowed_transitions: string[];
}

export interface PrepareResponse {
  application_id: string;
  status: string;
  message: string;
  unsupported_claims: number;
}

export async function prepareApplication(
  accessToken: string,
  matchId: string
): Promise<PrepareResponse> {
  return fetchApi<PrepareResponse>(`/matches/${matchId}/prepare`, accessToken, {
    method: "POST",
  });
}

export async function getApplications(
  accessToken: string,
  status?: string
): Promise<ApplicationSummary[]> {
  const q = status ? `?status=${encodeURIComponent(status)}` : "";
  return fetchApi<ApplicationSummary[]>(`/applications${q}`, accessToken);
}

export async function getApplication(
  accessToken: string,
  id: string
): Promise<ApplicationDetail> {
  return fetchApi<ApplicationDetail>(`/applications/${id}`, accessToken);
}

export async function updateDocument(
  accessToken: string,
  applicationId: string,
  documentId: string,
  contentMd: string
): Promise<ApplicationDocument> {
  return fetchApi<ApplicationDocument>(
    `/applications/${applicationId}/documents/${documentId}`,
    accessToken,
    { method: "PUT", body: JSON.stringify({ content_md: contentMd }) }
  );
}

export async function requestApproval(
  accessToken: string,
  id: string
): Promise<ApplicationSummary> {
  return fetchApi<ApplicationSummary>(
    `/applications/${id}/request-approval`,
    accessToken,
    { method: "POST" }
  );
}

export async function approveApplication(
  accessToken: string,
  id: string,
  documentsHash: string
): Promise<ApplicationSummary> {
  return fetchApi<ApplicationSummary>(`/applications/${id}/approve`, accessToken, {
    method: "POST",
    body: JSON.stringify({ documents_hash: documentsHash, channel: "web" }),
  });
}

export async function markSubmitted(
  accessToken: string,
  id: string
): Promise<ApplicationSummary> {
  return fetchApi<ApplicationSummary>(
    `/applications/${id}/mark-submitted`,
    accessToken,
    { method: "POST" }
  );
}

export async function changeApplicationStatus(
  accessToken: string,
  id: string,
  status: string,
  note?: string
): Promise<ApplicationSummary> {
  return fetchApi<ApplicationSummary>(`/applications/${id}/status`, accessToken, {
    method: "POST",
    body: JSON.stringify({ status, note: note ?? null }),
  });
}

/* --------------------------------------------------------- apply assistant */

export interface AssistEvent {
  step: string;
  detail: string;
  at: string;
}

export interface AssistStatus {
  application_id: string;
  can_start: boolean;
  reason: string | null;
  apply_url: string | null;
  host_allowed: boolean;
  last_events: AssistEvent[];
}

export interface FilledField {
  label: string;
  selector: string | null;
  value_preview: string;
}

export interface UnansweredQuestion {
  label: string;
  reason: string;
}

export interface AssistResult {
  application_id: string;
  outcome: string;
  url: string | null;
  filled: FilledField[];
  uploaded: string[];
  unanswered: UnansweredQuestion[];
  pause_reasons: string[];
  message: string;
  trace_path: string | null;
  submitted: boolean;
}

export async function getAssistStatus(
  accessToken: string,
  applicationId: string
): Promise<AssistStatus> {
  return fetchApi<AssistStatus>(
    `/applications/${applicationId}/assist`,
    accessToken
  );
}

export async function startAssist(
  accessToken: string,
  applicationId: string
): Promise<AssistResult> {
  return fetchApi<AssistResult>(
    `/applications/${applicationId}/assist`,
    accessToken,
    { method: "POST", body: JSON.stringify({ dry_run: false }) }
  );
}
