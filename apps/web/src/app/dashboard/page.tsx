import Link from "next/link";
import { redirect } from "next/navigation";
import { CheckCircle2, Building2, MessageSquare } from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import { getMe, type MeResponse } from "@/lib/api";
import { SignOutButton } from "@/components/sign-out-button";

export const dynamic = "force-dynamic";

export default async function DashboardPage() {
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();

  if (error || !user) {
    redirect("/login");
  }

  const {
    data: { session },
  } = await supabase.auth.getSession();

  let me: MeResponse | null = null;
  let apiError: string | null = null;

  if (session?.access_token) {
    try {
      me = await getMe(session.access_token);
    } catch (err) {
      apiError =
        err instanceof Error
          ? err.message
          : "Could not reach CareerPilot API (/api/v1/me)";
    }
  }

  return (
    <main className="mx-auto min-h-screen max-w-5xl px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-6">
        <div>
          <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
            Candidate Home
          </p>
          <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">
            Welcome{me?.user.full_name ? `, ${me.user.full_name}` : ""}
          </h1>
          <p className="text-sm text-slate-600">{user.email}</p>
        </div>
        <div className="flex items-center gap-3">
          <Link
            href="/profile"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Profile
          </Link>
          <SignOutButton />
        </div>
      </header>

      {apiError && (
        <div className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          Signed in with Supabase, but FastAPI <code>/api/v1/me</code> returned:{" "}
          {apiError}
        </div>
      )}

      {me && (
        <section className="mt-8 grid gap-4 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-500">
              <CheckCircle2 className="h-4 w-4 text-[#14B8A6]" />
              Account Status
            </div>
            <p className="mt-2 text-lg font-semibold text-[#0F1B3D]">
              Verified Session
            </p>
            <p className="mt-1 text-xs text-slate-500">{me.user.email}</p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-500">
              <Building2 className="h-4 w-4 text-[#14B8A6]" />
              Workspace
            </div>
            <p className="mt-2 text-lg font-semibold text-[#0F1B3D]">
              {me.organizations[0]?.name ?? "Personal Workspace"}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Role: {me.organizations[0]?.role ?? "owner"}
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-500">
              <MessageSquare className="h-4 w-4 text-[#14B8A6]" />
              Telegram Approvals
            </div>
            <p className="mt-2 text-lg font-semibold text-[#0F1B3D]">
              {me.user.telegram_linked ? "Connected" : "Not linked yet"}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              One-tap approvals arrive in Week 4
            </p>
          </div>
        </section>
      )}
    </main>
  );
}
