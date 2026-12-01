"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Check, Loader2, Pencil, Trash2, X } from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import {
  deleteExperience,
  updateProfile,
  type Profile,
  type ProfileUpdate,
} from "@/lib/api";

const SENIORITIES = ["intern", "junior", "mid", "senior"] as const;
const EMPLOYMENT_TYPES = ["full_time", "contract", "part_time", "internship"] as const;

async function token(): Promise<string | null> {
  const { data } = await createClient().auth.getSession();
  return data.session?.access_token ?? null;
}

/**
 * Editable profile (week 2 day 5).
 *
 * The CV import is a draft, not the truth: extraction misses things and
 * occasionally mislabels them, so every field it fills has to be correctable
 * before week 4 generates documents from it.
 */
export function ProfileEditor({ profile }: { profile: Profile }) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [form, setForm] = useState({
    headline: profile.headline ?? "",
    summary: profile.summary ?? "",
    location_country: profile.location_country ?? "",
    timezone: profile.timezone ?? "",
    seniority: profile.seniority ?? "",
    years_experience: profile.years_experience?.toString() ?? "",
    min_salary_usd: profile.min_salary_usd?.toString() ?? "",
    target_roles: profile.target_roles.join(", "),
    employment_types: profile.employment_types,
  });

  function set<K extends keyof typeof form>(key: K, value: (typeof form)[K]) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const t = await token();
      if (!t) {
        router.replace("/login?next=/profile");
        return;
      }
      const patch: ProfileUpdate = {
        headline: form.headline.trim() || null,
        summary: form.summary.trim() || null,
        location_country: form.location_country.trim().toUpperCase() || null,
        timezone: form.timezone.trim() || null,
        seniority: form.seniority || null,
        years_experience: form.years_experience
          ? Number(form.years_experience)
          : null,
        min_salary_usd: form.min_salary_usd ? Number(form.min_salary_usd) : null,
        target_roles: form.target_roles
          .split(",")
          .map((r) => r.trim())
          .filter(Boolean),
        employment_types: form.employment_types,
      };
      await updateProfile(t, patch);
      setEditing(false);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  async function removeExperience(id: string) {
    setBusy(true);
    setError(null);
    try {
      const t = await token();
      if (!t) return;
      await deleteExperience(t, id);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove.");
    } finally {
      setBusy(false);
    }
  }

  if (!editing) {
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-5">
          <dl className="grid flex-1 gap-x-8 gap-y-2 text-sm sm:grid-cols-2">
            <Row label="Headline" value={profile.headline} />
            <Row label="Country" value={profile.location_country} />
            <Row label="Seniority" value={profile.seniority} />
            <Row
              label="Years of experience"
              value={profile.years_experience?.toString() ?? null}
            />
            <Row
              label="Target roles"
              value={profile.target_roles.join(", ") || null}
            />
            <Row
              label="Employment types"
              value={
                profile.employment_types.map((t) => t.replace("_", " ")).join(", ") ||
                null
              }
            />
            <Row
              label="Minimum salary"
              value={
                profile.min_salary_usd
                  ? `$${profile.min_salary_usd.toLocaleString()}`
                  : null
              }
            />
            <Row label="Timezone" value={profile.timezone} />
          </dl>
          <button
            onClick={() => setEditing(true)}
            className="flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <Pencil className="h-4 w-4" /> Edit
          </button>
        </div>

        {profile.experiences.length > 0 && (
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <h3 className="text-sm font-semibold text-slate-500">
              Experience ({profile.experiences.length})
            </h3>
            <ul className="mt-2 divide-y divide-slate-100">
              {profile.experiences.map((e) => (
                <li key={e.id} className="flex items-start justify-between gap-3 py-3">
                  <div>
                    <p className="font-medium text-[#0F1B3D]">
                      {e.title ?? "Role"}
                      {e.company ? ` · ${e.company}` : ""}
                    </p>
                    <p className="text-xs text-slate-500">
                      {e.start_date ?? "?"} — {e.end_date ?? "present"}
                    </p>
                  </div>
                  <button
                    onClick={() => removeExperience(e.id)}
                    disabled={busy}
                    aria-label={`Remove ${e.title ?? "experience"}`}
                    className="rounded p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600 disabled:opacity-50"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {error && (
          <p className="text-sm text-[#B45309]" role="alert">
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4 rounded-xl border border-[#14B8A6]/40 bg-white p-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Headline">
          <input
            value={form.headline}
            onChange={(e) => set("headline", e.target.value)}
            className="input"
            placeholder="Junior Backend Engineer"
          />
        </Field>
        <Field label="Country" hint="Two-letter code, e.g. ET">
          <input
            value={form.location_country}
            maxLength={2}
            onChange={(e) => set("location_country", e.target.value.toUpperCase())}
            className="input"
            placeholder="ET"
          />
        </Field>
        <Field label="Seniority">
          <select
            value={form.seniority}
            onChange={(e) => set("seniority", e.target.value)}
            className="input"
          >
            <option value="">Not set</option>
            {SENIORITIES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Years of experience">
          <input
            value={form.years_experience}
            inputMode="decimal"
            onChange={(e) =>
              set("years_experience", e.target.value.replace(/[^0-9.]/g, ""))
            }
            className="input"
            placeholder="3"
          />
        </Field>
        <Field label="Timezone" hint="e.g. Africa/Addis_Ababa">
          <input
            value={form.timezone}
            onChange={(e) => set("timezone", e.target.value)}
            className="input"
          />
        </Field>
        <Field label="Minimum salary (USD / year)">
          <input
            value={form.min_salary_usd}
            inputMode="numeric"
            onChange={(e) =>
              set("min_salary_usd", e.target.value.replace(/[^0-9]/g, ""))
            }
            className="input"
            placeholder="24000"
          />
        </Field>
      </div>

      <Field label="Target roles" hint="Comma separated">
        <input
          value={form.target_roles}
          onChange={(e) => set("target_roles", e.target.value)}
          className="input"
          placeholder="Backend Engineer, Platform Engineer"
        />
      </Field>

      <Field label="Summary">
        <textarea
          value={form.summary}
          onChange={(e) => set("summary", e.target.value)}
          rows={3}
          className="input"
        />
      </Field>

      <Field label="Employment types">
        <div className="flex flex-wrap gap-2">
          {EMPLOYMENT_TYPES.map((opt) => {
            const on = form.employment_types.includes(opt);
            return (
              <button
                key={opt}
                type="button"
                aria-pressed={on}
                onClick={() =>
                  set(
                    "employment_types",
                    on
                      ? form.employment_types.filter((t) => t !== opt)
                      : [...form.employment_types, opt]
                  )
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

      {error && (
        <p className="text-sm text-[#B45309]" role="alert">
          {error}
        </p>
      )}

      <div className="flex gap-3">
        <button
          onClick={save}
          disabled={busy}
          className="flex items-center gap-2 rounded-lg bg-[#0F1B3D] px-4 py-2 text-sm font-medium text-white hover:bg-[#1a2b5c] disabled:opacity-60"
        >
          {busy ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Check className="h-4 w-4" />
          )}
          Save
        </button>
        <button
          onClick={() => {
            setEditing(false);
            setError(null);
          }}
          className="flex items-center gap-2 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <X className="h-4 w-4" /> Cancel
        </button>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-slate-400">{label}</dt>
      <dd className="text-[#0F1B3D]">{value || "—"}</dd>
    </div>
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
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
      <div className="mt-1">{children}</div>
    </div>
  );
}
