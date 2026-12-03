"use client";

import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Hand,
  Loader2,
  MonitorPlay,
  ShieldAlert,
  Upload,
} from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import { startAssist, type AssistResult, type AssistStatus } from "@/lib/api";

const PAUSE_COPY: Record<string, string> = {
  captcha: "There is a human check to tick",
  login_wall: "The form wants an account",
  upload_failed: "A document could not be attached",
  unknown_question: "Some questions need your own words",
  ready_for_submit: "Ready for you to review and submit",
};

/**
 * Doc 08 screen 6b and doc 14 day 4.
 *
 * The copy is deliberate: the panel promises a visible window and says you
 * press Submit, because "it stops before Submit" is the feature, not a
 * limitation.
 */
export function ApplyAssistPanel({ status }: { status: AssistStatus }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<AssistResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const { data } = await createClient().auth.getSession();
      const token = data.session?.access_token;
      if (!token) return;
      setResult(await startAssist(token, status.application_id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The assistant could not start.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mt-6 rounded-xl border border-slate-200 bg-white p-5">
      <h2 className="flex items-center gap-2 text-sm font-semibold text-[#0F1B3D]">
        <MonitorPlay className="h-4 w-4 text-[#14B8A6]" />
        Apply assistant
      </h2>
      <p className="mt-1 text-sm text-slate-600">
        A browser window opens and fills the employer&apos;s form while you
        watch. It stops before Submit — you read everything and press it
        yourself.
      </p>

      {!status.can_start && (
        <p className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          {status.reason ?? "The assistant cannot start yet."}
        </p>
      )}

      {status.can_start && (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button
            onClick={go}
            disabled={busy}
            className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c] disabled:opacity-60"
          >
            {busy ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <MonitorPlay className="h-4 w-4" />
            )}
            {busy ? "Filling the form…" : "Start apply assistant"}
          </button>
          <span className="text-xs text-slate-500">
            Opens {status.apply_url ? new URL(status.apply_url).hostname : "the form"}
          </span>
        </div>
      )}

      {error && (
        <p className="mt-3 text-sm text-[#B45309]" role="alert">
          {error}
        </p>
      )}

      {result && (
        <div className="mt-4 space-y-3">
          <p className="flex items-center gap-2 text-sm font-medium text-[#0F1B3D]">
            {result.outcome === "handover" ? (
              <Hand className="h-4 w-4 text-[#14B8A6]" />
            ) : (
              <AlertTriangle className="h-4 w-4 text-amber-600" />
            )}
            {result.message}
          </p>

          {/* The live step list doc 08 describes. */}
          <ul className="space-y-1 text-sm">
            {result.filled.map((f, i) => (
              <li key={`f${i}`} className="flex items-center gap-2 text-slate-700">
                <CheckCircle2 className="h-3.5 w-3.5 text-[#14B8A6]" />
                <span className="capitalize">{f.label}</span>
                <span className="text-slate-400">{f.value_preview}</span>
              </li>
            ))}
            {result.uploaded.map((u) => (
              <li key={u} className="flex items-center gap-2 text-slate-700">
                <Upload className="h-3.5 w-3.5 text-[#14B8A6]" />
                {u.replace("_", " ")} uploaded
              </li>
            ))}
          </ul>

          {result.pause_reasons.length > 0 && (
            <ul className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              {result.pause_reasons.map((r) => (
                <li key={r} className="flex items-center gap-2">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  {PAUSE_COPY[r] ?? r}
                </li>
              ))}
            </ul>
          )}

          {result.unanswered.length > 0 && (
            <div>
              <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
                Questions for you
              </p>
              <ul className="mt-1 space-y-1 text-sm text-slate-700">
                {result.unanswered.map((q, i) => (
                  <li key={`q${i}`}>
                    {q.label}
                    <span className="ml-1 text-xs text-slate-400">({q.reason})</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <p className="text-xs text-slate-500">
            The assistant never pressed Submit. Finish in the browser window it
            opened, then come back and mark it submitted.
          </p>
        </div>
      )}

      {!result && status.last_events.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-xs text-slate-500">
            Previous assistant run ({status.last_events.length} steps)
          </summary>
          <ul className="mt-2 space-y-0.5 text-xs text-slate-600">
            {status.last_events.map((e, i) => (
              <li key={i}>
                <span className="font-mono text-slate-400">
                  {e.step.replace("ASSIST_", "").toLowerCase()}
                </span>{" "}
                {e.detail}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
