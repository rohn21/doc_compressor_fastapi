import { FileImage, FileText, Trash2, UploadCloud, X } from "lucide-react";
import { useRef, useState } from "react";
import { formatBytes } from "../utils/format";

interface DropzoneProps {
  mode: "single" | "batch";
  files: File[];
  onFilesChange: (files: File[]) => void;
}

const ACCEPTED = "image/jpeg,image/png,image/webp,application/pdf,.jpg,.jpeg,.png,.webp,.pdf";

export function Dropzone({ mode, files, onFilesChange }: DropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const handleIncoming = (list: FileList | null) => {
    if (!list || list.length === 0) return;
    const incoming = Array.from(list);
    if (mode === "single") {
      onFilesChange([incoming[0]]);
    } else {
      onFilesChange([...files, ...incoming].slice(0, 20));
    }
  };

  const totalSize = files.reduce((acc, f) => acc + f.size, 0);

  return (
    <div className="space-y-4">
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
          multiple={mode === "batch"}
          onChange={(e) => {
            handleIncoming(e.target.files);
            e.target.value = "";
          }}
        />
        <div className="mb-3 rounded-xl bg-indigo-500/15 p-3 text-indigo-300">
          <UploadCloud className="h-7 w-7" />
        </div>
        <p className="text-base font-medium text-slate-100">
          {mode === "single" ? "Drop an image or PDF here" : "Drop up to 20 images or PDFs here"}
        </p>
        <p className="mt-1 text-sm text-slate-400">
          Supports JPEG, PNG, WebP, and PDF · or click to browse
        </p>
      </div>

      {files.length > 0 && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
          <div className="mb-2 flex items-center justify-between px-1">
            <span className="text-xs font-medium text-slate-400">
              {files.length} file{files.length === 1 ? "" : "s"} selected · {formatBytes(totalSize)}
            </span>
            <button
              type="button"
              onClick={() => onFilesChange([])}
              className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-rose-300"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Clear
            </button>
          </div>
          <ul className="max-h-48 space-y-1.5 overflow-y-auto">
            {files.map((file, idx) => {
              const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
              return (
                <li
                  key={`${file.name}-${file.size}-${idx}`}
                  className="flex items-center justify-between rounded-lg bg-slate-950/70 px-3 py-2 text-sm"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    {isPdf ? (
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
                      onClick={() => onFilesChange(files.filter((_, i) => i !== idx))}
                      className="text-slate-500 hover:text-rose-300"
                      aria-label={`Remove ${file.name}`}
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
    </div>
  );
}
