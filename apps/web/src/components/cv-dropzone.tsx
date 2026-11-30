"use client";

import { useRef, useState, type DragEvent } from "react";
import { FileText, Loader2, UploadCloud } from "lucide-react";

const MAX_BYTES = 10 * 1024 * 1024;

export function CvDropzone({
  onFile,
  busy,
}: {
  onFile: (file: File) => void;
  busy: boolean;
}) {
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  function accept(file: File | undefined) {
    setLocalError(null);
    if (!file) return;
    // Mirror the server's limits so obvious mistakes fail instantly. The
    // server still re-checks: this is convenience, not validation.
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setLocalError("That is not a PDF. Export your CV as PDF and try again.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setLocalError("That file is larger than 10 MB.");
      return;
    }
    onFile(file);
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    if (!busy) accept(e.dataTransfer.files?.[0]);
  }

  return (
    <div>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => !busy && inputRef.current?.click()}
        role="button"
        tabIndex={0}
        aria-label="Upload your CV as a PDF"
        onKeyDown={(e) => {
          if ((e.key === "Enter" || e.key === " ") && !busy) inputRef.current?.click();
        }}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-14 text-center transition ${
          dragging
            ? "border-[#14B8A6] bg-teal-50"
            : "border-slate-300 bg-white hover:border-[#14B8A6]"
        } ${busy ? "pointer-events-none opacity-60" : ""}`}
      >
        {busy ? (
          <>
            <Loader2 className="h-8 w-8 animate-spin text-[#14B8A6]" />
            <p className="mt-3 font-medium text-[#0F1B3D]">Reading your experience…</p>
            <p className="mt-1 text-sm text-slate-500">
              This runs on your machine, so it can take a minute.
            </p>
          </>
        ) : (
          <>
            <UploadCloud className="h-8 w-8 text-[#14B8A6]" />
            <p className="mt-3 font-medium text-[#0F1B3D]">
              Drop your CV here, or click to choose
            </p>
            <p className="mt-1 flex items-center gap-1 text-sm text-slate-500">
              <FileText className="h-3.5 w-3.5" /> PDF, up to 10 MB
            </p>
          </>
        )}
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf"
          className="hidden"
          onChange={(e) => accept(e.target.files?.[0])}
        />
      </div>
      {localError && (
        <p className="mt-3 text-sm text-[#B45309]" role="alert">
          {localError}
        </p>
      )}
    </div>
  );
}
