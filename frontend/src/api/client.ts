import {
  NEWS_CATEGORIES,
  type HealthResponse,
  type NewsCategory,
  type PredictResponse,
} from '../types/news.ts';

export type ApiErrorKind =
  | 'validation'
  | 'rate_limit'
  | 'service_unavailable'
  | 'cold_start_timeout'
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
          detail ?? 'Headline must be between 5 and 500 characters.',
          { status: 422 },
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

  // Guard probability keys defensively in case backend omits zero keys
  const normalizedProbs = {} as Record<NewsCategory, number>;
  for (const cat of NEWS_CATEGORIES) {
    const raw = data.probabilities?.[cat];
    normalizedProbs[cat] =
      typeof raw === 'number' && Number.isFinite(raw) ? raw : 0;
  }

  return {
    ...data,
    probabilities: normalizedProbs,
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
