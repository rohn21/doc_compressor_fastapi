import { AlertTriangle, Download, Eye, FileImage, FileText } from "lucide-react";
import { useState } from "react";
import { getJobDownloadUrl } from "../api/client";
import type { JobResponse } from "../types/api";
import { formatBytes } from "../utils/format";
import { CompareModal } from "./CompareModal";
import { StatusBadge } from "./StatusBadge";

interface JobCardProps {
  job: JobResponse;
  compact?: boolean;
}

export function JobCard({ job, compact = false }: JobCardProps) {
  const [showCompare, setShowCompare] = useState(false);
  const isPdf = job.file_format === "pdf";
  const outputFormat =
    typeof job.job_metadata?.output_format === "string"
      ? job.job_metadata.output_format
      : job.file_format;
  const width = job.job_metadata?.width;
  const height = job.job_metadata?.height;
  const quality = job.job_metadata?.quality;

  const canDownload = job.status === "COMPLETED" && Boolean(job.output_file_reference);
  const progressWidth =
    job.status === "COMPLETED" && job.saved_percentage > 0
      ? Math.min(100, job.saved_percentage)
      : 0;

  return (
    <div
      className={`rounded-xl border border-slate-800 bg-slate-900/70 ${
        compact ? "p-3" : "p-4"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <div className="rounded-lg bg-slate-800 p-2 text-indigo-300">
            {isPdf ? (
              <FileText className="h-4 w-4 text-rose-300" />
            ) : (
              <FileImage className="h-4 w-4" />
            )}
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <p className="truncate text-sm font-medium text-slate-100">
                {job.original_filename}
              </p>
              <StatusBadge status={job.status} />
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              {formatBytes(job.original_size)}
              {job.output_size !== null && (
                <>
                  {" "}→{" "}
                  <span className="font-medium text-slate-200">
                    {formatBytes(job.output_size)}
                  </span>
                </>
              )}
              {job.status === "COMPLETED" && (
                <span
                  className={`ml-2 font-semibold ${
                    job.saved_percentage > 0 ? "text-emerald-400" : "text-amber-300"
                  }`}
                >
                  {job.saved_percentage > 0
                    ? `-${job.saved_percentage}%`
                    : `+${Math.abs(job.saved_percentage)}%`}
                </span>
              )}
            </p>
          </div>
        </div>

        {canDownload && (
          <div className="flex items-center gap-2">
            {job.original_file_reference && (
              <button
                type="button"
                onClick={() => setShowCompare(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:border-slate-500 hover:bg-slate-700"
              >
                <Eye className="h-3.5 w-3.5" />
                Compare
              </button>
            )}
            <a
              href={getJobDownloadUrl(job.id)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-400"
            >
              <Download className="h-3.5 w-3.5" />
              Download
            </a>
          </div>
        )}
      </div>

      {job.status === "COMPLETED" && (
        <div className="mt-3 space-y-2">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full rounded-full bg-emerald-400 transition-all duration-500"
              style={{ width: `${progressWidth}%` }}
            />
          </div>
          <div className="flex flex-wrap gap-1.5 text-[11px] text-slate-300">
            <span className="rounded bg-slate-800 px-2 py-0.5 uppercase">{outputFormat}</span>
            {typeof width === "number" && typeof height === "number" && (
              <span className="rounded bg-slate-800 px-2 py-0.5">
                {width}×{height}
              </span>
            )}
            {typeof quality === "number" && (
              <span className="rounded bg-slate-800 px-2 py-0.5">Q{quality}</span>
            )}
            {job.target_achieved === true && (
              <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-emerald-300">
                Target hit
              </span>
            )}
            {job.target_achieved === false && (
              <span className="rounded bg-amber-500/20 px-2 py-0.5 text-amber-300">
                Target unreachable
              </span>
            )}
          </div>
        </div>
      )}

      {job.warning_message && (
        <div className="mt-2.5 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{job.warning_message}</span>
        </div>
      )}

      {job.error_message && (
        <div className="mt-2.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
          {job.error_message}
        </div>
      )}

      {showCompare && <CompareModal job={job} onClose={() => setShowCompare(false)} />}
    </div>
  );
}
