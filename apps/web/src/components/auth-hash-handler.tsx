"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { createClient } from "@/lib/supabase/client";

/**
 * Completes an implicit-flow sign-in.
 *
 * Supabase can return a session in the URL *fragment*
 * (`#access_token=...&refresh_token=...`) rather than as a `?code=` query
 * param — that is what an emailed link does when there is no PKCE verifier for
 * it. A fragment is never sent to the server, so no route handler or
 * middleware can see it; only client-side code can. Without this, such a link
 * confirms the email and then silently drops the session.
 *
 * Mounted in the root layout so it works wherever Supabase lands the user,
 * which is not necessarily /auth/callback.
 */
export function AuthHashHandler() {
  const router = useRouter();
  const [status, setStatus] = useState<"idle" | "working" | "failed">("idle");

  useEffect(() => {
    const hash = window.location.hash;
    if (!hash || !hash.includes("access_token=")) return;

    const params = new URLSearchParams(hash.slice(1));
    const access_token = params.get("access_token");
    const refresh_token = params.get("refresh_token");
    if (!access_token || !refresh_token) return;

    setStatus("working");
    const supabase = createClient();
    supabase.auth
      .setSession({ access_token, refresh_token })
      .then(({ error }) => {
        // Drop the tokens from the address bar either way: they should not sit
        // in history or get copied out of the URL.
        window.history.replaceState(null, "", window.location.pathname);
        if (error) {
          setStatus("failed");
          router.replace("/login?error=session_exchange_failed");
          return;
        }
        router.replace("/dashboard");
      })
      .catch(() => {
        setStatus("failed");
        router.replace("/login?error=session_exchange_failed");
      });
  }, [router]);

  if (status === "idle") return null;

  return (
    <div
      role="status"
      className="fixed inset-x-0 top-0 z-50 bg-[#0F1B3D] px-4 py-2 text-center text-sm text-white"
    >
      {status === "working" ? "Signing you in…" : "Could not sign you in."}
    </div>
  );
}
