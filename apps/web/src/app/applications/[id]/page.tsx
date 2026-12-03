import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ArrowLeft, Clock } from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import {
  getApplication,
  getAssistStatus,
  type ApplicationDetail,
  type AssistStatus,
} from "@/lib/api";
import { ApplicationReview } from "@/components/application-review";
import { ApplyAssistPanel } from "@/components/apply-assist-panel";

export const dynamic = "force-dynamic";

export default async function ApplicationPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();
  if (error || !user) redirect(`/login?next=/applications/${id}`);

  const {
    data: { session },
  } = await supabase.auth.getSession();
  if (!session?.access_token) redirect("/login");

  let application: ApplicationDetail;
  try {
    application = await getApplication(session.access_token, id);
  } catch {
    notFound();
  }

  // The assistant panel is a nice-to-have: a failure here must not blank the
  // review screen, which is the part that gates approval.
  let assist: AssistStatus | null = null;
  try {
    assist = await getAssistStatus(session.access_token, id);
  } catch {
    assist = null;
  }

  return (
    <main className="mx-auto min-h-screen max-w-6xl px-6 py-10">
      <Link
        href="/applications"
        className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-[#0F1B3D]"
      >
        <ArrowLeft className="h-4 w-4" /> All applications
      </Link>

      <header className="mt-4 border-b border-slate-200 pb-5">
        <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
          Review before anything is sent
        </p>
        <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">
          {application.job_title ?? "Application"}
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          {application.company ?? "Unknown company"}
          {application.score !== null ? ` · ${application.score}/100 ${application.band ?? ""}` : ""}
        </p>
      </header>

      <div className="mt-5">
        <ApplicationReview application={application} />
      </div>

      {assist && <ApplyAssistPanel status={assist} />}

      {application.events.length > 0 && (
        <section className="mt-8 rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-500">
            <Clock className="h-4 w-4" /> History
          </h2>
          <ul className="mt-3 space-y-1.5 text-sm">
            {application.events.map((e, i) => (
              <li key={i} className="flex flex-wrap items-baseline gap-2">
                <span className="text-slate-700">
                  {e.from_status ? `${e.from_status} → ` : ""}
                  <strong className="text-[#0F1B3D]">{e.to_status}</strong>
                </span>
                <span className="text-xs text-slate-400">
                  {e.actor}
                  {e.note ? ` · ${e.note}` : ""}
                </span>
                <span className="ml-auto text-xs text-slate-400">
                  {new Date(e.created_at).toLocaleString()}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
