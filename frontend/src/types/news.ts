export type NewsCategory = 'World' | 'Sports' | 'Business' | 'Sci/Tech';

export const NEWS_CATEGORIES: readonly NewsCategory[] = [
  'World',
  'Sports',
  'Business',
  'Sci/Tech',
] as const;

export const MIN_HEADLINE_CHARS = 5;
export const MAX_HEADLINE_CHARS = 500;
export const MAX_HISTORY_ITEMS = 15;

export interface HealthMetrics {
  accuracy: number;
  macro_precision?: number;
  macro_recall?: number;
  macro_f1: number;
  confusion_matrix?: number[][];
}

export interface HealthResponse {
  status: string;
  model_loaded: boolean;
  model_version: string;
  model_type: string;
  classes: NewsCategory[];
  metrics: HealthMetrics | null;
  git_commit?: string | null;
}

export interface PredictRequest {
  headline: string;
}

export interface PredictResponse {
  headline: string;
  predicted_category: NewsCategory;
  confidence: number;
  probabilities: Record<NewsCategory, number>;
  model_version: string;
}

export interface PredictionHistoryItem extends PredictResponse {
  id: string;
  timestamp: string;
}

export type ThemeMode = 'light' | 'dark';

export type AppTab = 'single' | 'batch' | 'telemetry';

export type BatchJobStatus = 'queued' | 'processing' | 'completed' | 'failed';

export interface BatchSubmitRequest {
  headlines: string[];
  job_id?: string;
}

export interface BatchJobSubmitResponse {
  job_id: string;
  status: BatchJobStatus;
  total_headlines: number;
  created_at?: string;
  idempotent_replay?: boolean;
  queue_backend?: string;
  message?: string;
}

export interface BatchPredictionItem {
  index?: number;
  headline: string;
  predicted_category: NewsCategory;
  confidence: number;
  probabilities?: Record<NewsCategory, number>;
  model_version?: string;
}

export interface BatchJobStatusResponse {
  job_id: string;
  status: BatchJobStatus;
  total_headlines: number;
  processed_headlines?: number;
  attempts?: number;
  created_at?: string;
  updated_at?: string;
  completed_at?: string | null;
  model_version?: string | null;
  queue_backend?: string;
  s3_output_key?: string | null;
  error?: string | null;
  summary: Record<NewsCategory, number>;
  results: BatchPredictionItem[];
}

export interface LatencyMetrics {
  p50_ms: number;
  p95_ms: number;
  p99_ms?: number;
  avg_ms?: number;
}

export interface SloTargets {
  p95_latency_ms: number;
  max_error_rate: number;
}

export interface QueueMetrics {
  backend?: string;
  queued: number;
  processing: number;
  completed: number;
  failed?: number;
  dlq: number;
  total_jobs?: number;
}

export interface MetricsResponse {
  service?: string;
  model_version?: string | null;
  uptime_seconds?: number;
  total_requests: number;
  predict_requests_total?: number;
  batch_jobs_total?: number;
  error_count: number;
  error_rate: number;
  latency: LatencyMetrics;
  slo_targets?: SloTargets;
  category_distribution: Record<NewsCategory, number>;
  total_predictions: number;
  queue: QueueMetrics;
  timestamp?: string;
}

export const SAMPLE_BATCH_HEADLINES: readonly string[] = [
  'UN Security Council Convenes Emergency Session Over Red Sea Maritime Corridor',
  'European Leaders Sign Joint Energy Security Accord at Brussels Summit',
  'Olympic Marathon Champion Shatters World Record in Final Kilometer Sprint',
  'Manchester United Secures Premier League Victory After Late Penalty Goal',
  'Federal Reserve Signals Measured Rate Path Amid Resilient Quarterly Payroll Gains',
  'Global Semiconductor Exports Surge as Cloud Infrastructure Spending Accelerates',
  'Open-Weight Multimodal Transformer Cuts Edge Inference Latency by Half',
  'NASA Launches Deep Space Telescope Equipped with Next-Generation Quantum Sensor',
] as const;

export interface SampleHeadline {
  category: NewsCategory;
  headline: string;
}

export const SAMPLE_HEADLINES: readonly SampleHeadline[] = [
  {
    category: 'World',
    headline:
      'UN Security Council Convenes Emergency Session Over Red Sea Maritime Corridor',
  },
  {
    category: 'Sports',
    headline:
      'Olympic Marathon Champion Shatters World Record in Final Kilometer Sprint',
  },
  {
    category: 'Business',
    headline:
      'Federal Reserve Signals Measured Rate Path Amid Resilient Quarterly Payroll Gains',
  },
  {
    category: 'Sci/Tech',
    headline:
      'Open-Weight Multimodal Transformer Cuts Edge Inference Latency by Half',
  },
] as const;

export interface CategoryVisualConfig {
  label: NewsCategory;
  description: string;
  badgeClass: string;
  barClass: string;
  accentTextClass: string;
  ringClass: string;
}

export const CATEGORY_STYLE_MAP: Record<NewsCategory, CategoryVisualConfig> = {
  World: {
    label: 'World',
    description: 'International affairs, diplomacy & geopolitics',
    badgeClass:
      'bg-blue-50 text-blue-800 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800/80',
    barClass: 'bg-blue-700 dark:bg-blue-400',
    accentTextClass: 'text-blue-700 dark:text-blue-300',
    ringClass: 'ring-blue-700/20 dark:ring-blue-400/30',
  },
  Sports: {
    label: 'Sports',
    description: 'Competitions, leagues, athletes & championships',
    badgeClass:
      'bg-emerald-50 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800/80',
    barClass: 'bg-emerald-700 dark:bg-emerald-400',
    accentTextClass: 'text-emerald-700 dark:text-emerald-300',
    ringClass: 'ring-emerald-700/20 dark:ring-emerald-400/30',
  },
  Business: {
    label: 'Business',
    description: 'Markets, corporate earnings, policy & finance',
    badgeClass:
      'bg-amber-50 text-amber-900 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800/80',
    barClass: 'bg-amber-700 dark:bg-amber-400',
    accentTextClass: 'text-amber-800 dark:text-amber-300',
    ringClass: 'ring-amber-700/20 dark:ring-amber-400/30',
  },
  'Sci/Tech': {
    label: 'Sci/Tech',
    description: 'Research, software, hardware & discovery',
    badgeClass:
      'bg-violet-50 text-violet-800 border-violet-200 dark:bg-violet-950/60 dark:text-violet-300 dark:border-violet-800/80',
    barClass: 'bg-violet-700 dark:bg-violet-400',
    accentTextClass: 'text-violet-700 dark:text-violet-300',
    ringClass: 'ring-violet-700/20 dark:ring-violet-400/30',
  },
};
