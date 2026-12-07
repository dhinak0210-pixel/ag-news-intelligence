import {
  Activity,
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Gauge,
  Inbox,
  Loader2,
  RefreshCw,
  RotateCcw,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiRequestError,
  fetchMetrics,
  formatLatencyMs,
  formatPercent,
} from '../api/client.ts';
import {
  CATEGORY_STYLE_MAP,
  NEWS_CATEGORIES,
  type MetricsResponse,
  type NewsCategory,
} from '../types/news.ts';
import { CategoryIcon } from './CategoryBadge.tsx';

interface TelemetryPanelProps {
  isActive: boolean;
  onAnnounce: (message: string) => void;
}

const ERROR_RATE_SLO = 0.01; // < 1%
const P95_LATENCY_SLO_MS = 300; // < 300 ms
const BASELINE_CATEGORY_SHARE = 0.25; // Balanced 4-class AG News prior
const DRIFT_WARNING_PP = 15; // Highlight skew > 15pp when sample count >= 20
const AUTO_REFRESH_MS = 5000;

function formatLastUpdated(isoString: string | null): string {
  if (!isoString) return '—';
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return '—';
  return new Intl.DateTimeFormat(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(date);
}

function formatQueueBackend(backend?: string): string {
  if (!backend) return 'Queue Backend';
  const normalized = backend.trim().toLowerCase();
  if (normalized === 'aws' || normalized === 'sqs' || normalized === 'aws_sqs') {
    return 'AWS SQS + S3';
  }
  if (normalized === 'local' || normalized === 'memory' || normalized === 'in_memory') {
    return 'Local In-Memory';
  }
  return backend;
}

function formatUptime(seconds?: number): string | null {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) {
    return null;
  }
  if (seconds < 60) return `${Math.round(seconds)}s uptime`;
  const mins = Math.floor(seconds / 60);
  if (mins < 60) return `${mins}m uptime`;
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return `${hours}h ${remMins}m uptime`;
}

export function TelemetryPanel({ isActive, onAnnounce }: TelemetryPanelProps) {
  const [metrics, setMetrics] = useState<MetricsResponse | null>(null);
  const [error, setError] = useState<ApiRequestError | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const manualAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      manualAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!isActive) {
      return;
    }

    let isCurrent = true;
    let activeController: AbortController | null = null;

    const loadOnce = () => {
      activeController?.abort();
      const controller = new AbortController();
      activeController = controller;

      fetchMetrics(controller.signal)
        .then((data) => {
          if (!isCurrent || activeController !== controller) return;
          setMetrics(data);
          setError(null);
          setLastUpdated(data.timestamp ?? new Date().toISOString());
        })
        .catch((err: unknown) => {
          if (!isCurrent || activeController !== controller) return;
          if (controller.signal.aborted && !(err instanceof ApiRequestError)) {
            return;
          }
          setError(
            err instanceof ApiRequestError
              ? err
              : new ApiRequestError(
                  'unexpected',
                  'Unable to load telemetry metrics.',
                ),
          );
        });
    };

    loadOnce();

    if (!autoRefresh) {
      return () => {
        isCurrent = false;
        activeController?.abort();
      };
    }

    const intervalId = window.setInterval(loadOnce, AUTO_REFRESH_MS);

    return () => {
      isCurrent = false;
      activeController?.abort();
      window.clearInterval(intervalId);
    };
  }, [isActive, autoRefresh]);

  const handleManualRefresh = useCallback(async () => {
    manualAbortRef.current?.abort();
    const controller = new AbortController();
    manualAbortRef.current = controller;

    setIsRefreshing(true);

    try {
      const data = await fetchMetrics(controller.signal);
      if (manualAbortRef.current !== controller) return;
      setMetrics(data);
      setError(null);
      setLastUpdated(data.timestamp ?? new Date().toISOString());
      onAnnounce(
        `Telemetry metrics refreshed. ${data.total_requests} total requests, p95 latency ${data.latency.p95_ms.toFixed(1)} milliseconds.`,
      );
    } catch (err: unknown) {
      if (controller.signal.aborted && !(err instanceof ApiRequestError)) {
        return;
      }
      if (manualAbortRef.current !== controller) return;
      setError(
        err instanceof ApiRequestError
          ? err
          : new ApiRequestError(
              'unexpected',
              'Unable to refresh telemetry metrics.',
            ),
      );
    } finally {
      if (manualAbortRef.current === controller) {
        setIsRefreshing(false);
      }
    }
  }, [onAnnounce]);

  const errorRateTarget = metrics?.slo_targets?.max_error_rate ?? ERROR_RATE_SLO;
  const latencyTargetMs =
    metrics?.slo_targets?.p95_latency_ms ?? P95_LATENCY_SLO_MS;

  const errorRatePass = metrics ? metrics.error_rate < errorRateTarget : true;
  const latencyPass = metrics
    ? metrics.latency.p95_ms < latencyTargetMs
    : true;

  const hasSkewNotice =
    metrics !== null &&
    metrics.total_predictions >= 20 &&
    NEWS_CATEGORIES.some((cat) => {
      const share =
        (metrics.category_distribution[cat] ?? 0) / metrics.total_predictions;
      return Math.abs(share - BASELINE_CATEGORY_SHARE) * 100 > DRIFT_WARNING_PP;
    });

  const uptimeText = formatUptime(metrics?.uptime_seconds);

  return (
    <div className="space-y-6">
      {/* Control Header */}
      <section
        aria-labelledby="telemetry-heading"
        className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/70"
      >
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="telemetry-heading"
                className="font-serif text-lg font-bold text-stone-900 dark:text-zinc-50"
              >
                Observability &amp; Service Telemetry
              </h2>
              {metrics?.model_version && (
                <span className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 font-mono text-[11px] font-medium text-stone-700 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300">
                  v{metrics.model_version}
                </span>
              )}
              {uptimeText && (
                <span className="font-mono text-xs text-stone-500 dark:text-zinc-400">
                  {uptimeText}
                </span>
              )}
            </div>
            <p className="mt-0.5 text-sm text-stone-600 dark:text-zinc-400">
              Monitor request totals, error rate &amp; latency SLO compliance,
              category drift distribution, and batch queue depth via{' '}
              <code className="font-mono text-xs">/api/metrics</code>.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span className="font-mono text-xs tabular-nums text-stone-500 dark:text-zinc-400">
              Updated {formatLastUpdated(lastUpdated)}
            </span>

            <button
              type="button"
              role="switch"
              aria-checked={autoRefresh}
              onClick={() => {
                setAutoRefresh((prev) => {
                  const next = !prev;
                  onAnnounce(
                    `Telemetry auto-refresh ${next ? 'enabled' : 'paused'}.`,
                  );
                  return next;
                });
              }}
              className={`inline-flex min-h-[40px] items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400 ${
                autoRefresh
                  ? 'border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-800/80 dark:bg-emerald-950/60 dark:text-emerald-300'
                  : 'border-stone-300 bg-stone-50 text-stone-700 hover:bg-stone-100 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:bg-zinc-800'
              }`}
            >
              <span
                aria-hidden="true"
                className={`h-2 w-2 rounded-full ${
                  autoRefresh
                    ? 'bg-emerald-600 dark:bg-emerald-400'
                    : 'bg-stone-400 dark:bg-zinc-500'
                }`}
              />
              <span>Auto-refresh (5s)</span>
            </button>

            <button
              type="button"
              onClick={() => void handleManualRefresh()}
              disabled={isRefreshing}
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg bg-stone-900 px-3.5 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-stone-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:opacity-60 dark:bg-zinc-100 dark:text-zinc-950 dark:hover:bg-white dark:focus-visible:outline-blue-400"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRefreshing ? 'spinner-icon' : ''}`}
                aria-hidden="true"
              />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="mt-4 flex flex-col gap-2.5 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-900 sm:flex-row sm:items-center sm:justify-between dark:border-rose-800/80 dark:bg-rose-950/50 dark:text-rose-200"
          >
            <div className="flex items-start gap-2.5">
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0 text-rose-700 dark:text-rose-400"
                aria-hidden="true"
              />
              <div>
                <p className="font-semibold">
                  {error.kind === 'not_found'
                    ? 'Metrics endpoint not found (HTTP 404)'
                    : 'Unable to fetch telemetry metrics'}
                </p>
                <p className="mt-0.5 text-xs opacity-90">{error.message}</p>
              </div>
            </div>

            <button
              type="button"
              onClick={() => void handleManualRefresh()}
              disabled={isRefreshing}
              className="inline-flex min-h-[38px] shrink-0 items-center justify-center gap-1.5 self-start rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-900 transition-colors hover:bg-rose-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 sm:self-center dark:border-rose-700 dark:bg-zinc-900 dark:text-rose-200 dark:hover:bg-rose-950 dark:focus-visible:outline-blue-400"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Retry</span>
            </button>
          </div>
        )}
      </section>

      {!metrics && !error && (
        <section
          aria-label="Loading telemetry"
          className="flex items-center justify-center gap-2.5 rounded-xl border border-stone-200 bg-white p-10 text-sm text-stone-600 dark:border-zinc-800 dark:bg-zinc-900/70 dark:text-zinc-400"
        >
          <Loader2 className="spinner-icon h-4 w-4" aria-hidden="true" />
          <span>Loading telemetry from /api/metrics...</span>
        </section>
      )}

      {metrics && (
        <>
          {/* Request Totals & SLO Cards */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {/* Total Requests */}
            <section
              aria-labelledby="metric-requests-heading"
              className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs dark:border-zinc-800 dark:bg-zinc-900/70"
            >
              <div className="flex items-center justify-between gap-2">
                <h3
                  id="metric-requests-heading"
                  className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400"
                >
                  Request Volume
                </h3>
                <Activity
                  className="h-4 w-4 text-stone-500 dark:text-zinc-400"
                  aria-hidden="true"
                />
              </div>

              <p className="mt-3 font-mono text-3xl font-bold tracking-tight tabular-nums text-stone-950 dark:text-zinc-50">
                {metrics.total_requests.toLocaleString()}
              </p>

              <p className="mt-2 text-xs text-stone-600 dark:text-zinc-400">
                <span className="font-mono font-semibold tabular-nums">
                  {metrics.error_count.toLocaleString()}
                </span>{' '}
                errors &middot;{' '}
                <span className="font-mono font-semibold tabular-nums">
                  {metrics.total_predictions.toLocaleString()}
                </span>{' '}
                predictions
                {typeof metrics.batch_jobs_total === 'number'
                  ? ` · ${metrics.batch_jobs_total.toLocaleString()} ${metrics.batch_jobs_total === 1 ? 'batch job' : 'batch jobs'}`
                  : ''}
              </p>
            </section>

            {/* Error Rate vs <1% SLO */}
            <section
              aria-labelledby="metric-error-slo-heading"
              className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs dark:border-zinc-800 dark:bg-zinc-900/70"
            >
              <div className="flex items-center justify-between gap-2">
                <h3
                  id="metric-error-slo-heading"
                  className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400"
                >
                  Error Rate
                </h3>
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                    errorRatePass
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950/60 dark:text-emerald-300'
                      : 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-800/80 dark:bg-rose-950/60 dark:text-rose-300'
                  }`}
                >
                  {errorRatePass ? (
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  ) : (
                    <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  )}
                  <span>
                    {errorRatePass ? 'SLO < 1%' : 'SLO Breach (≥ 1%)'}
                  </span>
                </span>
              </div>

              <p className="mt-3 font-mono text-3xl font-bold tracking-tight tabular-nums text-stone-950 dark:text-zinc-50">
                {formatPercent(metrics.error_rate, 2)}
              </p>

              <p className="mt-2 text-xs text-stone-600 dark:text-zinc-400">
                Target SLO: below{' '}
                <span className="font-mono font-semibold">1.00%</span> 5xx/error
                ratio
              </p>
            </section>

            {/* Latency p50 / p95 vs <300ms SLO */}
            <section
              aria-labelledby="metric-latency-slo-heading"
              className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs dark:border-zinc-800 dark:bg-zinc-900/70"
            >
              <div className="flex items-center justify-between gap-2">
                <h3
                  id="metric-latency-slo-heading"
                  className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400"
                >
                  Latency (p50 / p95)
                </h3>
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                    latencyPass
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950/60 dark:text-emerald-300'
                      : 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-800/80 dark:bg-rose-950/60 dark:text-rose-300'
                  }`}
                >
                  {latencyPass ? (
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  ) : (
                    <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  )}
                  <span>
                    {latencyPass ? 'SLO < 300ms' : 'SLO Breach (≥ 300ms)'}
                  </span>
                </span>
              </div>

              <div className="mt-3 flex flex-wrap items-baseline gap-x-5 gap-y-1">
                <div>
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-stone-500 dark:text-zinc-400">
                    p95
                  </span>
                  <p className="font-mono text-2xl font-bold tracking-tight tabular-nums text-stone-950 dark:text-zinc-50">
                    {formatLatencyMs(metrics.latency.p95_ms)}
                  </p>
                </div>

                <div>
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-stone-500 dark:text-zinc-400">
                    p50
                  </span>
                  <p className="font-mono text-xl font-semibold tracking-tight tabular-nums text-stone-700 dark:text-zinc-300">
                    {formatLatencyMs(metrics.latency.p50_ms)}
                  </p>
                </div>
              </div>

              <p className="mt-2 flex items-center gap-1.5 text-xs text-stone-600 dark:text-zinc-400">
                <Gauge className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>
                  Target SLO: p95 &lt;{' '}
                  <span className="font-mono font-semibold">300.0 ms</span>
                  {typeof metrics.latency.avg_ms === 'number'
                    ? ` · avg ${formatLatencyMs(metrics.latency.avg_ms)}`
                    : ''}
                </span>
              </p>
            </section>
          </div>

          {/* Category Distribution (Drift Visibility) */}
          <section
            aria-labelledby="drift-heading"
            className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/70"
          >
            <div className="flex flex-col gap-2 border-b border-stone-100 pb-4 sm:flex-row sm:items-center sm:justify-between dark:border-zinc-800">
              <div>
                <h3
                  id="drift-heading"
                  className="font-serif text-base font-bold text-stone-900 dark:text-zinc-50"
                >
                  Category Distribution (Drift Visibility)
                </h3>
                <p className="mt-0.5 text-xs text-stone-600 dark:text-zinc-400">
                  Live prediction mix compared against the balanced{' '}
                  <span className="font-mono font-semibold">25.0%</span> AG News
                  training baseline per category.
                </p>
              </div>

              {hasSkewNotice && (
                <span className="inline-flex items-center gap-1.5 self-start rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-900 sm:self-center dark:border-amber-800/80 dark:bg-amber-950/60 dark:text-amber-300">
                  <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Topic Skew Detected (&gt;15pp)</span>
                </span>
              )}
            </div>

            {metrics.total_predictions === 0 ? (
              <p className="mt-4 text-xs text-stone-600 dark:text-zinc-400">
                No predictions recorded yet. Run single-headline or batch
                classifications to visualize category drift telemetry.
              </p>
            ) : null}

            <ul className="mt-4 space-y-4">
              {NEWS_CATEGORIES.map((category: NewsCategory) => {
                const count = metrics.category_distribution[category] ?? 0;
                const share =
                  metrics.total_predictions > 0
                    ? Math.max(0, Math.min(1, count / metrics.total_predictions))
                    : 0;
                const deltaPp = (share - BASELINE_CATEGORY_SHARE) * 100;
                const deltaSign = deltaPp > 0 ? '+' : '';
                const catStyle = CATEGORY_STYLE_MAP[category];

                return (
                  <li key={category} className="space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                      <span
                        className={`inline-flex items-center gap-1.5 font-semibold ${catStyle.accentTextClass}`}
                      >
                        <CategoryIcon category={category} className="h-3.5 w-3.5" />
                        <span>{category}</span>
                      </span>

                      <div className="flex items-center gap-3 font-mono text-xs tabular-nums">
                        {metrics.total_predictions > 0 && (
                          <span className="text-stone-500 dark:text-zinc-400">
                            {deltaSign}
                            {deltaPp.toFixed(1)}pp vs 25%
                          </span>
                        )}
                        <span className="font-semibold text-stone-900 dark:text-zinc-100">
                          {count.toLocaleString()} ({formatPercent(share, 1)})
                        </span>
                      </div>
                    </div>

                    <div
                      aria-hidden="true"
                      className="prob-bar-track h-2.5 w-full overflow-hidden rounded-full bg-stone-200 dark:bg-zinc-800"
                    >
                      <div
                        className={`prob-bar-fill h-full w-full rounded-full ${catStyle.barClass}`}
                        style={{ transform: `scaleX(${share})` }}
                      />
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>

          {/* Queue & DLQ Counts */}
          <section
            aria-labelledby="queue-depth-heading"
            className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/70"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-4 dark:border-zinc-800">
              <div className="flex items-center gap-2">
                <Inbox
                  className="h-4 w-4 text-stone-600 dark:text-zinc-400"
                  aria-hidden="true"
                />
                <h3
                  id="queue-depth-heading"
                  className="font-serif text-base font-bold text-stone-900 dark:text-zinc-50"
                >
                  Batch Queue &amp; Dead-Letter Counts
                </h3>
              </div>

              <span className="rounded-full border border-stone-200 bg-stone-50 px-2.5 py-0.5 font-mono text-[11px] font-medium text-stone-700 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300">
                {formatQueueBackend(metrics.queue.backend)}
              </span>
            </div>

            <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-lg border border-stone-200 bg-stone-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950/50">
                <dt className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400">
                  Queued
                </dt>
                <dd className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-stone-950 dark:text-zinc-50">
                  {metrics.queue.queued.toLocaleString()}
                </dd>
              </div>

              <div className="rounded-lg border border-stone-200 bg-stone-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950/50">
                <dt className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400">
                  Processing
                </dt>
                <dd className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-blue-700 dark:text-blue-300">
                  {metrics.queue.processing.toLocaleString()}
                </dd>
              </div>

              <div className="rounded-lg border border-stone-200 bg-stone-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950/50">
                <dt className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400">
                  Completed
                </dt>
                <dd className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-emerald-700 dark:text-emerald-300">
                  {metrics.queue.completed.toLocaleString()}
                </dd>
              </div>

              <div
                className={`rounded-lg border p-3.5 ${
                  metrics.queue.dlq > 0
                    ? 'border-rose-300 bg-rose-50 dark:border-rose-800/80 dark:bg-rose-950/40'
                    : 'border-stone-200 bg-stone-50/70 dark:border-zinc-800 dark:bg-zinc-950/50'
                }`}
              >
                <dt
                  className={`flex items-center justify-between gap-1 text-xs font-semibold uppercase tracking-wider ${
                    metrics.queue.dlq > 0
                      ? 'text-rose-800 dark:text-rose-300'
                      : 'text-stone-600 dark:text-zinc-400'
                  }`}
                >
                  <span>DLQ</span>
                  {metrics.queue.dlq > 0 ? (
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <CheckCircle2
                      className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400"
                      aria-hidden="true"
                    />
                  )}
                </dt>
                <dd
                  className={`mt-1.5 font-mono text-2xl font-bold tabular-nums ${
                    metrics.queue.dlq > 0
                      ? 'text-rose-900 dark:text-rose-200'
                      : 'text-stone-950 dark:text-zinc-50'
                  }`}
                >
                  {metrics.queue.dlq.toLocaleString()}
                </dd>
              </div>
            </dl>
          </section>
        </>
      )}
    </div>
  );
}
