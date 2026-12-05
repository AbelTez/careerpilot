import { NextResponse } from "next/server";
import type { EmailOtpType } from "@supabase/supabase-js";
import { createClient } from "@/lib/supabase/server";

/**
 * Finishes a server-visible sign-in.
 *
 * Supabase sends one of two things here:
 *  - `?code=...`                 the OAuth (Google) round-trip, exchanged for a session
 *  - `?token_hash=...&type=...`  a confirmation link that was clicked
 *
 * Sign-in and registration are email and password, and a new account is
 * confirmed by typing the emailed code on /login. This route still accepts the
 * clicked-link form, because Supabase's confirmation email can carry both the
 * code and a link, and someone will always click the link.
 *
 * It can also send `?error_description=...`, which is surfaced rather than
 * swallowed. A session returned in the URL fragment never reaches the server
 * at all; AuthHashHandler deals with that case on the client.
 */
export async function GET(request: Request) {
  const { searchParams, origin } = new URL(request.url);
  const type = searchParams.get("type") as EmailOtpType | null;

  // A freshly confirmed account has no profile yet, so it belongs in
  // onboarding; everything else resumes wherever it was headed.
  const fallback = type === "signup" ? "/onboarding" : "/dashboard";
  const next = searchParams.get("next") ?? fallback;
  const safeNext = next.startsWith("/") ? next : fallback;

  const providerError =
    searchParams.get("error_description") ?? searchParams.get("error");
  if (providerError) {
    return NextResponse.redirect(
      `${origin}/login?error=${encodeURIComponent(providerError)}`
    );
  }

  const code = searchParams.get("code");
  const tokenHash = searchParams.get("token_hash");

  if (code) {
    const supabase = await createClient();
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (!error) return NextResponse.redirect(`${origin}${safeNext}`);
    return NextResponse.redirect(
      `${origin}/login?error=${encodeURIComponent(error.message)}`
    );
  }

  if (tokenHash && type) {
    const supabase = await createClient();
    const { error } = await supabase.auth.verifyOtp({ token_hash: tokenHash, type });
    if (!error) return NextResponse.redirect(`${origin}${safeNext}`);
    return NextResponse.redirect(
      `${origin}/login?error=${encodeURIComponent(error.message)}`
    );
  }

  return NextResponse.redirect(`${origin}/login?error=auth_callback_missing_params`);
}
