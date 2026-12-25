import { Archive, ChevronDown, ChevronUp } from "lucide-react";
import { useState } from "react";
import { getBatchDownloadUrl } from "../api/client";
import type { BatchResponse } from "../types/api";
import { formatBytes } from "../utils/format";
import { JobCard } from "./JobCard";
import { StatusBadge } from "./StatusBadge";

interface BatchCardProps {
  batch: BatchResponse;
}

export function BatchCard({ batch }: BatchCardProps) {
  const [expanded, setExpanded] = useState(true);
  const doneCount = batch.completed_files + batch.failed_files;
  const pct = batch.total_files > 0 ? Math.round((doneCount / batch.total_files) * 100) : 0;

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-slate-100">
              Batch #{batch.id.slice(0, 8)}
            </p>
            <StatusBadge status={batch.status} />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            {batch.completed_files} completed · {batch.failed_files} failed ·{" "}
            {batch.total_files} total
            {batch.aggregate_original_size > 0 && (
              <>
                {" · "}
                {formatBytes(batch.aggregate_original_size)} →{" "}
                <span className="text-slate-200">
                  {formatBytes(batch.aggregate_compressed_size)}
                </span>{" "}
                <span className="font-semibold text-emerald-400">
                  (-{batch.saved_percentage}%)
                </span>
              </>
            )}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {batch.completed_files > 0 && (
            <a
              href={getBatchDownloadUrl(batch.id)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-400"
            >
              <Archive className="h-3.5 w-3.5" />
              Download ZIP
            </a>
          )}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
            aria-label="Toggle batch files"
          >
            {expanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
        </div>
      </div>

      <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
        <div
          className="h-full rounded-full bg-indigo-400 transition-all duration-500"
          style={{ width: `${pct}%` }}
        />
      </div>

      {expanded && batch.jobs.length > 0 && (
        <div className="mt-3 space-y-2">
          {batch.jobs.map((job) => (
            <JobCard key={job.id} job={job} compact />
          ))}
        </div>
      )}
    </div>
  );
}
