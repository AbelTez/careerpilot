import Link from "next/link";
import { redirect } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import {
  getMatchSummary,
  getMatches,
  type Match,
  type MatchSummary,
} from "@/lib/api";
import { MatchCard } from "@/components/match-card";
import { RefreshMatchesButton } from "@/components/refresh-matches-button";
import { BandPill } from "@/components/score-ring";

export const dynamic = "force-dynamic";

export default async function MatchesPage() {
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();
  if (error || !user) redirect("/login?next=/matches");

  const {
    data: { session },
  } = await supabase.auth.getSession();

  let matches: Match[] = [];
  let summary: MatchSummary = {};
  let apiError: string | null = null;
  if (session?.access_token) {
    const token = session.access_token;
    const [m, s] = await Promise.allSettled([
      getMatches(token, { limit: 100 }),
      getMatchSummary(token),
    ]);
    if (m.status === "fulfilled") matches = m.value;
    else apiError = m.reason instanceof Error ? m.reason.message : "Could not load matches.";
    if (s.status === "fulfilled") summary = s.value;
  }

  const ranked = matches.filter((m) => m.eligibility !== "ineligible");
  const excluded = matches.filter((m) => m.eligibility === "ineligible");
  const total = summary.total ?? matches.length;

  return (
    <main className="mx-auto min-h-screen max-w-4xl px-6 py-10">
      <header className="border-b border-slate-200 pb-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
              Matches
            </p>
            <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">
              {total > 0
                ? `${total} jobs analysed, ${excluded.length} excluded with reasons`
                : "No matches yet"}
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Scores are computed from your profile, not guessed by a model.
              Nothing is ever applied to without your approval.
            </p>
          </div>
          <div className="flex gap-2">
            <Link
              href="/jobs"
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Jobs
            </Link>
            <Link
              href="/dashboard"
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Dashboard
            </Link>
          </div>
        </div>
        <div className="mt-5">
          <RefreshMatchesButton />
        </div>
      </header>

      {apiError && (
        <p className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          {apiError}
        </p>
      )}

      {total > 0 && (
        <section className="mt-6 flex flex-wrap gap-2">
          {(["excellent", "strong", "potential", "low", "excluded"] as const).map(
            (band) => (
              <span
                key={band}
                className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
              >
                <BandPill band={band} />
                <strong className="text-[#0F1B3D]">{summary[band] ?? 0}</strong>
              </span>
            )
          )}
          {(summary.review ?? 0) > 0 && (
            <span className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
              needs checking <strong>{summary.review}</strong>
            </span>
          )}
        </section>
      )}

      {total === 0 && !apiError && (
        <div className="mt-6 rounded-xl border border-slate-200 bg-white p-6">
          <p className="text-sm text-slate-600">
            No jobs have been analysed yet. Pull some in from{" "}
            <Link href="/jobs" className="font-medium text-[#14B8A6] hover:underline">
              Jobs
            </Link>
            , then press <strong>Analyse new jobs</strong>.
          </p>
        </div>
      )}

      <section className="mt-6 space-y-3">
        {ranked.map((match) => (
          <MatchCard key={match.id} match={match} />
        ))}
      </section>

      {/* Doc 08 screen 4: the Excluded section builds trust, so it is shown
          rather than hidden, with the reason on every row. */}
      {excluded.length > 0 && (
        <details className="mt-8 rounded-xl border border-slate-200 bg-slate-50 p-5">
          <summary className="cursor-pointer text-sm font-semibold text-[#0F1B3D]">
            <ShieldCheck className="mr-2 inline h-4 w-4 text-[#14B8A6]" />
            Excluded ({excluded.length}) — jobs you are not eligible for
          </summary>
          <p className="mt-2 text-xs text-slate-500">
            We show these so you can see nothing was quietly dropped.
          </p>
          <ul className="mt-3 divide-y divide-slate-200">
            {excluded.map((match) => (
              <li key={match.id} className="py-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="font-medium text-slate-700">{match.job.title}</p>
                  <span className="text-xs text-slate-500">
                    {match.job.company}
                  </span>
                </div>
                <p className="mt-0.5 text-sm text-slate-600">
                  {match.eligibility_reasons[0] ?? "No reason recorded."}
                </p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </main>
  );
}
