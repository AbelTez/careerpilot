"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { Mail, Lock, ArrowRight, ShieldCheck, KeyRound } from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import {
  registerAccount,
  resendVerificationCode,
  verifyEmailCode,
} from "@/lib/api";

/** Where a verified new account goes, and where a returning sign-in goes. */
const AFTER_SIGNUP = "/onboarding";
const AFTER_SIGNIN = "/dashboard";

/** Supabase's minimum is 6; 8 is cheap to ask for and there is no reset flow yet. */
const MIN_PASSWORD = 8;

const RESEND_COOLDOWN_SECONDS = 60;

/**
 * Supabase's Email OTP Length is a project setting, adjustable from 6 to 10;
 * this project issues 8. Nothing here may assume a length -- capping the
 * input at 6 silently truncates a longer code, and the only symptom is
 * "Token has expired or is invalid" on a code the person typed correctly.
 */
const OTP_MIN = 6;
const OTP_MAX = 10;

type View = "signin" | "signup" | "verify";

/**
 * Turns the raw auth error into something a person can act on. These arrive
 * both from the client calls below and from /auth/callback, which redirects
 * here with ?error= when a Google round-trip cannot be completed.
 */
function readableAuthError(raw: string): string {
  if (raw === "auth_callback_missing_params") {
    return "That sign-in attempt came back without a token. Try again.";
  }
  if (/code verifier/i.test(raw)) {
    return (
      "That sign-in has to finish in the same browser it started in. " +
      "Try again in this window."
    );
  }
  if (/email not confirmed/i.test(raw)) {
    return "This email is not verified yet. Enter the code we sent you.";
  }
  if (/invalid login credentials/i.test(raw)) {
    return "That email and password do not match an account.";
  }
  if (/user already registered|already been registered/i.test(raw)) {
    return "There is already an account with this email. Sign in instead.";
  }
  if (/token has expired|invalid token|otp_expired/i.test(raw)) {
    return "That code has expired. Request a new one.";
  }
  if (/provider is not enabled/i.test(raw)) {
    // Google is not switched on for this Supabase project, so the button
    // cannot work. Saying so beats "provider is not enabled".
    return "Google sign-in is not enabled yet. Use your email and password.";
  }
  if (/rate limit|too many requests|over_email_send_rate_limit/i.test(raw)) {
    return (
      "Too many emails requested. Wait a few minutes before asking for " +
      "another code."
    );
  }
  return raw;
}

export default function LoginPage() {
  const [view, setView] = useState<View>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cooldown, setCooldown] = useState(0);
  const nextRef = useRef<string | null>(null);

  // /auth/callback reports a failed Google round-trip by redirecting here with
  // ?error=. Read it from location rather than useSearchParams so the page
  // needs no Suspense boundary, and strip it afterwards so a refresh does not
  // re-show a stale complaint. ?next= is remembered for after sign-in.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const next = params.get("next");
    if (next?.startsWith("/")) nextRef.current = next;

    const raw = params.get("error");
    if (!raw) return;
    setError(readableAuthError(raw));
    params.delete("error");
    const rest = params.toString();
    window.history.replaceState(
      {}, "", window.location.pathname + (rest ? `?${rest}` : "")
    );
  }, []);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setTimeout(() => setCooldown((n) => n - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  function reset() {
    setError(null);
    setMessage(null);
  }

  function switchTo(next: View) {
    reset();
    setView(next);
  }

  async function handleSignIn() {
    const supabase = createClient();
    const { error: pwError } = await supabase.auth.signInWithPassword({
      email,
      password,
    });
    if (pwError) {
      // An unverified account is not a dead end: send them straight to the
      // code step rather than making them work out what went wrong.
      if (/email not confirmed/i.test(pwError.message)) {
        // Not a dead end: send a fresh code and show the code step, since
        // that is the person's next action either way.
        try {
          const pending = await resendVerificationCode(email);
          setCooldown(pending.resend_after_seconds || RESEND_COOLDOWN_SECONDS);
          setMessage(`We sent a verification code to ${email}.`);
        } catch {
          setMessage(
            `This email still needs confirming. Request a code below.`
          );
        }
        setView("verify");
        return;
      }
      throw pwError;
    }
    window.location.href = nextRef.current ?? AFTER_SIGNIN;
  }

  async function handleSignUp() {
    if (password.length < MIN_PASSWORD) {
      throw new Error(`Use at least ${MIN_PASSWORD} characters for your password.`);
    }
    if (password !== confirm) {
      throw new Error("Those passwords do not match.");
    }

    // Our API creates the account and emails the code over our own SMTP.
    // Supabase stays the user store but sends nothing, so its template and
    // its per-hour cap are no longer in the way.
    const pending = await registerAccount(email, password);
    setCooldown(pending.resend_after_seconds || RESEND_COOLDOWN_SECONDS);
    setView("verify");
    setMessage(`We sent a verification code to ${email}. Enter it to finish.`);
  }

  async function handleVerify() {
    // Confirming the address is ours to do; the session still comes from
    // Supabase, which refuses a password sign-in until the address is
    // confirmed. So verify first, then sign in with the password already in
    // hand and land in onboarding with a real session.
    await verifyEmailCode(email, code.trim());

    const supabase = createClient();
    const { error: signInError } = await supabase.auth.signInWithPassword({
      email,
      password,
    });
    if (signInError) {
      // Verified, but something went wrong signing in. Send them to the
      // sign-in form rather than leaving them on a dead code screen.
      setView("signin");
      setMessage("Your email is confirmed. Sign in to continue.");
      return;
    }
    window.location.href = AFTER_SIGNUP;
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setLoading(true);
    reset();
    try {
      if (view === "signin") await handleSignIn();
      else if (view === "signup") await handleSignUp();
      else await handleVerify();
    } catch (err) {
      setError(
        readableAuthError(err instanceof Error ? err.message : "Something went wrong.")
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleResend() {
    setLoading(true);
    reset();
    try {
      const pending = await resendVerificationCode(email);
      setCooldown(pending.resend_after_seconds || RESEND_COOLDOWN_SECONDS);
      setMessage(`A new code is on its way to ${email}.`);
    } catch (err) {
      setError(
        readableAuthError(err instanceof Error ? err.message : "Could not resend.")
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleGoogleLogin() {
    reset();
    try {
      const supabase = createClient();
      const { error: oauthError } = await supabase.auth.signInWithOAuth({
        provider: "google",
        options: { redirectTo: `${window.location.origin}/auth/callback` },
      });
      if (oauthError) throw oauthError;
    } catch (err) {
      setError(
        readableAuthError(err instanceof Error ? err.message : "Google sign-in failed.")
      );
    }
  }

  const heading =
    view === "verify"
      ? "Confirm your email"
      : view === "signup"
        ? "Create your CareerPilot account"
        : "Sign in to CareerPilot";

  const blurb =
    view === "verify"
      ? "We emailed you a verification code. It is valid for a short time."
      : "Your verified profile, eligible remote matches, and approvals in one place.";

  const fieldClass =
    "w-full rounded-lg border border-slate-300 py-2 pr-3 pl-9 text-sm focus:border-[#14B8A6] focus:outline-none";

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-12">
      <Link
        href="/"
        className="mb-8 text-sm font-semibold tracking-tight text-[#0F1B3D]"
      >
        ← CareerPilot
      </Link>

      <div className="rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-bold text-[#0F1B3D]">{heading}</h1>
        <p className="mt-2 text-sm text-slate-600">{blurb}</p>

        {view !== "verify" && (
          <div className="mt-6 flex rounded-lg bg-slate-100 p-1 text-xs font-medium">
            <button
              type="button"
              onClick={() => switchTo("signin")}
              className={`flex-1 rounded-md py-1.5 transition ${
                view === "signin"
                  ? "bg-white text-[#0F1B3D] shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Sign in
            </button>
            <button
              type="button"
              onClick={() => switchTo("signup")}
              className={`flex-1 rounded-md py-1.5 transition ${
                view === "signup"
                  ? "bg-white text-[#0F1B3D] shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Create account
            </button>
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          {view !== "verify" && (
            <>
              <div>
                <label htmlFor="email" className="block text-sm font-medium text-slate-700">
                  Email address
                </label>
                <div className="relative mt-1.5">
                  <Mail className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-400" />
                  <input
                    id="email"
                    type="email"
                    autoComplete="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="selam@example.com"
                    className={fieldClass}
                  />
                </div>
              </div>

              <div>
                <label htmlFor="password" className="block text-sm font-medium text-slate-700">
                  Password
                </label>
                <div className="relative mt-1.5">
                  <Lock className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-400" />
                  <input
                    id="password"
                    type="password"
                    autoComplete={view === "signup" ? "new-password" : "current-password"}
                    required
                    minLength={view === "signup" ? MIN_PASSWORD : undefined}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    className={fieldClass}
                  />
                </div>
                {view === "signup" && (
                  <p className="mt-1.5 text-xs text-slate-500">
                    At least {MIN_PASSWORD} characters.
                  </p>
                )}
              </div>
            </>
          )}

          {view === "signup" && (
            <div>
              <label htmlFor="confirm" className="block text-sm font-medium text-slate-700">
                Confirm password
              </label>
              <div className="relative mt-1.5">
                <Lock className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-400" />
                <input
                  id="confirm"
                  type="password"
                  autoComplete="new-password"
                  required
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  placeholder="••••••••"
                  className={fieldClass}
                />
              </div>
            </div>
          )}

          {view === "verify" && (
            <div>
              <label htmlFor="code" className="block text-sm font-medium text-slate-700">
                Verification code
              </label>
              <div className="relative mt-1.5">
                <KeyRound className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-400" />
                <input
                  id="code"
                  // Not type="number": that strips leading zeros and adds
                  // spinners to something that is a string of digits.
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]*"
                  maxLength={OTP_MAX}
                  minLength={OTP_MIN}
                  required
                  value={code}
                  onChange={(e) =>
                    setCode(e.target.value.replace(/\D/g, "").slice(0, OTP_MAX))
                  }
                  placeholder="12345678"
                  className={`${fieldClass} tracking-[0.4em]`}
                />
              </div>
            </div>
          )}

          {error && (
            <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{error}</p>
          )}
          {message && (
            <p className="rounded-lg bg-teal-50 px-3 py-2 text-xs text-teal-800">{message}</p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:opacity-60"
          >
            {loading
              ? "Working..."
              : view === "verify"
                ? "Confirm and continue"
                : view === "signup"
                  ? "Create account"
                  : "Sign in"}
            <ArrowRight className="h-4 w-4" />
          </button>
        </form>

        {view === "verify" && (
          <div className="mt-4 flex items-center justify-between text-xs">
            <button
              type="button"
              onClick={handleResend}
              disabled={loading || cooldown > 0}
              className="font-medium text-[#0F1B3D] underline disabled:text-slate-400 disabled:no-underline"
            >
              {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend code"}
            </button>
            <button
              type="button"
              onClick={() => switchTo("signin")}
              className="text-slate-500 hover:text-slate-800"
            >
              Use a different email
            </button>
          </div>
        )}

        {view !== "verify" && (
          <>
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
          </>
        )}

        <p className="mt-6 flex items-center gap-2 text-xs text-slate-500">
          <ShieldCheck className="h-4 w-4 shrink-0 text-[#14B8A6]" />
          CareerPilot never submits an application without your approval.
        </p>
      </div>
    </main>
  );
}
