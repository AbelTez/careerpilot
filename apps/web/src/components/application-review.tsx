"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  Check,
  ExternalLink,
  FileText,
  Loader2,
  Mail,
  ShieldCheck,
} from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import {
  approveApplication,
  markSubmitted,
  requestApproval,
  updateDocument,
  type ApplicationDetail,
  type ApplicationDocument,
  type Claim,
} from "@/lib/api";

async function token(): Promise<string | null> {
  const { data } = await createClient().auth.getSession();
  return data.session?.access_token ?? null;
}

const CITATION = /\[F\d+(?:\s*,\s*F\d+)*\]/g;

/** Strip [F#] markers for reading, the way the PDF does. */
function clean(text: string): string {
  return text.replace(CITATION, "").replace(/\s{2,}/g, " ").replace(/ ([.,;:])/g, "$1").trim();
}

/**
 * Doc 08 screen 6, the hero screen.
 *
 * Unsupported claims are highlighted amber and must be resolved before the
 * Approve button unlocks: the fact check having teeth is the point, not a
 * decoration. Approval sends the hash of what is on screen, so if the
 * documents changed underneath the server refuses rather than approving
 * something the user never saw.
 */
export function ApplicationReview({ application }: { application: ApplicationDetail }) {
  const router = useRouter();
  const [tab, setTab] = useState<"cv" | "cover_letter" | "facts">("cv");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});

  const byKind = useMemo(() => {
    const map: Record<string, ApplicationDocument> = {};
    for (const d of application.documents) map[d.kind] = d;
    return map;
  }, [application.documents]);

  const active = tab === "facts" ? null : byKind[tab];
  const flagged = application.unsupported_claims;

  async function run(label: string, fn: (t: string) => Promise<unknown>) {
    setBusy(label);
    setError(null);
    try {
      const t = await token();
      if (!t) {
        router.replace("/login");
        return;
      }
      await fn(t);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  const status = application.status;
  const canRequest = status === "DRAFT_READY";
  const pending = status === "PENDING_APPROVAL";
  const approved = status === "APPROVED";
  const submitted = status === "SUBMITTED";

  return (
    <div>
      {/* Status and the trust line */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <span className="rounded-full bg-[#0F1B3D] px-3 py-1 text-xs font-semibold text-white">
          {status.replace(/_/g, " ")}
        </span>
        {flagged > 0 ? (
          <span className="flex items-center gap-2 text-sm text-amber-800">
            <AlertTriangle className="h-4 w-4" />
            {flagged} claim{flagged === 1 ? "" : "s"} not supported by your profile
          </span>
        ) : (
          <span className="flex items-center gap-2 text-sm text-teal-800">
            <ShieldCheck className="h-4 w-4" />
            Every claim traces back to your profile
          </span>
        )}
        <span className="ml-auto text-xs text-slate-400">
          hash {application.documents_hash?.slice(0, 12)}…
        </span>
      </div>

      {/* Tabs: CV · Cover letter · Fact check (doc 08) */}
      <div className="mt-4 flex gap-1 border-b border-slate-200">
        {(
          [
            ["cv", "CV", <FileText key="a" className="h-4 w-4" />],
            ["cover_letter", "Cover letter", <Mail key="b" className="h-4 w-4" />],
            ["facts", `Verified facts (${application.facts.length})`, <ShieldCheck key="c" className="h-4 w-4" />],
          ] as const
        ).map(([key, label, icon]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`flex items-center gap-2 px-4 py-2 text-sm font-medium ${
              tab === key
                ? "border-b-2 border-[#14B8A6] text-[#0F1B3D]"
                : "text-slate-500 hover:text-[#0F1B3D]"
            }`}
          >
            {icon}
            {label}
          </button>
        ))}
      </div>

      {error && (
        <p className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="alert">
          {error}
        </p>
      )}

      {tab === "facts" && (
        <section className="mt-4 rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-semibold text-slate-500">
            What the writer was allowed to use
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Nothing outside this list may appear in your documents.
          </p>
          <ul className="mt-3 space-y-1.5 text-sm">
            {application.facts.map((f) => (
              <li key={f.id} className="flex gap-2">
                <span className="shrink-0 rounded bg-slate-100 px-1.5 font-mono text-xs text-slate-600">
                  {f.id}
                </span>
                <span className="text-slate-700">{f.text}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {active && (
        <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_340px]">
          <section>
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-500">
                {active.kind === "cv" ? "CV" : "Cover letter"} · version {active.version}
              </h2>
              <a
                href={`/api/applications/${application.id}/documents/${active.id}/pdf`}
                className="text-sm font-medium text-[#14B8A6] hover:underline"
              >
                Open PDF
              </a>
            </div>
            <textarea
              value={draft[active.id] ?? active.content_md ?? ""}
              onChange={(e) => setDraft({ ...draft, [active.id]: e.target.value })}
              rows={22}
              spellCheck
              className="mt-2 w-full rounded-xl border border-slate-300 bg-white p-4 font-mono text-xs leading-relaxed text-slate-800 focus:border-[#14B8A6] focus:outline-none"
            />
            <p className="mt-1 text-xs text-slate-500">
              The <code>[F#]</code> markers link each sentence to a verified
              fact. They are removed from the PDF.
            </p>
            {draft[active.id] !== undefined &&
              draft[active.id] !== (active.content_md ?? "") && (
                <button
                  onClick={() =>
                    run("save", (t) =>
                      updateDocument(t, application.id, active.id, draft[active.id])
                    )
                  }
                  disabled={busy !== null}
                  className="mt-3 flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
                >
                  {busy === "save" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Check className="h-4 w-4" />
                  )}
                  Save as version {active.version + 1}
                </button>
              )}
          </section>

          <aside>
            <h2 className="text-sm font-semibold text-slate-500">Fact check</h2>
            <ul className="mt-2 space-y-2">
              {(active.fact_check?.claims ?? []).map((claim: Claim, i: number) => {
                const ok = claim.verdict === "supported";
                return (
                  <li
                    key={i}
                    className={`rounded-lg border p-3 text-xs ${
                      ok
                        ? "border-slate-200 bg-white"
                        : "border-amber-300 bg-amber-50"
                    }`}
                  >
                    <p className={ok ? "text-slate-700" : "text-amber-900"}>
                      {clean(claim.text)}
                    </p>
                    <p className="mt-1 flex flex-wrap items-center gap-1">
                      {ok ? (
                        <span className="text-teal-700">supported by</span>
                      ) : (
                        <span className="font-medium text-amber-800">
                          not supported
                        </span>
                      )}
                      {claim.facts.map((f) => (
                        <span
                          key={f}
                          className="rounded bg-slate-100 px-1 font-mono text-slate-600"
                        >
                          {f}
                        </span>
                      ))}
                    </p>
                    {claim.note && (
                      <p className="mt-1 text-amber-800">{claim.note}</p>
                    )}
                  </li>
                );
              })}
              {(active.fact_check?.claims ?? []).length === 0 && (
                <li className="text-xs text-slate-500">No claims recorded.</li>
              )}
            </ul>
          </aside>
        </div>
      )}

      {/* Footer: the approval gate (doc 08 screen 6) */}
      <footer className="mt-6 flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
        {canRequest && (
          <button
            onClick={() => run("request", (t) => requestApproval(t, application.id))}
            disabled={busy !== null}
            className="rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {busy === "request" ? "Working…" : "Request approval"}
          </button>
        )}

        {pending && (
          <>
            <button
              onClick={() =>
                run("approve", (t) =>
                  approveApplication(t, application.id, application.documents_hash ?? "")
                )
              }
              disabled={busy !== null || !application.can_approve}
              title={
                application.can_approve
                  ? "Approve these exact documents"
                  : "Resolve the unsupported claims first"
              }
              className="flex items-center gap-2 rounded-lg bg-[#14B8A6] px-4 py-2 text-sm font-medium text-white hover:bg-[#0F9D8E] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy === "approve" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Check className="h-4 w-4" />
              )}
              Approve
            </button>
            {!application.can_approve && (
              <span className="text-sm text-amber-800">
                Approve unlocks once every claim is supported.
              </span>
            )}
          </>
        )}

        {approved && (
          <>
            {application.apply_url && (
              <a
                href={application.apply_url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white"
              >
                <ExternalLink className="h-4 w-4" /> Open official application page
              </a>
            )}
            <button
              onClick={() => run("submitted", (t) => markSubmitted(t, application.id))}
              disabled={busy !== null}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-60"
            >
              {busy === "submitted" ? "Working…" : "I've submitted it"}
            </button>
            <span className="text-sm text-slate-600">
              You submit it yourself. CareerPilot never sends anything for you.
            </span>
          </>
        )}

        {submitted && (
          <span className="flex items-center gap-2 text-sm text-teal-800">
            <ShieldCheck className="h-4 w-4" /> Submitted. Update the status when
            you hear back.
          </span>
        )}
      </footer>
    </div>
  );
}
