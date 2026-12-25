import { Columns2, Download, MoveHorizontal, X } from "lucide-react";
import { useEffect, useState } from "react";
import { getJobDownloadUrl, getJobOriginalUrl } from "../api/client";
import type { JobResponse } from "../types/api";
import { formatBytes } from "../utils/format";

interface CompareModalProps {
  job: JobResponse;
  onClose: () => void;
}

export function CompareModal({ job, onClose }: CompareModalProps) {
  const isPdf = job.file_format === "pdf";
  const [viewMode, setViewMode] = useState<"slider" | "side">(isPdf ? "side" : "slider");
  const [splitPct, setSplitPct] = useState(50);

  const originalUrl = getJobOriginalUrl(job.id);
  const compressedUrl = getJobDownloadUrl(job.id, true);
  const downloadUrl = getJobDownloadUrl(job.id);

  const outputFormat =
    typeof job.job_metadata?.output_format === "string"
      ? job.job_metadata.output_format.toUpperCase()
      : job.file_format.toUpperCase();
  const width = job.job_metadata?.width;
  const height = job.job_metadata?.height;
  const quality = job.job_metadata?.quality;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-4 backdrop-blur-sm"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`Before and after preview for ${job.original_filename}`}
    >
      <div
        className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-5 py-3.5">
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-white">
              {job.original_filename}
            </h3>
            <p className="mt-0.5 text-xs text-slate-400">
              {formatBytes(job.original_size)} →{" "}
              <span className="font-medium text-slate-200">
                {job.output_size !== null ? formatBytes(job.output_size) : "—"}
              </span>{" "}
              <span
                className={`font-semibold ${
                  job.saved_percentage > 0 ? "text-emerald-400" : "text-amber-300"
                }`}
              >
                ({job.saved_percentage > 0
                  ? `-${job.saved_percentage}%`
                  : `+${Math.abs(job.saved_percentage)}%`})
              </span>
              {" · "}
              {job.file_format.toUpperCase()} → {outputFormat}
              {typeof width === "number" && typeof height === "number"
                ? ` · ${width}×${height}`
                : ""}
              {typeof quality === "number" ? ` · Q${quality}` : ""}
            </p>
          </div>

          <div className="flex items-center gap-2">
            {!isPdf && (
              <div className="inline-flex rounded-lg border border-slate-700 bg-slate-950 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setViewMode("slider")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    viewMode === "slider"
                      ? "bg-indigo-500 text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <MoveHorizontal className="h-3.5 w-3.5" />
                  Slider
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("side")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    viewMode === "side"
                      ? "bg-indigo-500 text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Columns2 className="h-3.5 w-3.5" />
                  Side-by-side
                </button>
              </div>
            )}

            <a
              href={downloadUrl}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-400"
            >
              <Download className="h-3.5 w-3.5" />
              Download
            </a>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
              aria-label="Close preview"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Comparison Viewport */}
        <div className="flex-1 overflow-auto bg-slate-950 p-4">
          {isPdf ? (
            <div className="grid h-[70vh] grid-cols-1 gap-4 md:grid-cols-2">
              <div className="flex flex-col overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
                <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-xs">
                  <span className="font-semibold text-slate-200">Original</span>
                  <span className="text-slate-400">{formatBytes(job.original_size)}</span>
                </div>
                <iframe
                  title="Original PDF"
                  src={originalUrl}
                  className="h-full w-full flex-1 bg-white"
                />
              </div>
              <div className="flex flex-col overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
                <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-xs">
                  <span className="font-semibold text-emerald-300">Compressed</span>
                  <span className="text-slate-400">
                    {job.output_size !== null ? formatBytes(job.output_size) : "—"}
                  </span>
                </div>
                <iframe
                  title="Compressed PDF"
                  src={compressedUrl}
                  className="h-full w-full flex-1 bg-white"
                />
              </div>
            </div>
          ) : viewMode === "slider" ? (
            <div className="mx-auto flex flex-col items-center gap-3">
              <div className="relative w-full max-w-4xl select-none overflow-hidden rounded-xl border border-slate-800 bg-[repeating-conic-gradient(#1e293b_0%_25%,#0f172a_0%_50%)_50%_/_20px_20px]">
                {/* Base layer: Compressed (After) */}
                <img
                  src={compressedUrl}
                  alt={`Compressed ${job.original_filename}`}
                  className="block max-h-[68vh] w-full object-contain"
                  draggable={false}
                />

                {/* Top clipped layer: Original (Before) */}
                <div
                  className="pointer-events-none absolute inset-0"
                  style={{ clipPath: `inset(0 ${100 - splitPct}% 0 0)` }}
                >
                  <img
                    src={originalUrl}
                    alt={`Original ${job.original_filename}`}
                    className="block h-full w-full object-contain"
                    draggable={false}
                  />
                </div>

                {/* Divider Handle */}
                <div
                  className="pointer-events-none absolute inset-y-0 w-0.5 bg-white shadow-[0_0_8px_rgba(0,0,0,0.8)]"
                  style={{ left: `${splitPct}%` }}
                >
                  <div className="absolute left-1/2 top-1/2 flex h-9 w-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-2 border-white bg-slate-900/90 text-white shadow-lg">
                    <MoveHorizontal className="h-4 w-4" />
                  </div>
                </div>

                {/* Labels */}
                <span className="pointer-events-none absolute left-3 top-3 rounded-md bg-slate-950/80 px-2.5 py-1 text-xs font-medium text-slate-100 backdrop-blur">
                  Before · {formatBytes(job.original_size)}
                </span>
                <span className="pointer-events-none absolute right-3 top-3 rounded-md bg-emerald-950/85 px-2.5 py-1 text-xs font-medium text-emerald-200 backdrop-blur">
                  After · {job.output_size !== null ? formatBytes(job.output_size) : "—"}
                </span>

                {/* Accessible interactive range overlay */}
                <input
                  type="range"
                  min={0}
                  max={100}
                  value={splitPct}
                  onChange={(e) => setSplitPct(Number(e.target.value))}
                  aria-label="Before and after comparison slider"
                  className="absolute inset-0 h-full w-full cursor-ew-resize opacity-0"
                />
              </div>
              <p className="text-xs text-slate-400">
                Drag left or right across the image to compare original vs compressed ({splitPct}%)
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
                <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-xs">
                  <span className="font-semibold text-slate-200">Before (Original)</span>
                  <span className="text-slate-400">{formatBytes(job.original_size)}</span>
                </div>
                <div className="flex items-center justify-center bg-[repeating-conic-gradient(#1e293b_0%_25%,#0f172a_0%_50%)_50%_/_20px_20px] p-2">
                  <img
                    src={originalUrl}
                    alt={`Original ${job.original_filename}`}
                    className="max-h-[64vh] w-full object-contain"
                  />
                </div>
              </div>
              <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
                <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-xs">
                  <span className="font-semibold text-emerald-300">After (Compressed)</span>
                  <span className="text-slate-400">
                    {job.output_size !== null ? formatBytes(job.output_size) : "—"}
                  </span>
                </div>
                <div className="flex items-center justify-center bg-[repeating-conic-gradient(#1e293b_0%_25%,#0f172a_0%_50%)_50%_/_20px_20px] p-2">
                  <img
                    src={compressedUrl}
                    alt={`Compressed ${job.original_filename}`}
                    className="max-h-[64vh] w-full object-contain"
                  />
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
