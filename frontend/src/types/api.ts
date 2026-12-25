export type JobStatus = "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED" | "EXPIRED";
export type BatchStatus = "PENDING" | "PROCESSING" | "COMPLETED" | "PARTIAL" | "FAILED";
export type CompressionPreset = "high_quality" | "balanced" | "medium" | "maximum";
export type TargetFormat = "" | "jpeg" | "png" | "webp";

export interface JobResponse {
  id: string;
  batch_id: string | null;
  original_filename: string;
  file_format: string;
  compression_preset: string | null;
  target_size: number | null;
  original_file_reference: string;
  output_file_reference: string | null;
  original_size: number;
  output_size: number | null;
  status: JobStatus;
  target_achieved: boolean | null;
  warning_message: string | null;
  error_message: string | null;
  saved_bytes: number;
  saved_percentage: number;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
  job_metadata: Record<string, unknown>;
}

export interface BatchResponse {
  id: string;
  status: BatchStatus;
  total_files: number;
  completed_files: number;
  failed_files: number;
  shared_settings: Record<string, unknown>;
  aggregate_original_size: number;
  aggregate_compressed_size: number;
  saved_bytes: number;
  saved_percentage: number;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
  jobs: JobResponse[];
}

export interface HealthResponse {
  status: string;
  database: string;
  redis: string;
  app_name?: string;
  version?: string;
  environment?: string;
}

export interface CompressionOptionsForm {
  preset: CompressionPreset;
  targetSize: string;
  quality: string;
  maxDimension: string;
  targetFormat: TargetFormat;
  asyncMode: boolean;
}
