import { BarChart3, Clock, CheckCircle2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { formatPercent } from '../api/client.ts';
import {
  CATEGORY_STYLE_MAP,
  NEWS_CATEGORIES,
  type NewsCategory,
  type PredictionHistoryItem,
} from '../types/news.ts';
import { CategoryBadge, CategoryIcon } from './CategoryBadge.tsx';

interface ResultCardProps {
  result: PredictionHistoryItem | null;
  isRestoredFromHistory: boolean;
}

function formatTimestamp(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(date);
}

export function ResultCard({
  result,
  isRestoredFromHistory,
}: ResultCardProps) {
  // Smoothly animate bars from 0 on reveal when reduced motion is not active
  const [animatedId, setAnimatedId] = useState<string | null>(null);
  const prefersReducedMotion =
    typeof window !== 'undefined' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  useEffect(() => {
    if (!result || prefersReducedMotion) {
      return;
    }

    const resultId = result.id;
    const frame = window.requestAnimationFrame(() => {
      setAnimatedId(resultId);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [result, prefersReducedMotion]);

  if (!result) {
    return (
      <section
        aria-labelledby="result-heading"
        className="rounded-xl border border-dashed border-stone-300 bg-stone-50/70 p-6 dark:border-zinc-700 dark:bg-zinc-900/40"
      >
        <div className="flex items-center gap-2 text-stone-700 dark:text-zinc-300">
          <BarChart3 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <h2
            id="result-heading"
            className="font-serif text-lg font-bold text-stone-900 dark:text-zinc-100"
          >
            Classification Breakdown
          </h2>
        </div>
        <p className="mt-2 max-w-xl text-sm text-stone-600 dark:text-zinc-400">
          Submit any news headline above to inspect the predicted category,
          confidence score, and calibrated probability distribution across all
          four AG News beats.
        </p>

        <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
          {NEWS_CATEGORIES.map((category) => (
            <div
              key={category}
              className="flex items-start gap-3 rounded-lg border border-stone-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-950/60"
            >
              <div className="mt-0.5 shrink-0">
                <CategoryBadge category={category} size="sm" />
              </div>
              <p className="text-xs leading-relaxed text-stone-600 dark:text-zinc-400">
                {CATEGORY_STYLE_MAP[category].description}
              </p>
            </div>
          ))}
        </div>
      </section>
    );
  }

  const sortedCategories: NewsCategory[] = NEWS_CATEGORIES.toSorted((a, b) => {
    const diff = (result.probabilities[b] ?? 0) - (result.probabilities[a] ?? 0);
    if (Math.abs(diff) > 1e-9) return diff;
    return NEWS_CATEGORIES.indexOf(a) - NEWS_CATEGORIES.indexOf(b);
  });

  const barsRevealed = prefersReducedMotion || animatedId === result.id;

  return (
    <section
      aria-labelledby="result-heading"
      className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/70"
    >
      {/* Header metadata row */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-3.5 dark:border-zinc-800">
        <div className="flex flex-wrap items-center gap-2">
          <h2
            id="result-heading"
            className="font-serif text-lg font-bold text-stone-900 dark:text-zinc-50"
          >
            Classification Result
          </h2>
          {isRestoredFromHistory && (
            <span className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
              <Clock className="h-3 w-3" aria-hidden="true" />
              <span>From history</span>
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs text-stone-600 dark:text-zinc-400">
          {result.timestamp && (
            <time dateTime={result.timestamp}>
              {formatTimestamp(result.timestamp)}
            </time>
          )}
          <span className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 font-mono text-[11px] font-medium text-stone-700 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300">
            v{result.model_version}
          </span>
        </div>
      </div>

      {/* Analyzed headline & Primary verdict */}
      <div className="mt-4 flex flex-col gap-4 border-b border-stone-100 pb-5 sm:flex-row sm:items-start sm:justify-between dark:border-zinc-800">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold uppercase tracking-wider text-stone-500 dark:text-zinc-400">
            Analyzed Headline
          </p>
          <blockquote
            style={{ overflowWrap: 'anywhere' }}
            className="mt-1.5 font-serif text-lg leading-snug font-medium text-stone-900 dark:text-zinc-100"
          >
            “{result.headline}”
          </blockquote>
        </div>

        <div className="flex shrink-0 flex-row items-center justify-between gap-4 rounded-lg border border-stone-200 bg-stone-50/80 px-4 py-3 sm:flex-col sm:items-end sm:justify-center dark:border-zinc-800 dark:bg-zinc-950/60">
          <CategoryBadge category={result.predicted_category} size="md" />
          <div className="text-end">
            <p className="font-mono text-2xl font-bold tracking-tight tabular-nums text-stone-950 dark:text-zinc-50">
              {formatPercent(result.confidence, 1)}
            </p>
            <p className="text-[11px] font-medium uppercase tracking-wider text-stone-500 dark:text-zinc-400">
              Confidence
            </p>
          </div>
        </div>
      </div>

      {/* All 4 Category Probability Bars */}
      <div className="mt-5">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400">
          Probability Distribution Across All Categories
        </h3>

        <ul className="mt-3 space-y-3.5">
          {sortedCategories.map((category) => {
            const probability = Math.max(
              0,
              Math.min(1, result.probabilities[category] ?? 0),
            );
            const isWinner = category === result.predicted_category;
            const catStyle = CATEGORY_STYLE_MAP[category];
            const scaleValue = barsRevealed ? probability : 0;

            return (
              <li key={category} className="space-y-1.5">
                <div className="flex items-center justify-between gap-2 text-sm">
                  <div className="flex items-center gap-2">
                    <span
                      className={
                        isWinner
                          ? `font-semibold ${catStyle.accentTextClass}`
                          : 'font-medium text-stone-700 dark:text-zinc-300'
                      }
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <CategoryIcon
                          category={category}
                          className="h-3.5 w-3.5 shrink-0"
                        />
                        <span>{category}</span>
                      </span>
                    </span>
                    {isWinner && (
                      <span className="inline-flex items-center gap-1 rounded bg-stone-900 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-white dark:bg-zinc-100 dark:text-zinc-950">
                        <CheckCircle2
                          className="h-2.5 w-2.5"
                          aria-hidden="true"
                        />
                        <span>Top Match</span>
                      </span>
                    )}
                  </div>

                  <span
                    className={`font-mono text-sm tabular-nums ${
                      isWinner
                        ? 'font-bold text-stone-950 dark:text-zinc-50'
                        : 'font-medium text-stone-600 dark:text-zinc-400'
                    }`}
                  >
                    {formatPercent(probability, 1)}
                  </span>
                </div>

                <div
                  aria-hidden="true"
                  className="prob-bar-track h-2.5 w-full overflow-hidden rounded-full bg-stone-200 dark:bg-zinc-800"
                >
                  <div
                    className={`prob-bar-fill h-full w-full rounded-full ${catStyle.barClass} ${
                      isWinner ? 'opacity-100' : 'opacity-45'
                    }`}
                    style={{ transform: `scaleX(${scaleValue})` }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}
