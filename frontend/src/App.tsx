import { Activity, ArrowLeftRight, Layers, Loader2, Minimize2, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import {
  checkHealth,
  fetchBatch,
  fetchJob,
  isBatchTerminal,
  isJobTerminal,
  submitBatch,
  submitSingleJob,
} from "./api/client";
import { BatchCard } from "./components/BatchCard";
import { ConvertPanel } from "./components/ConvertPanel";
import { Dropzone } from "./components/Dropzone";
import { JobCard } from "./components/JobCard";
import { OptionsPanel } from "./components/OptionsPanel";
import type {
  BatchResponse,
  CompressionOptionsForm,
  HealthResponse,
  JobResponse,
} from "./types/api";

type HistoryItem =
  | { kind: "job"; data: JobResponse }
  | { kind: "batch"; data: BatchResponse };

const DEFAULT_OPTIONS: CompressionOptionsForm = {
  preset: "balanced",
  targetSize: "",
  quality: "",
  maxDimension: "",
  targetFormat: "",
  asyncMode: false,
};

export default function App() {
  const [mode, setMode] = useState<"single" | "batch" | "convert">("single");
  const [files, setFiles] = useState<File[]>([]);
  const [options, setOptions] = useState<CompressionOptionsForm>(DEFAULT_OPTIONS);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState(false);

  // Check backend health on mount
  useEffect(() => {
    let active = true;
    const pollHealth = async () => {
      try {
        const res = await checkHealth();
        if (active) {
          setHealth(res);
          setHealthError(false);
        }
      } catch {
        if (active) setHealthError(true);
      }
    };
    void pollHealth();
    const timer = window.setInterval(() => void pollHealth(), 30_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  // Poll non-terminal async jobs & batches every 1.2s
  useEffect(() => {
    const hasPending = history.some((item) =>
      item.kind === "job" ? !isJobTerminal(item.data.status) : !isBatchTerminal(item.data.status),
    );
    if (!hasPending) return;

    const timer = window.setInterval(async () => {
      const updates = await Promise.all(
        history.map(async (item): Promise<HistoryItem> => {
          try {
            if (item.kind === "job" && !isJobTerminal(item.data.status)) {
              return { kind: "job", data: await fetchJob(item.data.id) };
            }
            if (item.kind === "batch" && !isBatchTerminal(item.data.status)) {
              return { kind: "batch", data: await fetchBatch(item.data.id) };
            }
          } catch {
            // Keep last known state on transient poll failure
          }
          return item;
        }),
      );
      setHistory(updates);
    }, 1200);

    return () => window.clearInterval(timer);
  }, [history]);

  const handleModeSwitch = (nextMode: "single" | "batch" | "convert") => {
    setMode(nextMode);
    if (nextMode === "single") {
      setFiles(files.slice(0, 1));
    }
    setError(null);
  };

  const handleSubmit = async () => {
    if (files.length === 0) return;
    setSubmitting(true);
    setError(null);

    try {
      if (mode === "single") {
        const job = await submitSingleJob(files[0], options);
        setHistory((prev) => [{ kind: "job", data: job }, ...prev]);
      } else {
        const batch = await submitBatch(files, options);
        setHistory((prev) => [{ kind: "batch", data: batch }, ...prev]);
      }
      setFiles([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Compression request failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Header */}
      <header className="border-b border-slate-800/80 bg-slate-950/80 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-indigo-500/20 p-2 text-indigo-300">
              <Minimize2 className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-semibold tracking-tight text-white">Doc Compressor</h1>
              <p className="text-xs text-slate-400">Image & PDF optimization platform</p>
            </div>
          </div>

          <div
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${
              healthError
                ? "border-rose-500/30 bg-rose-500/10 text-rose-300"
                : health
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-slate-700 bg-slate-900 text-slate-400"
            }`}
          >
            <Activity className="h-3.5 w-3.5" />
            {healthError
              ? "API offline"
              : health
                ? `API ${health.status} · DB ${health.database}`
                : "Checking API…"}
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-6xl space-y-8 px-4 py-8 sm:px-6">
        {/* Mode Toggle */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900 p-1">
            <button
              type="button"
              onClick={() => handleModeSwitch("single")}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition ${
                mode === "single"
                  ? "bg-indigo-500 text-white shadow"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Sparkles className="h-4 w-4" />
              Single File
            </button>
            <button
              type="button"
              onClick={() => handleModeSwitch("batch")}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition ${
                mode === "batch"
                  ? "bg-indigo-500 text-white shadow"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Layers className="h-4 w-4" />
              Batch Upload
            </button>
            <button
              type="button"
              onClick={() => handleModeSwitch("convert")}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition ${
                mode === "convert"
                  ? "bg-indigo-500 text-white shadow"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <ArrowLeftRight className="h-4 w-4" />
              Convert Format
            </button>
          </div>
        </div>

        {mode === "convert" ? (
          <ConvertPanel />
        ) : (
          <>
            {/* Upload + Options Grid */}
            <div className="grid gap-6 lg:grid-cols-12">
              <div className="space-y-4 lg:col-span-7">
                <Dropzone mode={mode} files={files} onFilesChange={setFiles} />

            {error && (
              <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
                {error}
              </div>
            )}

            <button
              type="button"
              disabled={files.length === 0 || submitting}
              onClick={() => void handleSubmit()}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-500 px-5 py-3 text-sm font-semibold text-white shadow-lg shadow-indigo-500/20 transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {options.asyncMode ? "Queueing…" : "Compressing…"}
                </>
              ) : mode === "single" ? (
                "Compress File"
              ) : (
                `Compress ${files.length || ""} File${files.length === 1 ? "" : "s"}`
              )}
            </button>
          </div>

          <div className="lg:col-span-5">
            <OptionsPanel options={options} onChange={setOptions} />
          </div>
        </div>

        {/* Results History */}
        {history.length > 0 && (
          <section className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-100">Results</h2>
              <button
                type="button"
                onClick={() => setHistory([])}
                className="text-xs text-slate-400 hover:text-slate-200"
              >
                Clear history
              </button>
            </div>
            <div className="space-y-3">
              {history.map((item) =>
                item.kind === "job" ? (
                  <JobCard key={item.data.id} job={item.data} />
                ) : (
                  <BatchCard key={item.data.id} batch={item.data} />
                ),
              )}
            </div>
          </section>
        )}
          </>
        )}
      </main>
    </div>
  );
}
