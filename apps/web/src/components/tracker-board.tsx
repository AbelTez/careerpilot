"use client";

import { useOptimistic, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { AlertTriangle, FileText, GripVertical } from "lucide-react";
import { createClient } from "@/lib/supabase/client";
import { changeApplicationStatus, type ApplicationSummary } from "@/lib/api";

/**
 * Tracker kanban (doc 08 screen 7, week 6 day 2).
 *
 * Drag moves an application, but only along a transition the API allows: the
 * state machine is the authority, so the board refuses the drop locally and
 * the server would refuse it anyway. Doc 02 rule 1 means PENDING_APPROVAL can
 * never be dragged to Submitted, which is exactly what a kanban would
 * otherwise invite.
 */
type Column = { label: string; statuses: string[]; dropTo: string | null };

const COLUMNS: Column[] = [
  { label: "Preparing", statuses: ["MATCHED", "PREPARING", "FAILED"], dropTo: null },
  { label: "Ready", statuses: ["DRAFT_READY", "PENDING_APPROVAL"], dropTo: null },
  { label: "Approved", statuses: ["APPROVED"], dropTo: null },
  { label: "Submitted", statuses: ["SUBMITTED"], dropTo: null },
  { label: "Interview", statuses: ["INTERVIEW"], dropTo: "INTERVIEW" },
  { label: "Outcome", statuses: ["OFFER", "REJECTED", "CANCELLED"], dropTo: "REJECTED" },
];

// Mirrors app/applications/state.py. Kept deliberately narrow: only the
// outcome moves are draggable, because everything earlier needs the review
// screen's approval gate rather than a drag.
const DRAGGABLE_FROM: Record<string, string[]> = {
  SUBMITTED: ["INTERVIEW", "REJECTED"],
  INTERVIEW: ["OFFER", "REJECTED"],
};

function canDrop(from: string, to: string | null): boolean {
  if (!to) return false;
  return (DRAGGABLE_FROM[from] ?? []).includes(to);
}

export function TrackerBoard({
  applications,
}: {
  applications: ApplicationSummary[];
}) {
  const router = useRouter();
  const [, startTransition] = useTransition();
  const [items, moveItem] = useOptimistic(
    applications,
    (current: ApplicationSummary[], moved: { id: string; status: string }) =>
      current.map((a) => (a.id === moved.id ? { ...a, status: moved.status } : a))
  );
  const [dragging, setDragging] = useState<ApplicationSummary | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function drop(column: Column) {
    const app = dragging;
    setDragging(null);
    setHovered(null);
    if (!app || !column.dropTo || !canDrop(app.status, column.dropTo)) return;

    setError(null);
    startTransition(() => moveItem({ id: app.id, status: column.dropTo! }));
    try {
      const { data } = await createClient().auth.getSession();
      const token = data.session?.access_token;
      if (!token) {
        router.replace("/login?next=/applications");
        return;
      }
      await changeApplicationStatus(token, app.id, column.dropTo, "moved on the tracker");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not move that card.");
      router.refresh();
    }
  }

  return (
    <div>
      {error && (
        <p
          className="mb-3 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"
          role="alert"
        >
          <AlertTriangle className="h-4 w-4" />
          {error}
        </p>
      )}

      <p className="mb-3 text-xs text-slate-500">
        Drag a submitted application to Interview or Outcome. Earlier stages move
        through the review screen, so approval is never skipped.
      </p>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-6">
        {COLUMNS.map((column) => {
          const cards = items.filter((a) => column.statuses.includes(a.status));
          const willAccept =
            dragging !== null && canDrop(dragging.status, column.dropTo);
          const isTarget = hovered === column.label && willAccept;

          return (
            <section
              key={column.label}
              onDragOver={(e) => {
                if (willAccept) {
                  e.preventDefault();
                  setHovered(column.label);
                }
              }}
              onDragLeave={() => setHovered(null)}
              onDrop={() => drop(column)}
              className={`rounded-xl p-2 transition ${
                isTarget
                  ? "bg-teal-50 ring-2 ring-[#14B8A6]"
                  : willAccept
                    ? "bg-slate-50 ring-1 ring-dashed ring-slate-300"
                    : ""
              }`}
            >
              <h2 className="flex items-center justify-between px-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">
                {column.label}
                <span className="rounded-full bg-slate-100 px-2 text-slate-600">
                  {cards.length}
                </span>
              </h2>

              <ul className="mt-2 space-y-2">
                {cards.map((a) => {
                  const movable = (DRAGGABLE_FROM[a.status] ?? []).length > 0;
                  return (
                    <li
                      key={a.id}
                      draggable={movable}
                      onDragStart={() => setDragging(a)}
                      onDragEnd={() => setDragging(null)}
                      className={`rounded-xl border border-slate-200 bg-white p-3 ${
                        movable ? "cursor-grab active:cursor-grabbing" : ""
                      } ${dragging?.id === a.id ? "opacity-50" : ""}`}
                    >
                      <div className="flex items-start gap-1">
                        {movable && (
                          <GripVertical className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-300" />
                        )}
                        <div className="min-w-0">
                          <Link
                            href={`/applications/${a.id}`}
                            className="block text-sm font-medium text-[#0F1B3D] hover:underline"
                          >
                            {a.job_title ?? "Application"}
                          </Link>
                          <p className="mt-0.5 truncate text-xs text-slate-500">
                            {a.company ?? "Unknown"}
                          </p>
                          <p className="mt-1 flex items-center gap-1 text-xs text-slate-400">
                            <FileText className="h-3 w-3" />
                            {a.status.replace(/_/g, " ").toLowerCase()}
                          </p>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>
    </div>
  );
}
