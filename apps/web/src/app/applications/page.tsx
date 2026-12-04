import Link from "next/link";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { getApplications, type ApplicationSummary } from "@/lib/api";
import { TrackerBoard } from "@/components/tracker-board";

export const dynamic = "force-dynamic";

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

      {applications.length > 0 && <TrackerBoard applications={applications} />}

    </main>
  );
}
