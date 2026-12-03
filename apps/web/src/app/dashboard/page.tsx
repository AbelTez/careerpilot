import Link from "next/link";
import { redirect } from "next/navigation";
import {
  Briefcase,
  Building2,
  CheckCircle2,
  MessageSquare,
  Sparkles,
} from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import {
  getDiscoveryRuns,
  getJobs,
  getMe,
  getProfile,
  type DiscoveryRun,
  type Job,
  type MeResponse,
  type Profile,
} from "@/lib/api";
import { SignOutButton } from "@/components/sign-out-button";
import { RunDiscoveryButton } from "@/components/run-discovery-button";

export const dynamic = "force-dynamic";

export default async function DashboardPage() {
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();

  if (error || !user) {
    redirect("/login");
  }

  const {
    data: { session },
  } = await supabase.auth.getSession();

  let me: MeResponse | null = null;
  let profile: Profile | null = null;
  let jobs: Job[] = [];
  let runs: DiscoveryRun[] = [];
  let apiError: string | null = null;

  if (session?.access_token) {
    const token = session.access_token;
    try {
      me = await getMe(token);
    } catch (err) {
      apiError =
        err instanceof Error
          ? err.message
          : "Could not reach CareerPilot API (/api/v1/me)";
    }
    // These are nice-to-have panels: a failure here must not blank the page.
    const [p, j, r] = await Promise.allSettled([
      getProfile(token),
      getJobs(token, 5),
      getDiscoveryRuns(token, 5),
    ]);
    if (p.status === "fulfilled") profile = p.value;
    if (j.status === "fulfilled") jobs = j.value;
    if (r.status === "fulfilled") runs = r.value;
  }

  const profileEmpty =
    !profile ||
    (!profile.experiences.length &&
      !profile.projects.length &&
      !profile.skills.length);

  const succeeded = runs.filter((r) => r.status === "succeeded");
  const lastRun = succeeded[0] ?? null;
  const fetchedTotal = succeeded.reduce((n, r) => n + r.fetched_count, 0);
  const newTotal = succeeded.reduce((n, r) => n + r.new_count, 0);
  const dupTotal = succeeded.reduce((n, r) => n + r.deduped_count, 0);
  const failed = runs.filter((r) => r.status === "failed");

  return (
    <main className="mx-auto min-h-screen max-w-5xl px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-6">
        <div>
          <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
            Candidate Home
          </p>
          <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">
            Welcome{me?.user.full_name ? `, ${me.user.full_name}` : ""}
          </h1>
          <p className="text-sm text-slate-600">{user.email}</p>
        </div>
        <div className="flex items-center gap-3">
          <Link
            href="/matches"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Matches
          </Link>
          <Link
            href="/applications"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Applications
          </Link>
          <Link
            href="/jobs"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Jobs
          </Link>
          <Link
            href="/profile"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Profile
          </Link>
          <SignOutButton />
        </div>
      </header>

      {apiError && (
        <div className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          Signed in with Supabase, but FastAPI <code>/api/v1/me</code> returned:{" "}
          {apiError}
        </div>
      )}

      {profileEmpty && (
        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#14B8A6]/40 bg-teal-50/50 p-5">
          <div>
            <p className="font-medium text-[#0F1B3D]">Your profile is empty</p>
            <p className="text-sm text-slate-600">
              Upload your CV and we will fill it in for you.
            </p>
          </div>
          <Link
            href="/onboarding"
            className="rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c]"
          >
            Upload CV
          </Link>
        </div>
      )}

      {me && (
        <section className="mt-8 grid gap-4 sm:grid-cols-3">
          <Card
            icon={<CheckCircle2 className="h-4 w-4 text-[#14B8A6]" />}
            label="Account Status"
            value="Verified Session"
            hint={me.user.email}
          />
          <Card
            icon={<Building2 className="h-4 w-4 text-[#14B8A6]" />}
            label="Workspace"
            value={me.organizations[0]?.name ?? "Personal Workspace"}
            hint={`Role: ${me.organizations[0]?.role ?? "owner"}`}
          />
          <Card
            icon={<MessageSquare className="h-4 w-4 text-[#14B8A6]" />}
            label="Telegram Approvals"
            value={me.user.telegram_linked ? "Connected" : "Not linked yet"}
            hint="One-tap approvals arrive in Week 4"
          />
        </section>
      )}

      <section className="mt-6 rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-500">
              <Sparkles className="h-4 w-4" /> Last discovery run
            </h2>
            <p className="mt-2 text-[#0F1B3D]">
              {lastRun
                ? `Scanned ${fetchedTotal} postings across ${succeeded.length} source${
                    succeeded.length === 1 ? "" : "s"
                  } — ${newTotal} new, ${dupTotal} already known.`
                : "No discovery run yet."}
            </p>
            {failed.length > 0 && (
              <p className="mt-1 text-xs text-[#B45309]">
                {failed.length} source{failed.length === 1 ? "" : "s"} failed on
                the last runs — see the jobs page for details.
              </p>
            )}
            <p className="mt-1 text-xs text-slate-500">
              Eligibility filtering and match scores arrive in week 3.
            </p>
          </div>
          <Link
            href="/matches"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Matches
          </Link>
          <Link
            href="/applications"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Applications
          </Link>
          <Link
            href="/jobs"
            className="text-sm font-medium text-[#14B8A6] hover:underline"
          >
            See all jobs →
          </Link>
        </div>
        <div className="mt-4">
          <RunDiscoveryButton label="Run discovery now" />
        </div>
      </section>

      {jobs.length > 0 && (
        <section className="mt-6">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-500">
            <Briefcase className="h-4 w-4" /> Newest jobs
          </h2>
          <ul className="mt-3 space-y-2">
            {jobs.map((job) => (
              <li
                key={job.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3"
              >
                <div className="min-w-0">
                  <p className="truncate font-medium text-[#0F1B3D]">
                    {job.title}
                  </p>
                  <p className="text-xs text-slate-500">
                    {job.company ?? "Unknown"}
                    {job.location_text ? ` · ${job.location_text}` : ""}
                  </p>
                </div>
                <a
                  href={job.apply_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-sm font-medium text-[#14B8A6] hover:underline"
                >
                  View
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}

function Card({
  icon,
  label,
  value,
  hint,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
      <div className="flex items-center gap-2 text-sm font-medium text-slate-500">
        {icon}
        {label}
      </div>
      <p className="mt-2 text-lg font-semibold text-[#0F1B3D]">{value}</p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}
