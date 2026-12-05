import {
  NEWS_CATEGORIES,
  type BatchJobStatus,
  type BatchJobStatusResponse,
  type BatchJobSubmitResponse,
  type BatchPredictionItem,
  type BatchSubmitRequest,
  type HealthResponse,
  type MetricsResponse,
  type NewsCategory,
  type PredictResponse,
} from '../types/news.ts';

export type ApiErrorKind =
  | 'validation'
  | 'rate_limit'
  | 'service_unavailable'
  | 'cold_start_timeout'
  | 'not_found'
  | 'network'
  | 'unexpected';

export class ApiRequestError extends Error {
  readonly kind: ApiErrorKind;
  readonly status?: number;
  readonly retryAfterSeconds?: number;

  constructor(
    kind: ApiErrorKind,
    message: string,
    options?: { status?: number; retryAfterSeconds?: number },
  ) {
    super(message);
    this.name = 'ApiRequestError';
    this.kind = kind;
    this.status = options?.status;
    this.retryAfterSeconds = options?.retryAfterSeconds;
  }
}

const HEALTH_TIMEOUT_MS = 18_000;
const PREDICT_TIMEOUT_MS = 20_000;

interface ValidationDetailItem {
  msg?: unknown;
  loc?: unknown;
}

async function extractErrorDetail(response: Response): Promise<string | null> {
  const contentType = response.headers.get('content-type') ?? '';
  if (!contentType.includes('application/json')) {
    return null;
  }

  try {
    const body = (await response.json()) as {
      detail?: unknown;
      message?: unknown;
      error?: unknown;
    };

    if (typeof body.detail === 'string' && body.detail.trim()) {
      return body.detail.trim();
    }

    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const first = body.detail[0] as ValidationDetailItem;
      if (typeof first?.msg === 'string' && first.msg.trim()) {
        return first.msg.trim();
      }
    }

    if (typeof body.message === 'string' && body.message.trim()) {
      return body.message.trim();
    }

    if (typeof body.error === 'string' && body.error.trim()) {
      return body.error.trim();
    }
  } catch {
    return null;
  }

  return null;
}

function parseRetryAfter(headerValue: string | null): number | undefined {
  if (!headerValue) return undefined;
  const parsed = Number.parseInt(headerValue, 10);
  if (Number.isFinite(parsed) && parsed > 0) {
    return parsed;
  }
  return undefined;
}

async function requestJson<T>(
  url: string,
  init: RequestInit,
  timeoutMs: number,
  externalSignal?: AbortSignal,
  validationFallback = 'Headline must be between 5 and 500 characters.',
): Promise<T> {
  const controller = new AbortController();
  let didTimeout = false;

  const onExternalAbort = () => {
    controller.abort(externalSignal?.reason);
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }

  const timerId = window.setTimeout(() => {
    didTimeout = true;
    controller.abort();
  }, timeoutMs);

  try {
    const response = await fetch(url, {
      ...init,
      signal: controller.signal,
    });

    if (!response.ok) {
      const detail = await extractErrorDetail(response);

      if (response.status === 422) {
        throw new ApiRequestError(
          'validation',
          detail ?? validationFallback,
          { status: 422 },
        );
      }

      if (response.status === 404) {
        throw new ApiRequestError(
          'not_found',
          detail ?? 'Requested resource was not found (HTTP 404).',
          { status: 404 },
        );
      }

      if (response.status === 429) {
        const retryAfterSeconds = parseRetryAfter(
          response.headers.get('retry-after'),
        );
        const waitHint = retryAfterSeconds
          ? ` Please retry in ${retryAfterSeconds}s.`
          : ' Please wait a moment before sending another request.';
        throw new ApiRequestError(
          'rate_limit',
          detail ? `${detail}${waitHint}` : `Rate limit exceeded.${waitHint}`,
          { status: 429, retryAfterSeconds },
        );
      }

      if (response.status === 503) {
        throw new ApiRequestError(
          'service_unavailable',
          detail ??
            'Model server is still loading classification artifacts. Please retry shortly.',
          { status: 503 },
        );
      }

      if (response.status === 502 || response.status === 504) {
        throw new ApiRequestError(
          'cold_start_timeout',
          'Upstream server timed out or is waking up. On free-tier hosting, a cold start can take up to ~45 seconds — please retry shortly.',
          { status: response.status },
        );
      }

      throw new ApiRequestError(
        'unexpected',
        detail ?? `Unexpected server error (HTTP ${response.status}).`,
        { status: response.status },
      );
    }

    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiRequestError) {
      throw error;
    }

    if (externalSignal?.aborted) {
      throw error;
    }

    if (didTimeout || (error instanceof DOMException && error.name === 'AbortError')) {
      throw new ApiRequestError(
        'cold_start_timeout',
        'Request timed out waiting for the model server. Free-tier instances can take ~45 seconds to wake from a cold start — please try again.',
      );
    }

    throw new ApiRequestError(
      'network',
      'Unable to reach the model server. Check your connection or wait ~45 seconds if the backend is waking from a cold start.',
    );
  } finally {
    window.clearTimeout(timerId);
    externalSignal?.removeEventListener('abort', onExternalAbort);
  }
}

export async function fetchHealth(
  externalSignal?: AbortSignal,
): Promise<HealthResponse> {
  return requestJson<HealthResponse>(
    '/api/health',
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
    },
    HEALTH_TIMEOUT_MS,
    externalSignal,
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readNumber(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function readOptionalNumber(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value)
    ? value
    : undefined;
}

function readOptionalString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim().length > 0
    ? value
    : undefined;
}

function normalizeCategory(value: unknown): NewsCategory {
  if (
    typeof value === 'string' &&
    (NEWS_CATEGORIES as readonly string[]).includes(value)
  ) {
    return value as NewsCategory;
  }
  return 'World';
}

function normalizeProbabilities(raw: unknown): Record<NewsCategory, number> {
  const source = isRecord(raw) ? raw : {};
  const normalized = {} as Record<NewsCategory, number>;
  for (const cat of NEWS_CATEGORIES) {
    normalized[cat] = readNumber(source[cat], 0);
  }
  return normalized;
}

export function createEmptyCategoryCounts(): Record<NewsCategory, number> {
  return {
    World: 0,
    Sports: 0,
    Business: 0,
    'Sci/Tech': 0,
  };
}

function normalizeCategoryCounts(raw: unknown): Record<NewsCategory, number> {
  const counts = createEmptyCategoryCounts();
  if (!isRecord(raw)) {
    return counts;
  }
  for (const cat of NEWS_CATEGORIES) {
    counts[cat] = Math.max(0, Math.round(readNumber(raw[cat], 0)));
  }
  return counts;
}

function normalizeBatchStatus(value: unknown): BatchJobStatus {
  switch (value) {
    case 'queued':
    case 'processing':
    case 'completed':
    case 'failed':
      return value;
    default:
      return 'queued';
  }
}

export async function predictHeadline(
  headline: string,
  externalSignal?: AbortSignal,
): Promise<PredictResponse> {
  const data = await requestJson<PredictResponse>(
    '/api/predict',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ headline }),
    },
    PREDICT_TIMEOUT_MS,
    externalSignal,
  );

  return {
    ...data,
    probabilities: normalizeProbabilities(data.probabilities),
  };
}

export async function submitBatch(
  headlines: string[],
  jobId?: string,
  externalSignal?: AbortSignal,
): Promise<BatchJobSubmitResponse> {
  const trimmedJobId = jobId?.trim();
  const payload: BatchSubmitRequest = trimmedJobId
    ? { headlines, job_id: trimmedJobId }
    : { headlines };

  const raw = await requestJson<Record<string, unknown>>(
    '/api/batch',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    },
    PREDICT_TIMEOUT_MS,
    externalSignal,
    'Batch request validation failed. Ensure 1 or more headlines (5–500 characters each).',
  );

  return {
    job_id:
      readOptionalString(raw.job_id) ??
      trimmedJobId ??
      'unknown-job',
    status: normalizeBatchStatus(raw.status),
    total_headlines: readNumber(
      raw.total_headlines ?? raw.headline_count ?? raw.count,
      headlines.length,
    ),
    created_at: readOptionalString(raw.created_at ?? raw.submitted_at),
    idempotent_replay: Boolean(raw.idempotent_replay ?? raw.deduplicated),
    queue_backend: readOptionalString(raw.queue_backend ?? raw.backend),
    message: readOptionalString(raw.message),
  };
}

export async function fetchBatchStatus(
  jobId: string,
  externalSignal?: AbortSignal,
): Promise<BatchJobStatusResponse> {
  const raw = await requestJson<Record<string, unknown>>(
    `/api/batch/${encodeURIComponent(jobId)}`,
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
    },
    PREDICT_TIMEOUT_MS,
    externalSignal,
  );

  const rawItems = Array.isArray(raw.results)
    ? raw.results
    : Array.isArray(raw.predictions)
      ? raw.predictions
      : Array.isArray(raw.items)
        ? raw.items
        : [];

  const results: BatchPredictionItem[] = rawItems.map((entry, idx) => {
    const item = isRecord(entry) ? entry : {};
    return {
      index: readOptionalNumber(item.index) ?? idx,
      headline: typeof item.headline === 'string' ? item.headline : '',
      predicted_category: normalizeCategory(item.predicted_category),
      confidence: readNumber(item.confidence, 0),
      probabilities: isRecord(item.probabilities)
        ? normalizeProbabilities(item.probabilities)
        : undefined,
      model_version: readOptionalString(item.model_version),
    };
  });

  const rawSummary = raw.summary ?? raw.category_counts ?? raw.category_breakdown;
  const summary = normalizeCategoryCounts(rawSummary);
  const summarySum = NEWS_CATEGORIES.reduce((acc, cat) => acc + summary[cat], 0);
  if (summarySum === 0 && results.length > 0) {
    for (const item of results) {
      summary[item.predicted_category] += 1;
    }
  }

  const status = normalizeBatchStatus(raw.status);
  const totalHeadlines = readNumber(
    raw.total_headlines ?? raw.headline_count ?? raw.total,
    results.length,
  );

  return {
    job_id: readOptionalString(raw.job_id) ?? jobId,
    status,
    total_headlines: totalHeadlines,
    processed_headlines:
      readOptionalNumber(
        raw.processed_count ??
          raw.processed_headlines ??
          raw.completed_headlines,
      ) ?? (status === 'completed' ? totalHeadlines : results.length),
    attempts: readOptionalNumber(raw.attempts),
    created_at: readOptionalString(raw.created_at ?? raw.submitted_at),
    updated_at: readOptionalString(raw.updated_at),
    completed_at:
      raw.completed_at === null
        ? null
        : readOptionalString(raw.completed_at),
    model_version:
      raw.model_version === null
        ? null
        : readOptionalString(raw.model_version),
    queue_backend: readOptionalString(raw.queue_backend ?? raw.backend),
    s3_output_key:
      raw.s3_output_key === null
        ? null
        : readOptionalString(raw.s3_output_key ?? raw.output_uri),
    error: raw.error === null ? null : readOptionalString(raw.error),
    summary,
    results,
  };
}

export async function fetchMetrics(
  externalSignal?: AbortSignal,
): Promise<MetricsResponse> {
  const raw = await requestJson<Record<string, unknown>>(
    '/api/metrics',
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
    },
    HEALTH_TIMEOUT_MS,
    externalSignal,
  );

  const reqObj = isRecord(raw.requests) ? raw.requests : {};
  const totalRequests = Math.max(
    0,
    readNumber(
      raw.total_requests ?? raw.requests_total ?? raw.request_count ?? reqObj.total,
      0,
    ),
  );
  const errorCount = Math.max(
    0,
    readNumber(
      raw.error_count ??
        raw.total_errors ??
        raw.errors_total ??
        raw.errors ??
        reqObj.errors,
      0,
    ),
  );

  let errorRate =
    totalRequests > 0 ? Math.min(1, errorCount / totalRequests) : 0;
  const rawRate = readOptionalNumber(raw.error_rate ?? reqObj.error_rate);
  const rawRatePct = readOptionalNumber(
    raw.error_rate_pct ?? raw.error_rate_percent ?? reqObj.error_rate_pct,
  );
  if (rawRatePct !== undefined) {
    errorRate = Math.max(0, rawRatePct / 100);
  } else if (rawRate !== undefined) {
    // Normalize percentage-encoded error_rate if it matches (errorCount/totalRequests)*100
    if (
      totalRequests > 0 &&
      errorCount > 0 &&
      rawRate > 1 &&
      Math.abs(rawRate - (errorCount / totalRequests) * 100) < 0.01
    ) {
      errorRate = rawRate / 100;
    } else {
      errorRate = Math.max(0, rawRate);
    }
  }

  const latObj = isRecord(raw.latency)
    ? raw.latency
    : isRecord(raw.latency_ms)
      ? raw.latency_ms
      : {};
  const p50Ms = Math.max(
    0,
    readNumber(
      latObj.p50_ms ??
        latObj.p50 ??
        raw.p50_latency_ms ??
        raw.latency_p50_ms,
      0,
    ),
  );
  const p95Ms = Math.max(
    0,
    readNumber(
      latObj.p95_ms ??
        latObj.p95 ??
        raw.p95_latency_ms ??
        raw.latency_p95_ms,
      0,
    ),
  );
  const p99Ms = readOptionalNumber(
    latObj.p99_ms ?? latObj.p99 ?? raw.p99_latency_ms ?? raw.latency_p99_ms,
  );
  const avgMs = readOptionalNumber(
    latObj.avg_ms ??
      latObj.avg ??
      latObj.mean ??
      raw.avg_latency_ms ??
      raw.latency_avg_ms,
  );

  const sloObj = isRecord(raw.slo_targets) ? raw.slo_targets : null;
  const sloTargets = sloObj
    ? {
        p95_latency_ms: readNumber(sloObj.p95_latency_ms, 300),
        max_error_rate: readNumber(sloObj.max_error_rate, 0.01),
      }
    : undefined;

  const driftObj = isRecord(raw.drift) ? raw.drift : {};
  const categoryDistribution = normalizeCategoryCounts(
    raw.category_distribution ??
      raw.predictions_by_category ??
      raw.category_counts ??
      driftObj.category_distribution,
  );
  const distributionSum = NEWS_CATEGORIES.reduce(
    (acc, cat) => acc + categoryDistribution[cat],
    0,
  );
  const totalPredictions = Math.max(
    0,
    readNumber(
      raw.total_predictions ?? raw.predictions_total,
      distributionSum,
    ),
  );

  const queueObj = isRecord(raw.queue)
    ? raw.queue
    : isRecord(raw.queue_counts)
      ? raw.queue_counts
      : isRecord(raw.batch_queue)
        ? raw.batch_queue
        : isRecord(raw.sqs)
          ? raw.sqs
          : {};

  return {
    service: readOptionalString(raw.service),
    model_version:
      raw.model_version === null
        ? null
        : readOptionalString(raw.model_version),
    uptime_seconds: readOptionalNumber(raw.uptime_seconds),
    total_requests: totalRequests,
    predict_requests_total: readOptionalNumber(raw.predict_requests_total),
    batch_jobs_total: readOptionalNumber(raw.batch_jobs_total),
    error_count: errorCount,
    error_rate: errorRate,
    latency: {
      p50_ms: p50Ms,
      p95_ms: p95Ms,
      p99_ms: p99Ms,
      avg_ms: avgMs,
    },
    slo_targets: sloTargets,
    category_distribution: categoryDistribution,
    total_predictions: totalPredictions,
    queue: {
      backend: readOptionalString(
        queueObj.backend ?? queueObj.mode ?? raw.queue_backend,
      ),
      queued: Math.max(
        0,
        Math.round(
          readNumber(
            queueObj.queued ?? queueObj.pending ?? queueObj.visible,
            0,
          ),
        ),
      ),
      processing: Math.max(
        0,
        Math.round(
          readNumber(
            queueObj.processing ?? queueObj.in_flight ?? queueObj.not_visible,
            0,
          ),
        ),
      ),
      completed: Math.max(
        0,
        Math.round(readNumber(queueObj.completed ?? queueObj.done, 0)),
      ),
      failed: readOptionalNumber(queueObj.failed),
      dlq: Math.max(
        0,
        Math.round(
          readNumber(
            queueObj.dlq ?? queueObj.dlq_count ?? queueObj.dead_letter,
            0,
          ),
        ),
      ),
      total_jobs: readOptionalNumber(queueObj.total_jobs),
    },
    timestamp: readOptionalString(raw.timestamp),
  };
}

export function formatModelType(modelType: string): string {
  if (modelType === 'TfidfVectorizer + LogisticRegression') {
    return 'TF-IDF + Logistic Regression';
  }
  return modelType;
}

export function formatPercent(value: number, decimals = 1): string {
  if (!Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(decimals)}%`;
}

export function formatLatencyMs(value: number): string {
  if (!Number.isFinite(value)) return '—';
  return `${value.toFixed(1)} ms`;
}
