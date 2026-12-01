"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Loader2, Sparkles } from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import { refreshMatches } from "@/lib/api";

export function RefreshMatchesButton({ limit = 15 }: { limit?: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const { data } = await createClient().auth.getSession();
      const token = data.session?.access_token;
      if (!token) {
        router.replace("/login?next=/matches");
        return;
      }
      const result = await refreshMatches(token, limit);
      setMessage(result.message);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not analyse jobs.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <button
        onClick={go}
        disabled={busy}
        className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c] disabled:opacity-60"
      >
        {busy ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : (
          <Sparkles className="h-4 w-4" />
        )}
        {busy ? "Analysing…" : "Analyse new jobs"}
      </button>
      {busy && (
        <span className="text-sm text-slate-500">
          Runs on your machine, so this takes a moment per job.
        </span>
      )}
      {message && <span className="text-sm text-slate-600">{message}</span>}
      {error && (
        <span className="text-sm text-[#B45309]" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
