import Link from "next/link";
import { redirect } from "next/navigation";
import { Briefcase, Clock, Globe, MapPin } from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import { getDiscoveryRuns, getJobs, type DiscoveryRun, type Job } from "@/lib/api";
import { RunDiscoveryButton } from "@/components/run-discovery-button";

export const dynamic = "force-dynamic";

function relative(iso: string | null): string {
  if (!iso) return "unknown";
  const ms = Date.now() - new Date(iso).getTime();
  const hours = Math.floor(ms / 3_600_000);
  if (hours < 1) return "just now";
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "yesterday" : `${days}d ago`;
}

export default async function JobsPage() {
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();
  if (error || !user) redirect("/login?next=/jobs");

  const {
    data: { session },
  } = await supabase.auth.getSession();

  let jobs: Job[] = [];
  let runs: DiscoveryRun[] = [];
  let apiError: string | null = null;
  if (session?.access_token) {
    try {
      [jobs, runs] = await Promise.all([
        getJobs(session.access_token, 40),
        getDiscoveryRuns(session.access_token, 6),
      ]);
    } catch (err) {
      apiError = err instanceof Error ? err.message : "Could not load jobs.";
    }
  }

  const latest = runs.filter((r) => r.status === "succeeded");
  const totalFetched = latest.reduce((n, r) => n + r.fetched_count, 0);
  const totalNew = latest.reduce((n, r) => n + r.new_count, 0);
  const totalDuplicates = latest.reduce((n, r) => n + r.deduped_count, 0);

  return (
    <main className="mx-auto min-h-screen max-w-5xl px-6 py-10">
      <header className="border-b border-slate-200 pb-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
              Discovery
            </p>
            <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">Jobs found</h1>
            <p className="mt-1 text-sm text-slate-600">
              Pulled from public sources only. You always apply on the
              employer&apos;s own page.
            </p>
          </div>
          <Link
            href="/dashboard"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Dashboard
          </Link>
        </div>
        <div className="mt-5">
          <RunDiscoveryButton />
        </div>
      </header>

      {apiError && (
        <p className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          {apiError}
        </p>
      )}

      {runs.length > 0 && (
        <section className="mt-6 grid gap-4 sm:grid-cols-4">
          <Stat label="Jobs in catalogue" value={jobs.length} />
          <Stat label="Fetched last runs" value={totalFetched} />
          <Stat label="New" value={totalNew} accent />
          <Stat label="Duplicates skipped" value={totalDuplicates} />
        </section>
      )}

      {runs.length > 0 && (
        <section className="mt-6 rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-semibold text-slate-500">Recent runs</h2>
          <ul className="mt-3 divide-y divide-slate-100 text-sm">
            {runs.map((run) => (
              <li key={run.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
                <span className="font-medium text-[#0F1B3D]">
                  {run.source_name ?? "unknown source"}
                </span>
                <span
                  className={
                    run.status === "succeeded"
                      ? "rounded-full bg-teal-50 px-2 py-0.5 text-xs text-teal-800"
                      : "rounded-full bg-amber-50 px-2 py-0.5 text-xs text-amber-800"
                  }
                >
                  {run.status}
                </span>
                <span className="text-slate-600">
                  fetched {run.fetched_count} · {run.new_count} new ·{" "}
                  {run.deduped_count} duplicates
                </span>
                <span className="ml-auto text-xs text-slate-400">
                  {relative(run.started_at)}
                </span>
                {run.error_message && (
                  <span className="w-full text-xs text-[#B45309]">
                    {run.error_message}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {jobs.length === 0 && !apiError && (
        <p className="mt-6 rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
          No jobs yet. Press <strong>Run discovery now</strong> to pull fresh
          listings from Himalayas, Greenhouse and Lever.
        </p>
      )}

      <section className="mt-6 space-y-3">
        {jobs.map((job) => (
          <article
            key={job.id}
            className="rounded-xl border border-slate-200 bg-white p-5 transition hover:border-[#14B8A6]"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <h3 className="font-semibold text-[#0F1B3D]">{job.title}</h3>
                <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-600">
                  <span className="flex items-center gap-1">
                    <Briefcase className="h-3.5 w-3.5" />
                    {job.company ?? "Unknown company"}
                  </span>
                  {job.location_text && (
                    <span className="flex items-center gap-1">
                      <MapPin className="h-3.5 w-3.5" />
                      {job.location_text}
                    </span>
                  )}
                  {job.remote && (
                    <span className="flex items-center gap-1 text-[#14B8A6]">
                      <Globe className="h-3.5 w-3.5" />
                      Remote
                    </span>
                  )}
                  <span className="flex items-center gap-1 text-slate-400">
                    <Clock className="h-3.5 w-3.5" />
                    {relative(job.posted_at)}
                  </span>
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {job.source_name && (
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                    via {job.source_name}
                  </span>
                )}
                <a
                  href={job.apply_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  View posting
                </a>
              </div>
            </div>
            {job.description && (
              <p className="mt-3 line-clamp-2 text-sm text-slate-500">
                {job.description}
              </p>
            )}
          </article>
        ))}
      </section>

      <p className="mt-8 text-xs text-slate-400">
        Scoring and eligibility explanations arrive in week 3. Job data is
        attributed to its source and never republished as our own board.
      </p>
    </main>
  );
}

function Stat({
  label,
  value,
  accent,
}: {
  label: string;
  value: number;
  accent?: boolean;
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <p className="text-xs text-slate-500">{label}</p>
      <p
        className={`mt-1 text-2xl font-bold ${
          accent ? "text-[#14B8A6]" : "text-[#0F1B3D]"
        }`}
      >
        {value}
      </p>
    </div>
  );
}
