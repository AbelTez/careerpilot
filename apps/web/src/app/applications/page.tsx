import Link from "next/link";
import { redirect } from "next/navigation";
import { FileText } from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import { getApplications, type ApplicationSummary } from "@/lib/api";

export const dynamic = "force-dynamic";

// Doc 08 screen 7: the tracker columns, in lifecycle order.
const COLUMNS: { label: string; statuses: string[] }[] = [
  { label: "Preparing", statuses: ["MATCHED", "PREPARING", "FAILED"] },
  { label: "Ready", statuses: ["DRAFT_READY", "PENDING_APPROVAL"] },
  { label: "Approved", statuses: ["APPROVED"] },
  { label: "Submitted", statuses: ["SUBMITTED"] },
  { label: "Outcome", statuses: ["INTERVIEW", "OFFER", "REJECTED", "CANCELLED"] },
];

export default async function ApplicationsPage() {
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();
  if (error || !user) redirect("/login?next=/applications");

  const {
    data: { session },
  } = await supabase.auth.getSession();

  let applications: ApplicationSummary[] = [];
  let apiError: string | null = null;
  if (session?.access_token) {
    try {
      applications = await getApplications(session.access_token);
    } catch (err) {
      apiError = err instanceof Error ? err.message : "Could not load applications.";
    }
  }

  return (
    <main className="mx-auto min-h-screen max-w-6xl px-6 py-10">
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-6">
        <div>
          <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
            Tracker
          </p>
          <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">Applications</h1>
          <p className="mt-1 text-sm text-slate-600">
            Nothing moves to submitted without your approval.
          </p>
        </div>
        <div className="flex gap-2">
          <Link
            href="/matches"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Matches
          </Link>
          <Link
            href="/dashboard"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Dashboard
          </Link>
        </div>
      </header>

      {apiError && (
        <p className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          {apiError}
        </p>
      )}

      {applications.length === 0 && !apiError && (
        <p className="mt-6 rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
          No applications yet. Open a match and press{" "}
          <strong>Prepare application</strong>.
        </p>
      )}

      {applications.length > 0 && (
        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {COLUMNS.map((col) => {
            const items = applications.filter((a) => col.statuses.includes(a.status));
            return (
              <section key={col.label}>
                <h2 className="flex items-center justify-between text-xs font-semibold tracking-wide text-slate-500 uppercase">
                  {col.label}
                  <span className="rounded-full bg-slate-100 px-2 text-slate-600">
                    {items.length}
                  </span>
                </h2>
                <ul className="mt-2 space-y-2">
                  {items.map((a) => (
                    <li key={a.id}>
                      <Link
                        href={`/applications/${a.id}`}
                        className="block rounded-xl border border-slate-200 bg-white p-3 transition hover:border-[#14B8A6]"
                      >
                        <p className="text-sm font-medium text-[#0F1B3D]">
                          {a.job_title ?? "Application"}
                        </p>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {a.company ?? "Unknown"}
                        </p>
                        <p className="mt-1 flex items-center gap-1 text-xs text-slate-400">
                          <FileText className="h-3 w-3" />
                          {a.status.replace(/_/g, " ").toLowerCase()}
                        </p>
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </div>
      )}
    </main>
  );
}
