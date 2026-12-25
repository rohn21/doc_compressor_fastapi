import { SlidersHorizontal } from "lucide-react";
import type {
  CompressionOptionsForm,
  CompressionPreset,
  TargetFormat,
} from "../types/api";

interface OptionsPanelProps {
  options: CompressionOptionsForm;
  onChange: (next: CompressionOptionsForm) => void;
}

const PRESETS: { value: CompressionPreset; label: string; desc: string }[] = [
  { value: "high_quality", label: "High Quality", desc: "Minimal loss" },
  { value: "balanced", label: "Balanced", desc: "Recommended" },
  { value: "medium", label: "Medium", desc: "Smaller files" },
  { value: "maximum", label: "Maximum", desc: "Smallest size" },
];

const TARGET_SIZES = ["50KB", "100KB", "200KB", "500KB", "1MB"];

export function OptionsPanel({ options, onChange }: OptionsPanelProps) {
  const update = <K extends keyof CompressionOptionsForm>(
    key: K,
    value: CompressionOptionsForm[K],
  ) => onChange({ ...options, [key]: value });

  return (
    <div className="space-y-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
        <SlidersHorizontal className="h-4 w-4 text-indigo-400" />
        Compression Options
      </div>

      {/* Presets */}
      <div className="space-y-2">
        <label className="text-xs font-medium uppercase tracking-wide text-slate-400">
          Preset
        </label>
        <div className="grid grid-cols-2 gap-2">
          {PRESETS.map((p) => {
            const active = options.preset === p.value;
            return (
              <button
                key={p.value}
                type="button"
                onClick={() => update("preset", p.value)}
                className={`rounded-xl border px-3 py-2 text-left transition ${
                  active
                    ? "border-indigo-400 bg-indigo-500/15 text-indigo-100"
                    : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-600"
                }`}
              >
                <div className="text-sm font-medium">{p.label}</div>
                <div className="text-xs text-slate-400">{p.desc}</div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Target Size */}
      <div className="space-y-2">
        <label className="text-xs font-medium uppercase tracking-wide text-slate-400">
          Target Size (optional)
        </label>
        <div className="flex flex-wrap gap-1.5">
          {TARGET_SIZES.map((sz) => {
            const active = options.targetSize === sz;
            return (
              <button
                key={sz}
                type="button"
                onClick={() => update("targetSize", active ? "" : sz)}
                className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                  active
                    ? "border-indigo-400 bg-indigo-500/20 text-indigo-200"
                    : "border-slate-800 bg-slate-950/60 text-slate-400 hover:text-slate-200"
                }`}
              >
                {sz}
              </button>
            );
          })}
        </div>
        <input
          type="text"
          value={options.targetSize}
          onChange={(e) => update("targetSize", e.target.value)}
          placeholder="e.g. 150KB or 1MB"
          className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
        />
      </div>

      {/* Quality & Max Dimension */}
      <div className="grid grid-cols-2 gap-3">
        <div className="space-y-1.5">
          <label className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Quality {options.quality ? `(${options.quality})` : "(auto)"}
          </label>
          <input
            type="number"
            min={1}
            max={100}
            value={options.quality}
            onChange={(e) => update("quality", e.target.value)}
            placeholder="1–100"
            className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
          />
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Max Dimension
          </label>
          <input
            type="number"
            min={1}
            value={options.maxDimension}
            onChange={(e) => update("maxDimension", e.target.value)}
            placeholder="e.g. 1200 px"
            className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none"
          />
        </div>
      </div>

      {/* Target Format */}
      <div className="space-y-1.5">
        <label className="text-xs font-medium uppercase tracking-wide text-slate-400">
          Output Format (images)
        </label>
        <select
          value={options.targetFormat}
          onChange={(e) => update("targetFormat", e.target.value as TargetFormat)}
          className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-400 focus:outline-none"
        >
          <option value="">Keep original format</option>
          <option value="jpeg">JPEG (.jpg)</option>
          <option value="png">PNG (.png)</option>
          <option value="webp">WebP (.webp)</option>
        </select>
      </div>

      {/* Async Mode */}
      <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5">
        <div>
          <div className="text-sm font-medium text-slate-200">Async Worker Mode</div>
          <div className="text-xs text-slate-400">Queue via Celery & poll live status</div>
        </div>
        <input
          type="checkbox"
          checked={options.asyncMode}
          onChange={(e) => update("asyncMode", e.target.checked)}
          className="h-4 w-4 accent-indigo-500"
        />
      </label>
    </div>
  );
}
