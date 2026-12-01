import Link from "next/link";
import { Building2, Clock, Globe, MapPin } from "lucide-react";
import type { Match } from "@/lib/api";
import { BandPill, ScoreRing } from "@/components/score-ring";

function relative(iso: string | null): string {
  if (!iso) return "date unknown";
  const hours = Math.floor((Date.now() - new Date(iso).getTime()) / 3_600_000);
  if (hours < 1) return "just now";
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "yesterday" : `${days}d ago`;
}

export function MatchCard({ match }: { match: Match }) {
  const { job } = match;
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-5 transition hover:border-[#14B8A6]">
      <div className="flex gap-4">
        <ScoreRing score={match.score} band={match.band} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-semibold text-[#0F1B3D]">{job.title}</h3>
            <BandPill band={match.band} />
            {match.eligibility === "review" && (
              <span className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
                needs checking
              </span>
            )}
          </div>

          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-600">
            <span className="flex items-center gap-1">
              <Building2 className="h-3.5 w-3.5" />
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
                <Globe className="h-3.5 w-3.5" /> Remote
              </span>
            )}
            <span className="flex items-center gap-1 text-slate-400">
              <Clock className="h-3.5 w-3.5" />
              {relative(job.posted_at)}
            </span>
          </p>

          {/* Doc 08: every AI output has a "why". Two bullets in the list. */}
          {match.explanation.length > 0 && (
            <ul className="mt-3 space-y-1 text-sm text-slate-700">
              {match.explanation.slice(0, 2).map((line, i) => (
                <li key={i} className="flex gap-2">
                  <span className="text-[#14B8A6]">·</span>
                  <span>{line}</span>
                </li>
              ))}
            </ul>
          )}

          {match.eligibility === "review" &&
            match.eligibility_reasons.length > 0 && (
              <p className="mt-2 text-sm text-amber-800">
                {match.eligibility_reasons[0]}
              </p>
            )}

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Link
              href={`/matches/${match.id}`}
              className="rounded-lg bg-[#0F1B3D] px-3 py-1.5 text-sm font-medium text-white hover:bg-[#1a2b5c]"
            >
              View
            </Link>
            <a
              href={job.apply_url}
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Official posting
            </a>
            {job.source_name && (
              <span className="ml-auto rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                via {job.source_name}
              </span>
            )}
          </div>
        </div>
      </div>
    </article>
  );
}
