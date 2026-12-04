import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Moon,
  RefreshCw,
  Sun,
} from 'lucide-react';
import { formatModelType, formatPercent } from '../api/client.ts';
import type { HealthResponse, ThemeMode } from '../types/news.ts';

export type HealthConnectionState =
  | 'connecting'
  | 'waking'
  | 'online'
  | 'unloaded'
  | 'error';

interface HeaderProps {
  theme: ThemeMode;
  onToggleTheme: () => void;
  health: HealthResponse | null;
  healthState: HealthConnectionState;
  healthError: string | null;
  onRetryHealth: () => void;
}

export function Header({
  theme,
  onToggleTheme,
  health,
  healthState,
  healthError,
  onRetryHealth,
}: HeaderProps) {
  const isDark = theme === 'dark';
  const metricsReady =
    healthState === 'online' && health !== null && health.metrics !== null;

  const accuracyText =
    metricsReady && typeof health.metrics?.accuracy === 'number'
      ? formatPercent(health.metrics.accuracy, 1)
      : '—';

  const macroF1Text =
    metricsReady && typeof health.metrics?.macro_f1 === 'number'
      ? formatPercent(health.metrics.macro_f1, 1)
      : '—';

  const modelTypeText = health?.model_type
    ? formatModelType(health.model_type)
    : '—';

  const versionText = health?.model_version ? `v${health.model_version}` : '—';

  return (
    <header className="border-b border-stone-200 bg-white/95 backdrop-blur-sm dark:border-zinc-800 dark:bg-zinc-950/95">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
        {/* Masthead row */}
        <div className="flex flex-col gap-4 py-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <p className="font-mono text-[11px] font-semibold uppercase tracking-[0.18em] text-stone-600 dark:text-zinc-400">
              Editorial Wire Classification Desk
            </p>
            <h1
              id="main-content"
              tabIndex={-1}
              className="mt-1 font-serif text-2xl font-bold tracking-tight text-stone-900 focus:outline-none sm:text-3xl dark:text-zinc-50"
            >
              AG News Intelligence Platform
            </h1>
            <p className="mt-1 max-w-2xl text-sm text-stone-600 dark:text-zinc-400">
              Classify news headlines across World, Sports, Business, and
              Sci/Tech beats with live confidence scoring.
            </p>
          </div>

          <div className="flex shrink-0 items-center self-start sm:self-center">
            <button
              type="button"
              onClick={onToggleTheme}
              aria-label={
                isDark ? 'Switch to light theme' : 'Switch to dark theme'
              }
              className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-stone-300 bg-stone-50 px-3.5 py-2 text-sm font-medium text-stone-800 transition-colors hover:bg-stone-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100 dark:hover:bg-zinc-800 dark:focus-visible:outline-blue-400"
            >
              {isDark ? (
                <>
                  <Sun
                    className="h-4 w-4 text-amber-400"
                    aria-hidden="true"
                  />
                  <span>Light mode</span>
                </>
              ) : (
                <>
                  <Moon
                    className="h-4 w-4 text-stone-700"
                    aria-hidden="true"
                  />
                  <span>Dark mode</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* Model Transparency Strip */}
        <div
          aria-label="Model telemetry and transparency"
          className="border-t border-stone-200 py-3 dark:border-zinc-800"
        >
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            {/* Live connection / model readiness indicator */}
            <div className="flex flex-wrap items-center gap-2.5 text-xs">
              {healthState === 'online' && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-medium text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950/60 dark:text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Model Online</span>
                </span>
              )}

              {(healthState === 'connecting' || healthState === 'waking') && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-stone-300 bg-stone-100 px-2.5 py-1 font-medium text-stone-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300">
                  <Loader2
                    className="spinner-icon h-3.5 w-3.5"
                    aria-hidden="true"
                  />
                  <span>
                    {healthState === 'waking'
                      ? 'Server waking up (cold start may take ~45s on free tier)...'
                      : 'Connecting to model server...'}
                  </span>
                </span>
              )}

              {healthState === 'unloaded' && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-900 dark:border-amber-800/80 dark:bg-amber-950/60 dark:text-amber-300">
                  <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Model initializing on server</span>
                </span>
              )}

              {healthState === 'error' && (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 font-medium text-rose-800 dark:border-rose-800/80 dark:bg-rose-950/60 dark:text-rose-300">
                    <AlertTriangle
                      className="h-3.5 w-3.5 shrink-0"
                      aria-hidden="true"
                    />
                    <span>
                      {healthError ??
                        'Server unreachable (cold start wakeup may take ~45s)'}
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={onRetryHealth}
                    className="inline-flex min-h-[32px] items-center gap-1 rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-medium text-stone-800 transition-colors hover:bg-stone-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800 dark:focus-visible:outline-blue-400"
                  >
                    <RefreshCw className="h-3 w-3" aria-hidden="true" />
                    <span>Retry</span>
                  </button>
                </div>
              )}
            </div>

            {/* Live Model Metrics & Metadata */}
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-xs sm:flex sm:flex-wrap sm:items-center sm:gap-y-1">
              <div className="flex items-baseline gap-1.5">
                <dt className="text-stone-600 dark:text-zinc-400">
                  Accuracy:
                </dt>
                <dd className="font-mono font-semibold tabular-nums text-stone-900 dark:text-zinc-100">
                  {accuracyText}
                </dd>
              </div>

              <div className="flex items-baseline gap-1.5">
                <dt className="text-stone-600 dark:text-zinc-400">
                  Macro F1:
                </dt>
                <dd className="font-mono font-semibold tabular-nums text-stone-900 dark:text-zinc-100">
                  {macroF1Text}
                </dd>
              </div>

              <div className="flex items-baseline gap-1.5">
                <dt className="text-stone-600 dark:text-zinc-400">Model:</dt>
                <dd className="font-medium text-stone-900 dark:text-zinc-100">
                  {modelTypeText}
                </dd>
              </div>

              <div className="flex items-baseline gap-1.5">
                <dt className="text-stone-600 dark:text-zinc-400">Version:</dt>
                <dd className="font-mono font-medium text-stone-900 dark:text-zinc-100">
                  {versionText}
                </dd>
              </div>
            </dl>
          </div>
        </div>
      </div>
    </header>
  );
}
