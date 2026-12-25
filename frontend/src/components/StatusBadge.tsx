import { CheckCircle2, Clock, Loader2, XCircle } from "lucide-react";
import type { BatchStatus, JobStatus } from "../types/api";

const STYLES: Record<JobStatus | BatchStatus, string> = {
  PENDING: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  PROCESSING: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  COMPLETED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  PARTIAL: "bg-orange-500/15 text-orange-300 border-orange-500/30",
  FAILED: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  EXPIRED: "bg-slate-500/15 text-slate-300 border-slate-500/30",
};

export function StatusBadge({ status }: { status: JobStatus | BatchStatus }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${STYLES[status]}`}
    >
      {status === "PENDING" && <Clock className="h-3 w-3" />}
      {status === "PROCESSING" && <Loader2 className="h-3 w-3 animate-spin" />}
      {status === "COMPLETED" && <CheckCircle2 className="h-3 w-3" />}
      {(status === "FAILED" || status === "PARTIAL") && <XCircle className="h-3 w-3" />}
      {status}
    </span>
  );
}
