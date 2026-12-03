"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { FileText, Loader2 } from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import { prepareApplication } from "@/lib/api";

/**
 * Starts document generation for a match (doc 05).
 *
 * It is slow on CPU -- several passes on the smart tier -- so the button says
 * so rather than looking hung.
 */
export function PrepareApplicationButton({ matchId }: { matchId: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setError(null);
    try {
      const { data } = await createClient().auth.getSession();
      const token = data.session?.access_token;
      if (!token) {
        router.replace("/login");
        return;
      }
      const result = await prepareApplication(token, matchId);
      router.push(`/applications/${result.application_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not prepare the application.");
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <button
        onClick={go}
        disabled={busy}
        className="flex items-center gap-2 rounded-lg bg-[#14B8A6] px-4 py-2 text-sm font-medium text-white hover:bg-[#0F9D8E] disabled:opacity-60"
      >
        {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileText className="h-4 w-4" />}
        {busy ? "Writing your CV…" : "Prepare application"}
      </button>
      {busy && (
        <span className="text-sm text-slate-500">
          Generating and fact-checking on your machine. This takes a few minutes.
        </span>
      )}
      {error && (
        <span className="text-sm text-[#B45309]" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
