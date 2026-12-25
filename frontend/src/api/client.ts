import type {
  BatchResponse,
  BatchStatus,
  CompressionOptionsForm,
  HealthResponse,
  JobResponse,
  JobStatus,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
const V1 = `${API_BASE}/api/v1`;

export class ApiError extends Error {
  readonly status: number;
  readonly errorType: string;

  constructor(status: number, errorType: string, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.errorType = errorType;
  }
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error?: string; detail?: string };
    return new ApiError(
      res.status,
      body.error ?? "HTTPError",
      body.detail ?? `Request failed (${res.status})`,
    );
  } catch {
    return new ApiError(res.status, "HTTPError", `Request failed (${res.status})`);
  }
}

function appendOptions(formData: FormData, opts: CompressionOptionsForm): void {
  formData.append("preset", opts.preset);
  if (opts.targetSize.trim()) {
    formData.append("target_size", opts.targetSize.trim());
  }
  if (opts.quality.trim()) {
    formData.append("quality", opts.quality.trim());
  }
  if (opts.maxDimension.trim()) {
    formData.append("max_dimension", opts.maxDimension.trim());
  }
  if (opts.targetFormat) {
    formData.append("target_format", opts.targetFormat);
  }
  formData.append("async_mode", opts.asyncMode ? "true" : "false");
}

export async function checkHealth(): Promise<HealthResponse> {
  const res = await fetch(`${V1}/health/`);
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as HealthResponse;
}

export async function submitSingleJob(
  file: File,
  opts: CompressionOptionsForm,
): Promise<JobResponse> {
  const formData = new FormData();
  formData.append("file", file);
  appendOptions(formData, opts);

  const res = await fetch(`${V1}/compression/jobs/`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as JobResponse;
}

export async function fetchJob(jobId: string): Promise<JobResponse> {
  const res = await fetch(`${V1}/compression/jobs/${jobId}/`);
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as JobResponse;
}

export function getJobDownloadUrl(jobId: string, inline = false): string {
  return inline
    ? `${V1}/compression/jobs/${jobId}/download/?inline=true`
    : `${V1}/compression/jobs/${jobId}/download/`;
}

export function getJobOriginalUrl(jobId: string): string {
  return `${V1}/compression/jobs/${jobId}/original/`;
}

export async function submitBatch(
  files: File[],
  opts: CompressionOptionsForm,
): Promise<BatchResponse> {
  const formData = new FormData();
  for (const file of files) {
    formData.append("files", file);
  }
  appendOptions(formData, opts);

  const res = await fetch(`${V1}/batches/`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as BatchResponse;
}

export async function fetchBatch(batchId: string): Promise<BatchResponse> {
  const res = await fetch(`${V1}/batches/${batchId}/`);
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as BatchResponse;
}

export function getBatchDownloadUrl(batchId: string): string {
  return `${V1}/batches/${batchId}/download/`;
}

export function isJobTerminal(status: JobStatus): boolean {
  return status === "COMPLETED" || status === "FAILED" || status === "EXPIRED";
}

export function isBatchTerminal(status: BatchStatus): boolean {
  return status === "COMPLETED" || status === "PARTIAL" || status === "FAILED";
}

export interface ConvertApiResult {
  blob: Blob;
  filename: string;
  mediaType: string;
  sourceFormat: string;
  targetFormat: string;
  originalSize: number;
  outputSize: number;
}

export async function convertFiles(
  files: File[],
  targetFormat: string,
  quality = 85,
  dpi = 150,
): Promise<ConvertApiResult> {
  const formData = new FormData();
  for (const file of files) {
    formData.append("files", file);
  }
  formData.append("target_format", targetFormat);
  formData.append("quality", String(quality));
  formData.append("dpi", String(dpi));

  const res = await fetch(`${V1}/convert/`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    throw await parseError(res);
  }

  const blob = await res.blob();
  return {
    blob,
    filename: res.headers.get("x-conversion-filename") ?? `converted.${targetFormat}`,
    mediaType: res.headers.get("content-type") ?? blob.type,
    sourceFormat: res.headers.get("x-conversion-source") ?? "unknown",
    targetFormat: res.headers.get("x-conversion-target") ?? targetFormat,
    originalSize: Number(res.headers.get("x-conversion-original-size") ?? 0),
    outputSize: Number(res.headers.get("x-conversion-output-size") ?? blob.size),
  };
}
