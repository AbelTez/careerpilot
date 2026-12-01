import Link from "next/link";
import { redirect } from "next/navigation";
import { Briefcase, GraduationCap, Lightbulb, Sparkles, Upload } from "lucide-react";
import { createClient } from "@/lib/supabase/server";
import { getProfile, type Profile } from "@/lib/api";
import { ProfileEditor } from "@/components/profile-editor";

export const dynamic = "force-dynamic";

export default async function ProfilePage() {
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();
  if (error || !user) redirect("/login?next=/profile");

  const {
    data: { session },
  } = await supabase.auth.getSession();

  let profile: Profile | null = null;
  let apiError: string | null = null;
  if (session?.access_token) {
    try {
      profile = await getProfile(session.access_token);
    } catch (err) {
      apiError = err instanceof Error ? err.message : "Could not load your profile.";
    }
  }

  const isEmpty =
    profile !== null &&
    !profile.experiences.length &&
    !profile.projects.length &&
    !profile.educations.length &&
    !profile.skills.length;

  return (
    <main className="mx-auto min-h-screen max-w-4xl px-6 py-10">
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-6">
        <div>
          <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
            Profile
          </p>
          <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">
            {profile?.headline ?? "Your profile"}
          </h1>
          {profile?.summary && (
            <p className="mt-1 max-w-2xl text-sm text-slate-600">{profile.summary}</p>
          )}
        </div>
        <Link
          href="/onboarding"
          className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c]"
        >
          <Upload className="h-4 w-4" />
          {isEmpty ? "Upload your CV" : "Re-upload CV"}
        </Link>
      </header>

      {apiError && (
        <p className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          {apiError}
        </p>
      )}

      {isEmpty && (
        <p className="mt-6 rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
          Your profile is empty. Upload your CV and it will be filled in for you.
        </p>
      )}

      {profile && (
        <section className="mt-6">
          <h2 className="mb-2 text-sm font-semibold text-slate-500">Details</h2>
          <ProfileEditor profile={profile} />
        </section>
      )}

      {profile && !isEmpty && (
        <div className="mt-6 space-y-4">
          <Section icon={<Briefcase className="h-4 w-4" />} title="Experience">
            {profile.experiences.map((e) => (
              <li key={e.id} className="py-3">
                <p className="font-medium text-[#0F1B3D]">
                  {e.title ?? "Role"}
                  {e.company ? ` · ${e.company}` : ""}
                </p>
                <p className="text-xs text-slate-500">
                  {e.start_date ?? "?"} — {e.end_date ?? "present"}
                </p>
                {e.bullets.length > 0 && (
                  <ul className="mt-1 list-disc pl-5 text-sm text-slate-600">
                    {e.bullets.map((b, i) => (
                      <li key={i}>{b}</li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </Section>

          <Section icon={<Lightbulb className="h-4 w-4" />} title="Projects">
            {profile.projects.map((p) => (
              <li key={p.id} className="py-3">
                <p className="font-medium text-[#0F1B3D]">{p.name}</p>
                {p.description && (
                  <p className="text-sm text-slate-600">{p.description}</p>
                )}
                {p.tech.length > 0 && (
                  <p className="mt-1 text-xs text-slate-500">{p.tech.join(" · ")}</p>
                )}
              </li>
            ))}
          </Section>

          <Section icon={<GraduationCap className="h-4 w-4" />} title="Education">
            {profile.educations.map((e) => (
              <li key={e.id} className="py-3">
                <p className="font-medium text-[#0F1B3D]">
                  {e.degree ?? "Study"}
                  {e.field ? `, ${e.field}` : ""}
                </p>
                <p className="text-xs text-slate-500">
                  {e.institution}
                  {e.end_year ? ` · ${e.end_year}` : ""}
                </p>
              </li>
            ))}
          </Section>

          {profile.skills.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-500">
                <Sparkles className="h-4 w-4" /> Skills
              </h2>
              <ul className="mt-3 flex flex-wrap gap-2">
                {profile.skills.map((s) => (
                  <li
                    key={s.skill_id}
                    className="rounded-full bg-slate-100 px-3 py-1 text-sm text-[#0F1B3D]"
                  >
                    {s.name}
                    {s.level ? ` · ${s.level}/5` : ""}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </main>
  );
}

function Section({
  icon,
  title,
  children,
}: {
  icon: React.ReactNode;
  title: string;
  children: React.ReactNode[];
}) {
  if (!children.length) return null;
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5">
      <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-500">
        {icon} {title}
      </h2>
      <ul className="mt-1 divide-y divide-slate-100">{children}</ul>
    </section>
  );
}
