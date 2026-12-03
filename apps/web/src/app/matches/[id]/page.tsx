import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ArrowLeft, ExternalLink, Quote, ShieldAlert, ShieldCheck } from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import { getMatch, type MatchDetail } from "@/lib/api";
import { BandPill, ScoreRing } from "@/components/score-ring";
import { DismissMatchButton } from "@/components/dismiss-match-button";
import { PrepareApplicationButton } from "@/components/prepare-application-button";

export const dynamic = "force-dynamic";

// Labels and maximums from doc 06's weight table.
const FACTORS: { key: string; label: string; max: number }[] = [
  { key: "technical_skills", label: "Technical skills", max: 30 },
  { key: "experience", label: "Relevant experience", max: 20 },
  { key: "projects", label: "Project relevance", max: 15 },
  { key: "seniority_education", label: "Seniority & education", max: 10 },
  { key: "career_direction", label: "Career direction", max: 10 },
  { key: "compensation", label: "Compensation", max: 5 },
  { key: "employment_type", label: "Employment type", max: 5 },
  { key: "preferences", label: "Preferences", max: 5 },
];

export default async function MatchDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();
  if (error || !user) redirect(`/login?next=/matches/${id}`);

  const {
    data: { session },
  } = await supabase.auth.getSession();
  if (!session?.access_token) redirect("/login");

  let match: MatchDetail;
  try {
    match = await getMatch(session.access_token, id);
  } catch {
    notFound();
  }

  const eligible = match.eligibility === "eligible";
  const ineligible = match.eligibility === "ineligible";

  return (
    <main className="mx-auto min-h-screen max-w-5xl px-6 py-10">
      <Link
        href="/matches"
        className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-[#0F1B3D]"
      >
        <ArrowLeft className="h-4 w-4" /> Back to matches
      </Link>

      <header className="mt-4 flex flex-wrap items-start gap-4 border-b border-slate-200 pb-6">
        <ScoreRing score={match.score} band={match.band} size={72} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-[#0F1B3D]">
              {match.job.title}
            </h1>
            <BandPill band={match.band} />
          </div>
          <p className="mt-1 text-sm text-slate-600">
            {match.job.company ?? "Unknown company"}
            {match.job.location_text ? ` · ${match.job.location_text}` : ""}
            {match.job.source_name ? ` · via ${match.job.source_name}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a
            href={match.job.apply_url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c]"
          >
            <ExternalLink className="h-4 w-4" /> Official posting
          </a>
          <DismissMatchButton matchId={match.id} />
        </div>
      </header>

      {/* Eligibility first: it decides whether the rest matters at all. */}
      <section
        className={`mt-6 rounded-xl border p-5 ${
          ineligible
            ? "border-slate-300 bg-slate-50"
            : eligible
              ? "border-[#14B8A6]/40 bg-teal-50/40"
              : "border-amber-200 bg-amber-50"
        }`}
      >
        <h2 className="flex items-center gap-2 text-sm font-semibold text-[#0F1B3D]">
          {eligible ? (
            <ShieldCheck className="h-4 w-4 text-[#14B8A6]" />
          ) : (
            <ShieldAlert className="h-4 w-4 text-amber-700" />
          )}
          {eligible
            ? "You are eligible to apply"
            : ineligible
              ? "You are not eligible for this role"
              : "Eligibility needs checking"}
        </h2>
        <ul className="mt-2 space-y-1 text-sm text-slate-700">
          {match.eligibility_reasons.map((reason, i) => (
            <li key={i}>{reason}</li>
          ))}
          {match.eligibility_reasons.length === 0 && (
            <li className="text-slate-500">No reason recorded.</li>
          )}
        </ul>

        {/* Doc 06 asks for evidence quotes: the posting's own words. */}
        {match.evidence.length > 0 && (
          <div className="mt-3 space-y-2">
            {match.evidence.map((e, i) => (
              <blockquote
                key={i}
                className="flex gap-2 rounded-lg bg-white/70 p-3 text-sm text-slate-600 italic"
              >
                <Quote className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
                <span>
                  {e.quote}
                  <span className="ml-2 text-xs not-italic text-slate-400">
                    — from the posting
                  </span>
                </span>
              </blockquote>
            ))}
          </div>
        )}

        {match.allowed_countries.length > 0 && (
          <p className="mt-3 text-xs text-slate-500">
            Hiring countries listed:{" "}
            {match.allowed_countries.slice(0, 12).join(", ")}
            {match.allowed_countries.length > 12
              ? ` and ${match.allowed_countries.length - 12} more`
              : ""}
          </p>
        )}
      </section>

      {/* Doc 08 screen 5: Prepare is the primary action, and only for a job
          the candidate can actually apply to. */}
      {!ineligible && (
        <section className="mt-6 rounded-xl border border-[#14B8A6]/40 bg-teal-50/40 p-5">
          <h2 className="text-sm font-semibold text-[#0F1B3D]">
            Ready to apply?
          </h2>
          <p className="mt-1 mb-3 text-sm text-slate-600">
            We write a CV and cover letter from your verified profile only, then
            fact-check every claim. Nothing is sent without your approval.
          </p>
          <PrepareApplicationButton matchId={match.id} />
        </section>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_380px]">
        <section className="order-2 lg:order-1">
          <h2 className="text-sm font-semibold text-slate-500">
            Job description
          </h2>
          {match.description_html ? (
            <div
              className="prose-sm mt-2 max-w-none space-y-2 rounded-xl border border-slate-200 bg-white p-5 text-sm leading-relaxed text-slate-700 [&_h2]:font-semibold [&_h3]:font-semibold [&_li]:ml-4 [&_li]:list-disc [&_strong]:font-semibold"
              // Sanitised server-side with an allow-list on ingest: no scripts,
              // no event handlers, no remote loads.
              dangerouslySetInnerHTML={{ __html: match.description_html }}
            />
          ) : (
            <p className="mt-2 rounded-xl border border-slate-200 bg-white p-5 text-sm whitespace-pre-line text-slate-700">
              {match.description ?? "No description captured."}
            </p>
          )}
        </section>

        <aside className="order-1 space-y-4 lg:order-2">
          {match.explanation.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <h2 className="text-sm font-semibold text-slate-500">
                Why this fits
              </h2>
              <ul className="mt-2 space-y-2 text-sm text-slate-700">
                {match.explanation.map((line, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="text-[#14B8A6]">·</span>
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="text-sm font-semibold text-slate-500">
              Score breakdown
            </h2>
            <ul className="mt-3 space-y-2">
              {FACTORS.map((factor) => {
                const points = match.score_breakdown[factor.key] ?? 0;
                const pct = Math.round((points / factor.max) * 100);
                return (
                  <li key={factor.key}>
                    <div className="flex justify-between text-xs">
                      <span className="text-slate-600">{factor.label}</span>
                      <span className="text-slate-400">
                        {points}/{factor.max}
                      </span>
                    </div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-[#14B8A6]"
                        style={{ width: `${Math.min(100, pct)}%` }}
                      />
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>

          {(match.matched_skills.length > 0 ||
            match.missing_skills.length > 0) && (
            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <h2 className="text-sm font-semibold text-slate-500">Skills</h2>
              {match.matched_skills.length > 0 && (
                <>
                  <p className="mt-3 text-xs text-slate-400">You have</p>
                  <ul className="mt-1 flex flex-wrap gap-1.5">
                    {match.matched_skills.map((s) => (
                      <li
                        key={s}
                        className="rounded-full bg-teal-50 px-2 py-0.5 text-xs font-medium text-teal-800 capitalize"
                      >
                        {s}
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {match.missing_skills.length > 0 && (
                <>
                  <p className="mt-3 text-xs text-slate-400">Gaps</p>
                  <ul className="mt-1 flex flex-wrap gap-1.5">
                    {match.missing_skills.map((s) => (
                      <li
                        key={s}
                        className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600 capitalize"
                      >
                        {s}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}

          {(match.min_years !== null ||
            match.salary_min_usd !== null ||
            match.work_authorization) && (
            <div className="rounded-xl border border-slate-200 bg-white p-5 text-sm">
              <h2 className="text-sm font-semibold text-slate-500">
                Extracted terms
              </h2>
              <dl className="mt-2 space-y-1">
                {match.min_years !== null && (
                  <Term label="Minimum experience" value={`${match.min_years} years`} />
                )}
                {(match.salary_min_usd || match.salary_max_usd) && (
                  <Term
                    label="Salary"
                    value={`$${(match.salary_min_usd ?? 0).toLocaleString()} – $${(
                      match.salary_max_usd ?? 0
                    ).toLocaleString()}`}
                  />
                )}
                {match.work_authorization && (
                  <Term label="Work authorisation" value={match.work_authorization} />
                )}
              </dl>
            </div>
          )}
        </aside>
      </div>

      <p className="mt-8 text-xs text-slate-400">
        Nothing is submitted without your explicit approval, and you always
        submit on the employer&apos;s own site.
      </p>
    </main>
  );
}

function Term({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-4">
      <dt className="text-slate-400">{label}</dt>
      <dd className="text-right text-[#0F1B3D]">{value}</dd>
    </div>
  );
}
