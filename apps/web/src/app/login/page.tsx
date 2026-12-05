"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { Mail, Lock, ArrowRight, ShieldCheck } from "lucide-react";
import { createClient } from "@/lib/supabase/client";

/**
 * Turns what /auth/callback puts in ?error= into something a person can act
 * on. The PKCE case is the common one: signInWithOtp keeps a code verifier in
 * a cookie in the browser that asked for the link, and the emailed link only
 * carries the public half. Opening it anywhere else -- a mail app's in-app
 * browser, a different default browser, another profile -- leaves the exchange
 * with nothing to pair the code against.
 */
function readableAuthError(raw: string): string {
  if (raw === "auth_callback_missing_params") {
    return "That sign-in link was missing its token. Request a new one below.";
  }
  if (/code verifier/i.test(raw)) {
    return (
      "That link has to be opened in the same browser you requested it from. " +
      "Paste it into this browser, or sign in with your password instead."
    );
  }
  if (/expired|invalid/i.test(raw)) {
    return (
      "That link has already been used or has expired -- they are single-use, " +
      "and mail scanners sometimes open them first. Request a new one below."
    );
  }
  return raw;
}

export default function LoginPage() {
  const [mode, setMode] = useState<"magic" | "password">("magic");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // /auth/callback reports why a link failed by redirecting here with ?error=.
  // Read it from location rather than useSearchParams so the page needs no
  // Suspense boundary, and strip it afterwards so a refresh does not re-show a
  // stale complaint.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const raw = params.get("error");
    if (!raw) return;
    setError(readableAuthError(raw));
    params.delete("error");
    const rest = params.toString();
    window.history.replaceState(
      {}, "", window.location.pathname + (rest ? `?${rest}` : "")
    );
  }, []);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setMessage(null);

    try {
      const supabase = createClient();
      const redirectTo = `${window.location.origin}/auth/callback`;

      if (mode === "magic") {
        const { error: otpError } = await supabase.auth.signInWithOtp({
          email,
          options: { emailRedirectTo: redirectTo },
        });
        if (otpError) throw otpError;
        setMessage("Check your inbox for your one-click sign-in link.");
      } else {
        const { error: pwError } = await supabase.auth.signInWithPassword({
          email,
          password,
        });
        if (pwError) throw pwError;
        window.location.href = "/dashboard";
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
    } finally {
      setLoading(false);
    }
  }

  async function handleGoogleLogin() {
    setError(null);
    try {
      const supabase = createClient();
      const { error: oauthError } = await supabase.auth.signInWithOAuth({
        provider: "google",
        options: {
          redirectTo: `${window.location.origin}/auth/callback`,
        },
      });
      if (oauthError) throw oauthError;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google sign-in failed.");
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-12">
      <Link
        href="/"
        className="mb-8 text-sm font-semibold tracking-tight text-[#0F1B3D]"
      >
        ← CareerPilot
      </Link>

      <div className="rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-bold text-[#0F1B3D]">
          Sign in to CareerPilot
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          Your verified profile, eligible remote matches, and approvals in one
          place.
        </p>

        <div className="mt-6 flex rounded-lg bg-slate-100 p-1 text-xs font-medium">
          <button
            type="button"
            onClick={() => setMode("magic")}
            className={`flex-1 rounded-md py-1.5 transition ${
              mode === "magic"
                ? "bg-white text-[#0F1B3D] shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Magic Link
          </button>
          <button
            type="button"
            onClick={() => setMode("password")}
            className={`flex-1 rounded-md py-1.5 transition ${
              mode === "password"
                ? "bg-white text-[#0F1B3D] shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Password
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label
              htmlFor="email"
              className="block text-sm font-medium text-slate-700"
            >
              Email address
            </label>
            <div className="relative mt-1.5">
              <Mail className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-400" />
              <input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="selam@example.com"
                className="w-full rounded-lg border border-slate-300 py-2 pr-3 pl-9 text-sm focus:border-[#14B8A6] focus:outline-none"
              />
            </div>
          </div>

          {mode === "password" && (
            <div>
              <label
                htmlFor="password"
                className="block text-sm font-medium text-slate-700"
              >
                Password
              </label>
              <div className="relative mt-1.5">
                <Lock className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-400" />
                <input
                  id="password"
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full rounded-lg border border-slate-300 py-2 pr-3 pl-9 text-sm focus:border-[#14B8A6] focus:outline-none"
                />
              </div>
            </div>
          )}

          {error && (
            <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
              {error}
            </p>
          )}
          {message && (
            <p className="rounded-lg bg-teal-50 px-3 py-2 text-xs text-teal-800">
              {message}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:opacity-60"
          >
            {loading
              ? "Working..."
              : mode === "magic"
                ? "Send magic link"
                : "Sign in"}
            <ArrowRight className="h-4 w-4" />
          </button>
        </form>

        <div className="my-5 flex items-center gap-3 text-xs text-slate-400">
          <div className="h-px flex-1 bg-slate-200" />
          <span>or</span>
          <div className="h-px flex-1 bg-slate-200" />
        </div>

        <button
          type="button"
          onClick={handleGoogleLogin}
          className="w-full rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 transition hover:bg-slate-50"
        >
          Continue with Google
        </button>

        <p className="mt-6 flex items-center gap-2 text-xs text-slate-500">
          <ShieldCheck className="h-4 w-4 shrink-0 text-[#14B8A6]" />
          CareerPilot never submits an application without your approval.
        </p>
      </div>
    </main>
  );
}
