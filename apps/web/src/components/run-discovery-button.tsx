"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Loader2, RefreshCw } from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import { runDiscovery } from "@/lib/api";

/**
 * The live-demo button: "let's pull fresh jobs right now" (doc 07).
 *
 * Queued by default so it exercises the real worker. If Redis or the worker is
 * down the API falls back to running inline, so the pitch never depends on the
 * queue being healthy (doc 00).
 */
export function RunDiscoveryButton({ label = "Run discovery now" }: { label?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function go(synchronous: boolean) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const supabase = createClient();
      const { data } = await supabase.auth.getSession();
      const token = data.session?.access_token;
      if (!token) {
        router.replace("/login");
        return;
      }
      const result = await runDiscovery(token, { synchronous, limitPerSource: 25 });
      setMessage(result.message);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start discovery.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <button
        onClick={() => go(false)}
        disabled={busy}
        className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c] disabled:opacity-60"
      >
        {busy ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : (
          <RefreshCw className="h-4 w-4" />
        )}
        {busy ? "Working…" : label}
      </button>
      <button
        onClick={() => go(true)}
        disabled={busy}
        title="Bypass the queue and fetch inline. Useful if the worker is not running."
        className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-600 hover:bg-slate-50 disabled:opacity-60"
      >
        Run inline
      </button>
      {message && <span className="text-sm text-slate-600">{message}</span>}
      {error && (
        <span className="text-sm text-[#B45309]" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
