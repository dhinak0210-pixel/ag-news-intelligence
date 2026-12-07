import { Activity, Layers, Newspaper } from 'lucide-react';
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react';
import {
  ApiRequestError,
  fetchHealth,
  predictHeadline,
} from './api/client.ts';
import { BatchPanel } from './components/BatchPanel.tsx';
import { Header, type HealthConnectionState } from './components/Header.tsx';
import { HeadlineForm } from './components/HeadlineForm.tsx';
import { HistoryPanel } from './components/HistoryPanel.tsx';
import { ResultCard } from './components/ResultCard.tsx';
import { TelemetryPanel } from './components/TelemetryPanel.tsx';
import {
  MAX_HISTORY_ITEMS,
  type AppTab,
  type HealthResponse,
  type PredictionHistoryItem,
  type ThemeMode,
} from './types/news.ts';
import {
  applyTheme,
  clearPredictionHistory,
  getStoredTheme,
  HISTORY_STORAGE_KEY,
  loadPredictionHistory,
  savePredictionHistory,
  THEME_STORAGE_KEY,
} from './utils/storage.ts';

function generateRecordId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(() => getStoredTheme());
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthState, setHealthState] =
    useState<HealthConnectionState>('connecting');
  const [healthError, setHealthError] = useState<string | null>(null);

  const [headline, setHeadline] = useState('');
  const [history, setHistory] = useState<PredictionHistoryItem[]>(() =>
    loadPredictionHistory(),
  );
  const [activeResult, setActiveResult] =
    useState<PredictionHistoryItem | null>(null);
  const [isRestoredFromHistory, setIsRestoredFromHistory] = useState(false);

  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isSlowRequest, setIsSlowRequest] = useState(false);
  const [apiError, setApiError] = useState<ApiRequestError | null>(null);

  const [healthAttempt, setHealthAttempt] = useState(0);
  const [activeTab, setActiveTab] = useState<AppTab>('single');
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const announceTimerRef = useRef<number | null>(null);
  const predictAbortRef = useRef<AbortController | null>(null);
  const tabButtonRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const announce = useCallback((message: string) => {
    if (announceTimerRef.current !== null) {
      window.clearTimeout(announceTimerRef.current);
    }
    setLiveAnnouncement('');
    announceTimerRef.current = window.setTimeout(() => {
      setLiveAnnouncement(message);
    }, 60);
  }, []);

  const handleRetryHealth = useCallback(() => {
    setHealthState('connecting');
    setHealthError(null);
    setHealthAttempt((attempt) => attempt + 1);
  }, []);

  useEffect(() => {
    applyTheme(theme);
  }, [theme]);

  useEffect(() => {
    const controller = new AbortController();
    let isActive = true;

    const wakingTimer = window.setTimeout(() => {
      if (isActive) {
        setHealthState((prev) => (prev === 'connecting' ? 'waking' : prev));
      }
    }, 3000);

    fetchHealth(controller.signal)
      .then((data) => {
        if (!isActive) return;
        setHealth(data);
        if (
          data.model_loaded &&
          (data.status === 'healthy' || data.status === 'ok')
        ) {
          setHealthState('online');
        } else {
          setHealthState('unloaded');
        }
        setHealthError(null);
      })
      .catch((error: unknown) => {
        if (!isActive) return;
        if (
          controller.signal.aborted &&
          !(error instanceof ApiRequestError)
        ) {
          return;
        }
        setHealthState('error');
        setHealthError(
          error instanceof ApiRequestError
            ? error.message
            : 'Unable to reach model server.',
        );
      })
      .finally(() => {
        window.clearTimeout(wakingTimer);
      });

    return () => {
      isActive = false;
      controller.abort();
      window.clearTimeout(wakingTimer);
    };
  }, [healthAttempt]);

  useEffect(() => {
    return () => {
      predictAbortRef.current?.abort();
      if (announceTimerRef.current !== null) {
        window.clearTimeout(announceTimerRef.current);
      }
    };
  }, []);

  // Sync theme and history changes across browser tabs
  useEffect(() => {
    const handleStorage = (event: StorageEvent) => {
      if (event.key === THEME_STORAGE_KEY) {
        setTheme(getStoredTheme());
      } else if (event.key === HISTORY_STORAGE_KEY) {
        setHistory(loadPredictionHistory());
      }
    };

    window.addEventListener('storage', handleStorage);
    return () => window.removeEventListener('storage', handleStorage);
  }, []);

  const handleToggleTheme = () => {
    setTheme((prev) => {
      const next: ThemeMode = prev === 'dark' ? 'light' : 'dark';
      applyTheme(next);
      announce(`Switched to ${next} mode.`);
      return next;
    });
  };

  const handleAnalyzeHeadline = async (trimmedHeadline: string) => {
    predictAbortRef.current?.abort();
    const controller = new AbortController();
    predictAbortRef.current = controller;

    setIsAnalyzing(true);
    setIsSlowRequest(false);
    setApiError(null);

    const slowTimer = window.setTimeout(() => {
      setIsSlowRequest(true);
    }, 3000);

    try {
      const response = await predictHeadline(trimmedHeadline, controller.signal);
      if (predictAbortRef.current !== controller) return;

      const entry: PredictionHistoryItem = {
        ...response,
        id: generateRecordId(),
        timestamp: new Date().toISOString(),
      };

      setHistory((prev) => {
        const next = [entry, ...prev].slice(0, MAX_HISTORY_ITEMS);
        savePredictionHistory(next);
        return next;
      });

      setActiveResult(entry);
      setIsRestoredFromHistory(false);
      announce(
        `Classified as ${response.predicted_category} with ${(response.confidence * 100).toFixed(1)} percent confidence.`,
      );

      if (healthState !== 'online') {
        setHealthState('connecting');
        setHealthError(null);
        setHealthAttempt((attempt) => attempt + 1);
      }
    } catch (error) {
      if (
        controller.signal.aborted &&
        !(error instanceof ApiRequestError)
      ) {
        return;
      }
      if (predictAbortRef.current !== controller) return;

      const normalizedError =
        error instanceof ApiRequestError
          ? error
          : new ApiRequestError(
              'unexpected',
              'An unexpected error occurred while classifying the headline.',
            );
      setApiError(normalizedError);
    } finally {
      window.clearTimeout(slowTimer);
      if (predictAbortRef.current === controller) {
        setIsAnalyzing(false);
        setIsSlowRequest(false);
      }
    }
  };

  const handleSelectHistoryItem = (item: PredictionHistoryItem) => {
    setHeadline(item.headline);
    setActiveResult(item);
    setIsRestoredFromHistory(true);
    setApiError(null);
    announce(
      `Loaded historical classification: ${item.predicted_category}, ${(item.confidence * 100).toFixed(1)} percent confidence.`,
    );
  };

  const handleClearHistory = () => {
    clearPredictionHistory();
    setHistory([]);
    if (isRestoredFromHistory) {
      setActiveResult(null);
      setIsRestoredFromHistory(false);
    }
    announce('Prediction history cleared.');
  };

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) => {
    const tabs: readonly AppTab[] = ['single', 'batch', 'telemetry'];
    let nextIndex: number | null = null;

    if (event.key === 'ArrowRight') {
      nextIndex = (index + 1) % tabs.length;
    } else if (event.key === 'ArrowLeft') {
      nextIndex = (index - 1 + tabs.length) % tabs.length;
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = tabs.length - 1;
    }

    if (nextIndex !== null) {
      event.preventDefault();
      setActiveTab(tabs[nextIndex]);
      tabButtonRefs.current[nextIndex]?.focus();
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-[#FAF9F6] text-stone-900 transition-colors dark:bg-[#111214] dark:text-zinc-100">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <div aria-live="polite" aria-atomic="true" className="visually-hidden">
        {liveAnnouncement}
      </div>

      <Header
        theme={theme}
        onToggleTheme={handleToggleTheme}
        health={health}
        healthState={healthState}
        healthError={healthError}
        onRetryHealth={handleRetryHealth}
      />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        {/* Workspace Navigation Tabs */}
        <div
          role="tablist"
          aria-label="Classification workspace views"
          className="mb-6 flex flex-wrap gap-1 border-b border-stone-200 dark:border-zinc-800"
        >
          {(
            [
              {
                id: 'single',
                label: 'Single Headline',
                Icon: Newspaper,
              },
              {
                id: 'batch',
                label: 'Batch Queue',
                Icon: Layers,
              },
              {
                id: 'telemetry',
                label: 'Observability',
                Icon: Activity,
              },
            ] as const
          ).map(({ id, label, Icon }, index) => {
            const isSelected = activeTab === id;
            return (
              <button
                key={id}
                ref={(el) => {
                  tabButtonRefs.current[index] = el;
                }}
                id={`tab-${id}`}
                type="button"
                role="tab"
                aria-selected={isSelected}
                aria-controls={`panel-${id}`}
                tabIndex={isSelected ? 0 : -1}
                onClick={() => setActiveTab(id)}
                onKeyDown={(e) => handleTabKeyDown(e, index)}
                className={`-mb-px inline-flex min-h-[44px] items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400 ${
                  isSelected
                    ? 'border-stone-900 text-stone-950 dark:border-zinc-100 dark:text-zinc-50'
                    : 'border-transparent text-stone-600 hover:border-stone-300 hover:text-stone-900 dark:text-zinc-400 dark:hover:border-zinc-700 dark:hover:text-zinc-200'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{label}</span>
              </button>
            );
          })}
        </div>

        {/* Tab 1: Single Headline (default exact existing experience) */}
        <div
          id="panel-single"
          role="tabpanel"
          aria-labelledby="tab-single"
          hidden={activeTab !== 'single'}
          className={activeTab === 'single' ? '' : 'hidden'}
        >
          <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12 lg:gap-8">
            <div className="space-y-6 lg:col-span-8">
              <HeadlineForm
                headline={headline}
                onHeadlineChange={setHeadline}
                onSubmitHeadline={handleAnalyzeHeadline}
                isAnalyzing={isAnalyzing}
                isSlowRequest={isSlowRequest}
                apiError={apiError}
                onDismissApiError={() => setApiError(null)}
                onAnnounce={announce}
              />

              <ResultCard
                result={activeResult}
                isRestoredFromHistory={isRestoredFromHistory}
              />
            </div>

            <div className="lg:sticky lg:top-6 lg:col-span-4">
              <HistoryPanel
                items={history}
                activeId={activeResult?.id ?? null}
                onSelectItem={handleSelectHistoryItem}
                onClearHistory={handleClearHistory}
              />
            </div>
          </div>
        </div>

        {/* Tab 2: Batch Queue */}
        <div
          id="panel-batch"
          role="tabpanel"
          aria-labelledby="tab-batch"
          hidden={activeTab !== 'batch'}
          className={activeTab === 'batch' ? '' : 'hidden'}
        >
          <BatchPanel onAnnounce={announce} />
        </div>

        {/* Tab 3: Observability */}
        <div
          id="panel-telemetry"
          role="tabpanel"
          aria-labelledby="tab-telemetry"
          hidden={activeTab !== 'telemetry'}
          className={activeTab === 'telemetry' ? '' : 'hidden'}
        >
          <TelemetryPanel
            isActive={activeTab === 'telemetry'}
            onAnnounce={announce}
          />
        </div>
      </main>

      <footer className="border-t border-stone-200 bg-white/70 py-4 text-xs text-stone-600 dark:border-zinc-800 dark:bg-zinc-950/70 dark:text-zinc-400">
        <div className="mx-auto flex max-w-6xl flex-col gap-1 px-4 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
          <p>
            AG News Intelligence Platform &middot; 4-Class News Topic Classifier
          </p>
          <p className="font-mono text-[11px]">
            Endpoints: /api/health &middot; /api/predict &middot; /api/batch &middot; /api/metrics
          </p>
        </div>
      </footer>
    </div>
  );
}

export default App;
