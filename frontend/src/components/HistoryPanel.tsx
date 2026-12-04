import { History, Trash2 } from 'lucide-react';
import { formatPercent } from '../api/client.ts';
import {
  MAX_HISTORY_ITEMS,
  type PredictionHistoryItem,
} from '../types/news.ts';
import { CategoryBadge } from './CategoryBadge.tsx';

interface HistoryPanelProps {
  items: PredictionHistoryItem[];
  activeId: string | null;
  onSelectItem: (item: PredictionHistoryItem) => void;
  onClearHistory: () => void;
}

function formatHistoryTime(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

export function HistoryPanel({
  items,
  activeId,
  onSelectItem,
  onClearHistory,
}: HistoryPanelProps) {
  return (
    <aside
      aria-labelledby="history-heading"
      className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs dark:border-zinc-800 dark:bg-zinc-900/70"
    >
      <div className="flex items-center justify-between gap-2 border-b border-stone-100 pb-3.5 dark:border-zinc-800">
        <div className="flex items-center gap-2">
          <History
            className="h-4 w-4 text-stone-600 dark:text-zinc-400"
            aria-hidden="true"
          />
          <h2
            id="history-heading"
            className="font-serif text-base font-bold text-stone-900 dark:text-zinc-50"
          >
            Recent History
          </h2>
          <span className="rounded-full bg-stone-100 px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-stone-700 dark:bg-zinc-800 dark:text-zinc-300">
            {items.length}/{MAX_HISTORY_ITEMS}
          </span>
        </div>

        {items.length > 0 && (
          <button
            type="button"
            onClick={onClearHistory}
            className="inline-flex min-h-[36px] items-center gap-1.5 rounded-md border border-stone-200 bg-stone-50 px-2.5 py-1 text-xs font-medium text-stone-700 transition-colors hover:border-rose-300 hover:bg-rose-50 hover:text-rose-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300 dark:hover:border-rose-800 dark:hover:bg-rose-950/60 dark:hover:text-rose-300 dark:focus-visible:outline-blue-400"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Clear History</span>
          </button>
        )}
      </div>

      {items.length === 0 ? (
        <div className="py-8 text-center">
          <p className="text-sm font-medium text-stone-700 dark:text-zinc-300">
            No saved predictions yet
          </p>
          <p className="mt-1 text-xs leading-relaxed text-stone-500 dark:text-zinc-400">
            Your last {MAX_HISTORY_ITEMS} analyzed headlines will appear here
            automatically for quick review.
          </p>
        </div>
      ) : (
        <ul className="mt-3 space-y-2">
          {items.map((item) => {
            const isActive = item.id === activeId;
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => onSelectItem(item)}
                  aria-current={isActive ? 'true' : undefined}
                  className={`w-full rounded-lg border p-3 text-start transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400 ${
                    isActive
                      ? 'border-stone-800 bg-stone-100/90 dark:border-zinc-400 dark:bg-zinc-800'
                      : 'border-stone-200 bg-stone-50/50 hover:border-stone-300 hover:bg-stone-100/70 dark:border-zinc-800 dark:bg-zinc-950/40 dark:hover:border-zinc-700 dark:hover:bg-zinc-800/60'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <CategoryBadge
                      category={item.predicted_category}
                      size="sm"
                    />
                    <span className="font-mono text-xs font-semibold tabular-nums text-stone-800 dark:text-zinc-200">
                      {formatPercent(item.confidence, 1)}
                    </span>
                  </div>

                  <p
                    style={{ overflowWrap: 'anywhere' }}
                    className="mt-2 line-clamp-2 text-xs leading-relaxed font-medium text-stone-900 dark:text-zinc-100"
                  >
                    {item.headline}
                  </p>

                  <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-stone-500 dark:text-zinc-400">
                    <time dateTime={item.timestamp}>
                      {formatHistoryTime(item.timestamp)}
                    </time>
                    {isActive && (
                      <span className="font-semibold text-stone-800 dark:text-zinc-200">
                        Inspecting
                      </span>
                    )}
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
