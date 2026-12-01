"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { EyeOff, Loader2 } from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import { dismissMatch } from "@/lib/api";

export function DismissMatchButton({ matchId }: { matchId: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");

  async function go() {
    setBusy(true);
    try {
      const { data } = await createClient().auth.getSession();
      const token = data.session?.access_token;
      if (!token) {
        router.replace("/login");
        return;
      }
      await dismissMatch(token, matchId, reason.trim() || undefined);
      router.push("/matches");
    } finally {
      setBusy(false);
    }
  }

  if (!asking) {
    return (
      <button
        onClick={() => setAsking(true)}
        className="flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
      >
        <EyeOff className="h-4 w-4" /> Not interested
      </button>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <input
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder="Why? (optional)"
        className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
      />
      <button
        onClick={go}
        disabled={busy}
        className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-3 py-2 text-sm font-medium text-white disabled:opacity-60"
      >
        {busy && <Loader2 className="h-4 w-4 animate-spin" />} Dismiss
      </button>
      <button
        onClick={() => setAsking(false)}
        className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-600"
      >
        Cancel
      </button>
    </div>
  );
}
