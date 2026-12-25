import {
  ArrowRight,
  Download,
  FileImage,
  FileText,
  Loader2,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { convertFiles, type ConvertApiResult } from "../api/client";
import { formatBytes } from "../utils/format";

interface ConvertHistoryItem extends ConvertApiResult {
  id: string;
  objectUrl: string;
}

const ACCEPTED =
  "image/jpeg,image/png,image/webp,image/bmp,image/tiff,image/gif,application/pdf,.docx,.doc,.jpg,.jpeg,.png,.webp,.bmp,.tiff,.tif,.gif,.pdf";

const FORMAT_MAP: Record<string, string[]> = {
  jpeg: ["png", "webp", "bmp", "tiff", "gif", "jpeg", "pdf"],
  png: ["jpeg", "webp", "bmp", "tiff", "gif", "png", "pdf"],
  webp: ["jpeg", "png", "bmp", "tiff", "gif", "webp", "pdf"],
  bmp: ["jpeg", "png", "webp", "tiff", "gif", "pdf"],
  tiff: ["jpeg", "png", "webp", "bmp", "gif", "pdf"],
  gif: ["jpeg", "png", "webp", "bmp", "tiff", "pdf"],
  pdf: ["png", "jpeg", "webp", "docx"],
  docx: ["pdf"],
};

const LABEL: Record<string, string> = {
  jpeg: "JPG / JPEG",
  png: "PNG",
  webp: "WebP",
  bmp: "BMP",
  tiff: "TIFF",
  gif: "GIF",
  pdf: "PDF",
  docx: "DOCX (Word)",
};

function detectExtFormat(file: File): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "jpg" || ext === "jpeg") return "jpeg";
  if (ext === "tif" || ext === "tiff") return "tiff";
  if (ext === "doc" || ext === "docx") return "docx";
  if (["png", "webp", "bmp", "gif", "pdf"].includes(ext)) return ext;
  return null;
}

export function ConvertPanel() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [targetFormat, setTargetFormat] = useState<string>("");
  const [quality, setQuality] = useState(85);
  const [dpi, setDpi] = useState(150);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<ConvertHistoryItem[]>([]);

  const availableTargets = useMemo(() => {
    if (files.length === 0) return [];
    if (files.length > 1) return ["pdf"];
    const src = detectExtFormat(files[0]);
    return src ? (FORMAT_MAP[src] ?? []) : ["png", "jpeg", "webp", "pdf", "docx"];
  }, [files]);

  useEffect(() => {
    if (availableTargets.length === 0) {
      setTargetFormat("");
    } else if (!availableTargets.includes(targetFormat)) {
      setTargetFormat(availableTargets[0]);
    }
  }, [availableTargets, targetFormat]);

  // Revoke object URLs on unmount to avoid leaking memory
  const resultsRef = useRef<ConvertHistoryItem[]>([]);
  resultsRef.current = results;
  useEffect(() => {
    return () => {
      for (const item of resultsRef.current) {
        URL.revokeObjectURL(item.objectUrl);
      }
    };
  }, []);

  const handleIncoming = (list: FileList | null) => {
    if (!list || list.length === 0) return;
    setFiles((prev) => [...prev, ...Array.from(list)].slice(0, 20));
    setError(null);
  };

  const handleConvert = async () => {
    if (files.length === 0 || !targetFormat) return;
    setSubmitting(true);
    setError(null);
    try {
      const converted = await convertFiles(files, targetFormat, quality, dpi);
      const objectUrl = URL.createObjectURL(converted.blob);
      setResults((prev) => [
        { ...converted, id: crypto.randomUUID(), objectUrl },
        ...prev,
      ]);
      setFiles([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Conversion failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const clearResults = () => {
    for (const item of results) {
      URL.revokeObjectURL(item.objectUrl);
    }
    setResults([]);
  };

  const showDpi =
    targetFormat === "pdf" ||
    (files.length === 1 && detectExtFormat(files[0]) === "pdf" && targetFormat !== "docx");
  const showQuality = targetFormat === "jpeg" || targetFormat === "webp";

  return (
    <div className="space-y-8">
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="space-y-4 lg:col-span-7">
          <div
            role="button"
            tabIndex={0}
            onClick={() => inputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") inputRef.current?.click();
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              handleIncoming(e.dataTransfer.files);
            }}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed p-10 text-center transition ${
              dragging
                ? "border-indigo-400 bg-indigo-500/10"
                : "border-slate-700 bg-slate-900/60 hover:border-slate-500 hover:bg-slate-900"
            }`}
          >
            <input
              ref={inputRef}
              type="file"
              className="hidden"
              accept={ACCEPTED}
              multiple
              onChange={(e) => {
                handleIncoming(e.target.files);
                e.target.value = "";
              }}
            />
            <div className="mb-3 rounded-xl bg-indigo-500/15 p-3 text-indigo-300">
              <UploadCloud className="h-7 w-7" />
            </div>
            <p className="text-base font-medium text-slate-100">
              Drop an image, PDF, or Word (.docx) file to convert
            </p>
            <p className="mt-1 text-sm text-slate-400">
              Image ↔ Image · PDF ↔ Image · PDF ↔ DOCX · Multiple images → single PDF
            </p>
          </div>

          {files.length > 0 && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
              <div className="mb-2 flex items-center justify-between px-1">
                <span className="text-xs font-medium text-slate-400">
                  {files.length} file{files.length === 1 ? "" : "s"} selected
                </span>
                <button
                  type="button"
                  onClick={() => setFiles([])}
                  className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-rose-300"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Clear
                </button>
              </div>
              <ul className="max-h-44 space-y-1.5 overflow-y-auto">
                {files.map((file, idx) => {
                  const ext = detectExtFormat(file);
                  const isDoc = ext === "pdf" || ext === "docx";
                  return (
                    <li
                      key={`${file.name}-${file.size}-${idx}`}
                      className="flex items-center justify-between rounded-lg bg-slate-950/70 px-3 py-2 text-sm"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        {isDoc ? (
                          <FileText className="h-4 w-4 shrink-0 text-rose-300" />
                        ) : (
                          <FileImage className="h-4 w-4 shrink-0 text-indigo-300" />
                        )}
                        <span className="truncate text-slate-200">{file.name}</span>
                      </div>
                      <div className="flex items-center gap-3 pl-3">
                        <span className="shrink-0 text-xs text-slate-400">
                          {formatBytes(file.size)}
                        </span>
                        <button
                          type="button"
                          onClick={() => setFiles(files.filter((_, i) => i !== idx))}
                          className="text-slate-500 hover:text-rose-300"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
              {error}
            </div>
          )}

          <button
            type="button"
            disabled={files.length === 0 || !targetFormat || submitting}
            onClick={() => void handleConvert()}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-500 px-5 py-3 text-sm font-semibold text-white shadow-lg shadow-indigo-500/20 transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Converting…
              </>
            ) : targetFormat ? (
              `Convert to ${LABEL[targetFormat] ?? targetFormat.toUpperCase()}`
            ) : (
              "Select a file to convert"
            )}
          </button>
        </div>

        <div className="space-y-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 lg:col-span-5">
          <div className="text-sm font-semibold text-slate-200">Target Format</div>

          {availableTargets.length === 0 ? (
            <p className="text-sm text-slate-400">
              Upload one or more files to see supported output formats.
            </p>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              {availableTargets.map((fmt) => {
                const active = targetFormat === fmt;
                return (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => setTargetFormat(fmt)}
                    className={`rounded-xl border px-3 py-2 text-sm font-medium transition ${
                      active
                        ? "border-indigo-400 bg-indigo-500/15 text-indigo-100"
                        : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-600"
                    }`}
                  >
                    {LABEL[fmt] ?? fmt.toUpperCase()}
                  </button>
                );
              })}
            </div>
          )}

          {files.length > 1 && (
            <p className="rounded-lg border border-indigo-500/20 bg-indigo-500/10 px-3 py-2 text-xs text-indigo-200">
              Multiple images will be merged into a single PDF in the order shown.
            </p>
          )}

          {showQuality && (
            <div className="space-y-1.5">
              <label className="text-xs font-medium uppercase tracking-wide text-slate-400">
                Quality ({quality})
              </label>
              <input
                type="range"
                min={1}
                max={100}
                value={quality}
                onChange={(e) => setQuality(Number(e.target.value))}
                className="w-full accent-indigo-500"
              />
            </div>
          )}

          {showDpi && (
            <div className="space-y-1.5">
              <label className="text-xs font-medium uppercase tracking-wide text-slate-400">
                Resolution ({dpi} DPI)
              </label>
              <input
                type="range"
                min={72}
                max={300}
                step={6}
                value={dpi}
                onChange={(e) => setDpi(Number(e.target.value))}
                className="w-full accent-indigo-500"
              />
            </div>
          )}
        </div>
      </div>

      {results.length > 0 && (
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-100">Converted Files</h2>
            <button
              type="button"
              onClick={clearResults}
              className="text-xs text-slate-400 hover:text-slate-200"
            >
              Clear history
            </button>
          </div>
          <div className="space-y-3">
            {results.map((item) => {
              const isImg = item.mediaType.startsWith("image/");
              return (
                <div
                  key={item.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                      {isImg && (
                        <img
                          src={item.objectUrl}
                          alt={item.filename}
                          className="h-12 w-12 shrink-0 rounded-lg border border-slate-700 object-cover"
                        />
                      )}
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-slate-100">
                          {item.filename}
                        </p>
                        <p className="mt-0.5 flex items-center gap-1.5 text-xs text-slate-400">
                          <span className="uppercase">{item.sourceFormat}</span>
                          <ArrowRight className="h-3 w-3" />
                          <span className="uppercase text-emerald-300">{item.targetFormat}</span>
                          <span>
                            · {formatBytes(item.originalSize)} → {formatBytes(item.outputSize)}
                          </span>
                        </p>
                      </div>
                    </div>

                    <a
                      href={item.objectUrl}
                      download={item.filename}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-400"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </a>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
