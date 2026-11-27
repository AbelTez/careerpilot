import Link from "next/link";
import { ShieldCheck, Sparkles, CheckCircle2 } from "lucide-react";

export default function HomePage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-5xl flex-col justify-center px-6 py-16">
      <div className="mb-6 inline-flex w-fit items-center gap-2 rounded-full bg-teal-50 px-3 py-1 text-sm font-medium text-teal-700 ring-1 ring-teal-200">
        <Sparkles className="h-4 w-4" />
        CareerPilot Demo — Week 1 Foundation
      </div>

      <h1 className="max-w-3xl text-4xl font-bold tracking-tight text-[#0F1B3D] sm:text-5xl">
        Stop applying blindly. Apply where you fit.
      </h1>

      <p className="mt-4 max-w-2xl text-lg text-slate-600">
        Upload your CV once, get remote matches with clear eligibility checks,
        and approve fact-checked applications before anything is submitted.
      </p>

      <div className="mt-8 flex flex-wrap gap-4">
        <Link
          href="/login"
          className="rounded-xl bg-[#0F1B3D] px-6 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800"
        >
          Try the demo
        </Link>
        <Link
          href="/dashboard"
          className="rounded-xl border border-slate-300 bg-white px-6 py-3 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50"
        >
          Open workspace
        </Link>
      </div>

      <div className="mt-12 grid gap-4 border-t border-slate-200 pt-8 sm:grid-cols-3">
        <div className="flex items-start gap-3">
          <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-[#14B8A6]" />
          <p className="text-sm text-slate-600">
            Never applies without your explicit approval
          </p>
        </div>
        <div className="flex items-start gap-3">
          <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-[#14B8A6]" />
          <p className="text-sm text-slate-600">
            Only public, permitted job sources
          </p>
        </div>
        <div className="flex items-start gap-3">
          <Sparkles className="mt-0.5 h-5 w-5 shrink-0 text-[#14B8A6]" />
          <p className="text-sm text-slate-600">
            Every tailored CV is fact-checked against your profile
          </p>
        </div>
      </div>
    </main>
  );
}
