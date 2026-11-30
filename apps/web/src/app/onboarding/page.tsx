"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  Briefcase,
  Check,
  GraduationCap,
  Lightbulb,
  Sparkles,
} from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import {
  getProfile,
  updateProfile,
  uploadCv,
  type CvUploadResponse,
  type Profile,
} from "@/lib/api";
import { CvDropzone } from "@/components/cv-dropzone";

const STEPS = ["Upload CV", "Review profile", "Preferences"] as const;

export default function OnboardingPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [meta, setMeta] = useState<Omit<CvUploadResponse, "profile"> | null>(null);

  useEffect(() => {
    const supabase = createClient();
    supabase.auth.getSession().then(({ data }) => {
      const t = data.session?.access_token ?? null;
      if (!t) {
        router.replace("/login?next=/onboarding");
        return;
      }
      setToken(t);
      // Someone returning mid-onboarding should land on their existing data.
      getProfile(t)
        .then((p) => {
          setProfile(p);
          if (p.experiences.length || p.skills.length) setStep(1);
        })
        .catch(() => undefined);
    });
  }, [router]);

  async function handleFile(file: File) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      const result = await uploadCv(token, file);
      setProfile(result.profile);
      setMeta({
        extracted_characters: result.extracted_characters,
        pages: result.pages,
        model: result.model,
        warnings: result.warnings,
      });
      setStep(1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function savePreferences(patch: Parameters<typeof updateProfile>[1]) {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      setProfile(await updateProfile(token, patch));
      router.push("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto min-h-screen max-w-3xl px-6 py-10">
      <p className="text-xs font-semibold tracking-wide text-[#14B8A6] uppercase">
        Getting started
      </p>
      <h1 className="mt-1 text-2xl font-bold text-[#0F1B3D]">
        Let&apos;s build your profile
      </h1>

      <ol className="mt-6 flex gap-2" aria-label="Progress">
        {STEPS.map((label, i) => (
          <li key={label} className="flex-1">
            <div
              className={`h-1.5 rounded-full ${
                i <= step ? "bg-[#14B8A6]" : "bg-slate-200"
              }`}
            />
            <span
              className={`mt-2 block text-xs ${
                i <= step ? "font-medium text-[#0F1B3D]" : "text-slate-400"
              }`}
            >
              {i < step ? <Check className="mr-1 inline h-3 w-3" /> : null}
              {label}
            </span>
          </li>
        ))}
      </ol>

      {error && (
        <div
          role="alert"
          className="mt-6 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {step === 0 && (
        <section className="mt-8">
          <CvDropzone onFile={handleFile} busy={busy} />
          <p className="mt-4 text-sm text-slate-500">
            We read your CV to pre-fill your profile. Nothing is sent anywhere
            and no application is ever submitted without your approval.
          </p>
        </section>
      )}

      {step === 1 && profile && (
        <ReviewStep
          profile={profile}
          meta={meta}
          onBack={() => setStep(0)}
          onNext={() => setStep(2)}
        />
      )}

      {step === 2 && profile && (
        <PreferencesStep profile={profile} busy={busy} onSave={savePreferences} />
      )}
    </main>
  );
}

function ReviewStep({
  profile,
  meta,
  onBack,
  onNext,
}: {
  profile: Profile;
  meta: Omit<CvUploadResponse, "profile"> | null;
  onBack: () => void;
  onNext: () => void;
}) {
  const empty =
    !profile.experiences.length &&
    !profile.projects.length &&
    !profile.educations.length &&
    !profile.skills.length;

  return (
    <section className="mt-8 space-y-4">
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-lg font-semibold text-[#0F1B3D]">
          {profile.headline ?? "Your profile"}
        </h2>
        {profile.summary && (
          <p className="mt-1 text-sm text-slate-600">{profile.summary}</p>
        )}
        <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-600">
          {profile.location_country && (
            <div>
              <dt className="inline text-slate-400">Country: </dt>
              <dd className="inline">{profile.location_country}</dd>
            </div>
          )}
          {profile.seniority && (
            <div>
              <dt className="inline text-slate-400">Level: </dt>
              <dd className="inline">{profile.seniority}</dd>
            </div>
          )}
          {profile.years_experience !== null && (
            <div>
              <dt className="inline text-slate-400">Experience: </dt>
              <dd className="inline">{profile.years_experience} yrs</dd>
            </div>
          )}
        </dl>
      </div>

      {empty && (
        <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          Nothing structured was found in that CV. You can still continue and
          add your experience by hand.
        </p>
      )}

      <Card icon={<Briefcase className="h-4 w-4" />} title="Experience">
        {profile.experiences.map((e) => (
          <li key={e.id} className="py-2">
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
      </Card>

      <Card icon={<Lightbulb className="h-4 w-4" />} title="Projects">
        {profile.projects.map((p) => (
          <li key={p.id} className="py-2">
            <p className="font-medium text-[#0F1B3D]">{p.name}</p>
            {p.description && (
              <p className="text-sm text-slate-600">{p.description}</p>
            )}
            {p.tech.length > 0 && (
              <p className="mt-1 text-xs text-slate-500">{p.tech.join(" · ")}</p>
            )}
          </li>
        ))}
      </Card>

      <Card icon={<GraduationCap className="h-4 w-4" />} title="Education">
        {profile.educations.map((e) => (
          <li key={e.id} className="py-2">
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
      </Card>

      {profile.skills.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-500">
            <Sparkles className="h-4 w-4" /> Skills
          </h3>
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

      {meta && (
        <p className="text-xs text-slate-400">
          Read {meta.pages} page{meta.pages === 1 ? "" : "s"} (
          {meta.extracted_characters.toLocaleString()} characters) with{" "}
          {meta.model}.
          {meta.warnings.map((w) => (
            <span key={w} className="block text-[#B45309]">
              {w}
            </span>
          ))}
        </p>
      )}

      <div className="flex gap-3 pt-2">
        <button
          onClick={onBack}
          className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          Upload a different CV
        </button>
        <button
          onClick={onNext}
          className="rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c]"
        >
          Looks right
        </button>
      </div>
    </section>
  );
}

function Card({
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
    <div className="rounded-xl border border-slate-200 bg-white p-5">
      <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-500">
        {icon} {title}
      </h3>
      <ul className="mt-2 divide-y divide-slate-100">{children}</ul>
    </div>
  );
}

function PreferencesStep({
  profile,
  busy,
  onSave,
}: {
  profile: Profile;
  busy: boolean;
  onSave: (patch: Parameters<typeof updateProfile>[1]) => void;
}) {
  const [roles, setRoles] = useState(profile.target_roles.join(", "));
  const [salary, setSalary] = useState(profile.min_salary_usd?.toString() ?? "");
  const [types, setTypes] = useState<string[]>(profile.employment_types);

  const OPTIONS = ["full_time", "contract", "part_time", "internship"];

  return (
    <section className="mt-8 space-y-5">
      <Field label="Target roles" hint="Comma separated, e.g. Backend Engineer, Python Developer">
        <input
          value={roles}
          onChange={(e) => setRoles(e.target.value)}
          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          placeholder="Backend Engineer, Platform Engineer"
        />
      </Field>

      <Field label="Employment types">
        <div className="flex flex-wrap gap-2">
          {OPTIONS.map((opt) => {
            const on = types.includes(opt);
            return (
              <button
                key={opt}
                type="button"
                aria-pressed={on}
                onClick={() =>
                  setTypes(on ? types.filter((t) => t !== opt) : [...types, opt])
                }
                className={`rounded-full px-3 py-1 text-sm ${
                  on
                    ? "bg-[#14B8A6] text-white"
                    : "border border-slate-300 text-slate-600"
                }`}
              >
                {opt.replace("_", " ")}
              </button>
            );
          })}
        </div>
      </Field>

      <Field label="Minimum salary (USD / year)" hint="Leave blank if you have no minimum">
        <input
          value={salary}
          inputMode="numeric"
          onChange={(e) => setSalary(e.target.value.replace(/[^0-9]/g, ""))}
          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          placeholder="24000"
        />
      </Field>

      <button
        disabled={busy}
        onClick={() =>
          onSave({
            target_roles: roles
              .split(",")
              .map((r) => r.trim())
              .filter(Boolean),
            employment_types: types,
            min_salary_usd: salary ? Number(salary) : null,
          })
        }
        className="rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c] disabled:opacity-60"
      >
        {busy ? "Saving…" : "Finish"}
      </button>
    </section>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <label className="block text-sm font-medium text-[#0F1B3D]">{label}</label>
      {hint && <p className="mb-1 text-xs text-slate-500">{hint}</p>}
      <div className="mt-1">{children}</div>
    </div>
  );
}
