import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Download,
  FileJson,
  Layers,
  Loader2,
  RefreshCw,
  RotateCcw,
  Sparkles,
  X,
} from 'lucide-react';
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react';
import {
  ApiRequestError,
  createEmptyCategoryCounts,
  fetchBatchStatus,
  formatPercent,
  submitBatch,
} from '../api/client.ts';
import {
  CATEGORY_STYLE_MAP,
  MAX_HEADLINE_CHARS,
  MIN_HEADLINE_CHARS,
  NEWS_CATEGORIES,
  SAMPLE_BATCH_HEADLINES,
  type BatchJobStatus,
  type BatchJobStatusResponse,
  type NewsCategory,
} from '../types/news.ts';
import { CategoryBadge, CategoryIcon } from './CategoryBadge.tsx';

const JOB_ID_REGEX = /^[a-zA-Z0-9_-]{4,64}$/;

interface BatchPanelProps {
  onAnnounce: (message: string) => void;
}

interface ParsedBatchLine {
  lineNumber: number;
  text: string;
}

function parseBatchInput(raw: string): ParsedBatchLine[] {
  const lines = raw.split(/\r?\n/);
  const parsed: ParsedBatchLine[] = [];
  for (let i = 0; i < lines.length; i += 1) {
    const trimmed = lines[i].trim();
    if (trimmed.length > 0) {
      parsed.push({ lineNumber: i + 1, text: trimmed });
    }
  }
  return parsed;
}

function formatStatusTimestamp(isoString?: string | null): string {
  if (!isoString) return '';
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

function getStatusPresentation(status: BatchJobStatus): {
  label: string;
  badgeClass: string;
  animate: boolean;
} {
  switch (status) {
    case 'queued':
      return {
        label: 'Queued',
        badgeClass:
          'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-800/80 dark:bg-amber-950/60 dark:text-amber-300',
        animate: false,
      };
    case 'processing':
      return {
        label: 'Processing',
        badgeClass:
          'border-blue-200 bg-blue-50 text-blue-800 dark:border-blue-800/80 dark:bg-blue-950/60 dark:text-blue-300',
        animate: true,
      };
    case 'completed':
      return {
        label: 'Completed',
        badgeClass:
          'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950/60 dark:text-emerald-300',
        animate: false,
      };
    case 'failed':
      return {
        label: 'Failed',
        badgeClass:
          'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-800/80 dark:bg-rose-950/60 dark:text-rose-300',
        animate: false,
      };
  }
}

export function BatchPanel({ onAnnounce }: BatchPanelProps) {
  const textareaId = useId();
  const jobIdInputId = useId();
  const instructionsId = useId();
  const errorId = useId();
  const jobIdErrorId = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const submitAbortRef = useRef<AbortController | null>(null);
  const manualPollAbortRef = useRef<AbortController | null>(null);

  const [rawInput, setRawInput] = useState('');
  const [customJobId, setCustomJobId] = useState('');
  const [hasInteracted, setHasInteracted] = useState(false);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isManualPolling, setIsManualPolling] = useState(false);
  const [submitError, setSubmitError] = useState<ApiRequestError | null>(null);
  const [pollError, setPollError] = useState<ApiRequestError | null>(null);

  const [jobStatus, setJobStatus] = useState<BatchJobStatusResponse | null>(
    null,
  );
  const [isIdempotentReplay, setIsIdempotentReplay] = useState(false);
  const [pollAttempt, setPollAttempt] = useState(0);

  const parsedLines = useMemo(() => parseBatchInput(rawInput), [rawInput]);

  const invalidLine = useMemo(() => {
    return (
      parsedLines.find(
        (item) =>
          item.text.length < MIN_HEADLINE_CHARS ||
          item.text.length > MAX_HEADLINE_CHARS,
      ) ?? null
    );
  }, [parsedLines]);

  const trimmedJobId = customJobId.trim();
  const jobIdError = useMemo(() => {
    if (trimmedJobId.length === 0) return null;
    if (!JOB_ID_REGEX.test(trimmedJobId)) {
      return 'Job ID must be 4–64 characters using only letters, numbers, "-" or "_".';
    }
    return null;
  }, [trimmedJobId]);

  const isBatchValid =
    parsedLines.length > 0 && invalidLine === null && jobIdError === null;

  const validationMessage = useMemo(() => {
    if (invalidLine) {
      if (invalidLine.text.length < MIN_HEADLINE_CHARS) {
        return `Line ${invalidLine.lineNumber} has ${invalidLine.text.length} characters; each headline must be at least ${MIN_HEADLINE_CHARS} characters.`;
      }
      return `Line ${invalidLine.lineNumber} has ${invalidLine.text.length} characters; each headline must be ${MAX_HEADLINE_CHARS} characters or fewer.`;
    }
    if (hasInteracted && parsedLines.length === 0) {
      return 'Enter at least 1 news headline (one per line) to submit a batch job.';
    }
    return null;
  }, [hasInteracted, invalidLine, parsedLines.length]);

  const activeJobId = jobStatus?.job_id ?? null;
  const activeStatus = jobStatus?.status ?? null;
  const shouldPoll =
    activeJobId !== null &&
    (activeStatus === 'queued' || activeStatus === 'processing');

  useEffect(() => {
    return () => {
      submitAbortRef.current?.abort();
      manualPollAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!shouldPoll || !activeJobId) {
      return;
    }

    const controller = new AbortController();
    let isCurrent = true;
    const delayMs = pollAttempt === 0 ? 450 : 1500;

    const timerId = window.setTimeout(() => {
      fetchBatchStatus(activeJobId, controller.signal)
        .then((nextStatus) => {
          if (!isCurrent) return;
          setJobStatus(nextStatus);
          setPollError(null);
          setPollAttempt((prev) => prev + 1);

          if (nextStatus.status === 'completed') {
            onAnnounce(
              `Batch job ${nextStatus.job_id} completed with ${nextStatus.results.length} classified headlines.`,
            );
          } else if (nextStatus.status === 'failed') {
            onAnnounce(
              `Batch job ${nextStatus.job_id} failed${nextStatus.error ? `: ${nextStatus.error}` : '.'}`,
            );
          }
        })
        .catch((error: unknown) => {
          if (!isCurrent) return;
          if (
            controller.signal.aborted &&
            !(error instanceof ApiRequestError)
          ) {
            return;
          }
          setPollError(
            error instanceof ApiRequestError
              ? error
              : new ApiRequestError(
                  'unexpected',
                  'Unable to poll batch job status.',
                ),
          );
        });
    }, delayMs);

    return () => {
      isCurrent = false;
      controller.abort();
      window.clearTimeout(timerId);
    };
  }, [activeJobId, shouldPoll, pollAttempt, onAnnounce]);

  const handleLoadSampleBatch = () => {
    setRawInput(SAMPLE_BATCH_HEADLINES.join('\n'));
    setHasInteracted(false);
    setSubmitError(null);
    onAnnounce(
      `Loaded ${SAMPLE_BATCH_HEADLINES.length} sample headlines into the batch queue.`,
    );
  };

  const handleClearInput = () => {
    setRawInput('');
    setHasInteracted(false);
    setSubmitError(null);
    textareaRef.current?.focus();
  };

  const handleManualPoll = useCallback(async () => {
    if (!activeJobId || isManualPolling) return;

    manualPollAbortRef.current?.abort();
    const controller = new AbortController();
    manualPollAbortRef.current = controller;

    setIsManualPolling(true);
    setPollError(null);

    try {
      const nextStatus = await fetchBatchStatus(activeJobId, controller.signal);
      if (manualPollAbortRef.current !== controller) return;
      setJobStatus(nextStatus);
      setPollAttempt((prev) => prev + 1);
      onAnnounce(`Batch job ${nextStatus.job_id} status is ${nextStatus.status}.`);
    } catch (error: unknown) {
      if (
        controller.signal.aborted &&
        !(error instanceof ApiRequestError)
      ) {
        return;
      }
      if (manualPollAbortRef.current !== controller) return;
      setPollError(
        error instanceof ApiRequestError
          ? error
          : new ApiRequestError(
              'unexpected',
              'Failed to refresh batch job status.',
            ),
      );
    } finally {
      if (manualPollAbortRef.current === controller) {
        setIsManualPolling(false);
      }
    }
  }, [activeJobId, isManualPolling, onAnnounce]);

  const triggerSubmit = async () => {
    setHasInteracted(true);
    if (!isBatchValid || isSubmitting) {
      textareaRef.current?.focus();
      return;
    }

    submitAbortRef.current?.abort();
    manualPollAbortRef.current?.abort();
    const controller = new AbortController();
    submitAbortRef.current = controller;

    setIsSubmitting(true);
    setSubmitError(null);
    setPollError(null);

    const headlines = parsedLines.map((item) => item.text);
    const trimmedKey = customJobId.trim();

    try {
      const submitted = await submitBatch(
        headlines,
        trimmedKey || undefined,
        controller.signal,
      );
      if (submitAbortRef.current !== controller) return;

      setIsIdempotentReplay(Boolean(submitted.idempotent_replay));
      setPollAttempt(0);

      if (submitted.status === 'completed' || submitted.status === 'failed') {
        const hydrated = await fetchBatchStatus(
          submitted.job_id,
          controller.signal,
        );
        if (submitAbortRef.current !== controller) return;
        setJobStatus(hydrated);
        onAnnounce(
          `Batch job ${hydrated.job_id} ${hydrated.status} (${hydrated.results.length} results).`,
        );
      } else {
        setJobStatus({
          job_id: submitted.job_id,
          status: submitted.status,
          total_headlines: submitted.total_headlines,
          processed_headlines: 0,
          created_at: submitted.created_at,
          queue_backend: submitted.queue_backend,
          summary: createEmptyCategoryCounts(),
          results: [],
        });
        onAnnounce(
          `Submitted batch job ${submitted.job_id} with ${submitted.total_headlines} headlines. Polling for completion.`,
        );
      }
    } catch (error: unknown) {
      if (
        controller.signal.aborted &&
        !(error instanceof ApiRequestError)
      ) {
        return;
      }
      if (submitAbortRef.current !== controller) return;

      setSubmitError(
        error instanceof ApiRequestError
          ? error
          : new ApiRequestError(
              'unexpected',
              'An unexpected error occurred while submitting the batch job.',
            ),
      );
    } finally {
      if (submitAbortRef.current === controller) {
        setIsSubmitting(false);
      }
    }
  };

  const handleFormSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void triggerSubmit();
  };

  const handleTextareaKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key === 'Enter' &&
      (event.metaKey || event.ctrlKey) &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      void triggerSubmit();
    }
  };

  const handleDownloadJson = () => {
    if (!jobStatus) return;
    const payload = JSON.stringify(jobStatus, null, 2);
    const blob = new Blob([payload], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `ag-news-batch-${jobStatus.job_id}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    onAnnounce(`Downloaded JSON results for batch job ${jobStatus.job_id}.`);
  };

  const summaryCounts = useMemo(() => {
    if (!jobStatus) return createEmptyCategoryCounts();
    const counts = { ...jobStatus.summary };
    const totalInSummary = NEWS_CATEGORIES.reduce(
      (sum, cat) => sum + (counts[cat] ?? 0),
      0,
    );
    if (totalInSummary === 0 && jobStatus.results.length > 0) {
      for (const item of jobStatus.results) {
        counts[item.predicted_category] =
          (counts[item.predicted_category] ?? 0) + 1;
      }
    }
    return counts;
  }, [jobStatus]);

  const classifiedTotal = useMemo(
    () =>
      NEWS_CATEGORIES.reduce((sum, cat) => sum + (summaryCounts[cat] ?? 0), 0),
    [summaryCounts],
  );

  const statusMeta = jobStatus
    ? getStatusPresentation(jobStatus.status)
    : null;

  return (
    <div className="space-y-6">
      {/* Batch Submission Card */}
      <section
        aria-labelledby="batch-heading"
        className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/70"
      >
        <div className="flex flex-col gap-3 border-b border-stone-100 pb-4 sm:flex-row sm:items-center sm:justify-between dark:border-zinc-800">
          <div>
            <h2
              id="batch-heading"
              className="font-serif text-lg font-bold text-stone-900 dark:text-zinc-50"
            >
              Batch Queue Classification
            </h2>
            <p className="mt-0.5 text-sm text-stone-600 dark:text-zinc-400">
              Submit multiple headlines (one per line) to enqueue asynchronous
              inference and track live worker progress.
            </p>
          </div>

          <button
            type="button"
            onClick={handleLoadSampleBatch}
            disabled={isSubmitting}
            className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-2 self-start rounded-lg border border-stone-300 bg-stone-50 px-3.5 py-2 text-xs font-semibold text-stone-800 transition-colors hover:bg-stone-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:opacity-60 sm:self-center dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100 dark:hover:bg-zinc-800 dark:focus-visible:outline-blue-400"
          >
            <Sparkles className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Load Sample Batch (8 headlines)</span>
          </button>
        </div>

        <form onSubmit={handleFormSubmit} noValidate className="mt-5 space-y-4">
          <div className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <label
                htmlFor={textareaId}
                className="text-sm font-semibold text-stone-900 dark:text-zinc-100"
              >
                Headlines (one per line)
              </label>

              <div className="flex items-center gap-3">
                {rawInput.length > 0 && !isSubmitting && (
                  <button
                    type="button"
                    onClick={handleClearInput}
                    className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium text-stone-600 transition-colors hover:bg-stone-100 hover:text-stone-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-zinc-100 dark:focus-visible:outline-blue-400"
                  >
                    <X className="h-3 w-3" aria-hidden="true" />
                    <span>Clear</span>
                  </button>
                )}

                <span
                  className={`font-mono text-xs tabular-nums ${
                    invalidLine
                      ? 'font-semibold text-rose-700 dark:text-rose-400'
                      : parsedLines.length > 0
                        ? 'text-emerald-700 dark:text-emerald-400'
                        : 'text-stone-600 dark:text-zinc-400'
                  }`}
                >
                  {parsedLines.length}{' '}
                  {parsedLines.length === 1 ? 'headline' : 'headlines'}
                </span>
              </div>
            </div>

            <p
              id={instructionsId}
              className="text-xs text-stone-600 dark:text-zinc-400"
            >
              Each non-empty line must be {MIN_HEADLINE_CHARS}–
              {MAX_HEADLINE_CHARS} characters. Press{' '}
              <kbd className="rounded border border-stone-300 bg-stone-100 px-1 py-0.5 font-mono text-[11px] text-stone-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                Ctrl
              </kbd>{' '}
              +{' '}
              <kbd className="rounded border border-stone-300 bg-stone-100 px-1 py-0.5 font-mono text-[11px] text-stone-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                Enter
              </kbd>{' '}
              to submit.
            </p>

            <textarea
              ref={textareaRef}
              id={textareaId}
              name="batch-headlines"
              rows={6}
              required
              aria-invalid={validationMessage ? 'true' : 'false'}
              aria-describedby={
                validationMessage
                  ? `${instructionsId} ${errorId}`
                  : instructionsId
              }
              value={rawInput}
              onChange={(e) => {
                setHasInteracted(true);
                setRawInput(e.target.value);
                if (submitError) setSubmitError(null);
              }}
              onKeyDown={handleTextareaKeyDown}
              placeholder={
                'UN Security Council Convenes Emergency Session Over Red Sea Maritime Corridor\nOlympic Marathon Champion Shatters World Record in Final Kilometer Sprint'
              }
              className={`mt-1 block min-h-[164px] w-full resize-y rounded-lg border bg-white px-3.5 py-2.5 text-sm leading-relaxed text-stone-900 placeholder:text-stone-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder:text-zinc-500 dark:focus-visible:outline-blue-400 ${
                validationMessage
                  ? 'border-rose-600 bg-rose-50/40 dark:border-rose-500 dark:bg-rose-950/20'
                  : 'border-stone-400 hover:border-stone-500 dark:border-zinc-600 dark:hover:border-zinc-500'
              }`}
            />

            {validationMessage && (
              <p
                id={errorId}
                className="mt-1 flex items-start gap-1.5 text-xs font-medium text-rose-700 dark:text-rose-400"
              >
                <AlertCircle
                  className="mt-0.5 h-3.5 w-3.5 shrink-0"
                  aria-hidden="true"
                />
                <span>
                  <span className="visually-hidden">Error: </span>
                  {validationMessage}
                </span>
              </p>
            )}
          </div>

          {/* Optional Idempotency / Custom Job ID */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-12 sm:items-end">
            <div className="sm:col-span-7">
              <label
                htmlFor={jobIdInputId}
                className="block text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400"
              >
                Custom Idempotency Key / Job ID (optional)
              </label>
              <input
                id={jobIdInputId}
                type="text"
                name="job-id"
                maxLength={64}
                aria-invalid={jobIdError ? 'true' : 'false'}
                aria-describedby={jobIdError ? jobIdErrorId : undefined}
                value={customJobId}
                onChange={(e) => {
                  setCustomJobId(e.target.value);
                  if (submitError) setSubmitError(null);
                }}
                placeholder="e.g., editorial-wire-morning-01"
                className={`mt-1.5 block min-h-[44px] w-full rounded-lg border bg-white px-3.5 py-2 font-mono text-xs text-stone-900 placeholder:text-stone-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder:text-zinc-500 dark:focus-visible:outline-blue-400 ${
                  jobIdError
                    ? 'border-rose-600 bg-rose-50/40 dark:border-rose-500 dark:bg-rose-950/20'
                    : 'border-stone-300 dark:border-zinc-700'
                }`}
              />
              {jobIdError && (
                <p
                  id={jobIdErrorId}
                  className="mt-1 flex items-start gap-1.5 text-xs font-medium text-rose-700 dark:text-rose-400"
                >
                  <AlertCircle
                    className="mt-0.5 h-3.5 w-3.5 shrink-0"
                    aria-hidden="true"
                  />
                  <span>{jobIdError}</span>
                </p>
              )}
            </div>

            <div className="flex sm:col-span-5 sm:justify-end">
              <button
                type="submit"
                disabled={isSubmitting || !isBatchValid}
                className="inline-flex min-h-[48px] w-full items-center justify-center gap-2 rounded-lg bg-stone-900 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-stone-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:bg-stone-300 disabled:text-stone-600 sm:w-auto dark:bg-zinc-100 dark:text-zinc-950 dark:hover:bg-white dark:focus-visible:outline-blue-400 dark:disabled:bg-zinc-800 dark:disabled:text-zinc-500"
              >
                {isSubmitting ? (
                  <>
                    <Loader2
                      className="spinner-icon h-4 w-4 shrink-0"
                      aria-hidden="true"
                    />
                    <span>Submitting Batch...</span>
                  </>
                ) : (
                  <>
                    <Layers className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>Submit Batch</span>
                  </>
                )}
              </button>
            </div>
          </div>

          {submitError && (
            <div
              role="alert"
              className="flex flex-col gap-2.5 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-900 sm:flex-row sm:items-center sm:justify-between dark:border-rose-800/80 dark:bg-rose-950/50 dark:text-rose-200"
            >
              <div className="flex items-start gap-2.5">
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0 text-rose-700 dark:text-rose-400"
                  aria-hidden="true"
                />
                <div>
                  <p className="font-semibold">
                    {submitError.kind === 'rate_limit'
                      ? 'Rate limit reached (HTTP 429)'
                      : submitError.kind === 'validation'
                        ? 'Batch validation failed (HTTP 422)'
                        : submitError.kind === 'not_found'
                          ? 'Batch endpoint unavailable (HTTP 404)'
                          : submitError.kind === 'service_unavailable'
                            ? 'Model service temporarily unavailable (HTTP 503)'
                            : 'Batch submission failed'}
                  </p>
                  <p className="mt-0.5 text-xs leading-relaxed opacity-90">
                    {submitError.message}
                  </p>
                </div>
              </div>

              {submitError.kind !== 'validation' && isBatchValid && (
                <button
                  type="button"
                  onClick={() => void triggerSubmit()}
                  disabled={isSubmitting}
                  className="inline-flex min-h-[38px] shrink-0 items-center justify-center gap-1.5 self-start rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-900 transition-colors hover:bg-rose-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 sm:self-center dark:border-rose-700 dark:bg-zinc-900 dark:text-rose-200 dark:hover:bg-rose-950 dark:focus-visible:outline-blue-400"
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Retry</span>
                </button>
              )}
            </div>
          )}
        </form>
      </section>

      {/* Job Status & Results Area */}
      {!jobStatus ? (
        <section
          aria-labelledby="batch-empty-heading"
          className="rounded-xl border border-dashed border-stone-300 bg-stone-50/70 p-6 dark:border-zinc-700 dark:bg-zinc-900/40"
        >
          <div className="flex items-center gap-2 text-stone-700 dark:text-zinc-300">
            <FileJson className="h-4 w-4 shrink-0" aria-hidden="true" />
            <h3
              id="batch-empty-heading"
              className="font-serif text-base font-bold text-stone-900 dark:text-zinc-100"
            >
              Asynchronous Batch Results
            </h3>
          </div>
          <p className="mt-2 max-w-2xl text-sm text-stone-600 dark:text-zinc-400">
            Load the 8-headline sample batch or paste your own headlines above
            to enqueue a job on <code className="font-mono text-xs">/api/batch</code>.
            Status automatically polls from <span className="font-mono text-xs">queued</span>{' '}
            to <span className="font-mono text-xs">processing</span> to{' '}
            <span className="font-mono text-xs">completed</span>, then unlocks
            category summaries and JSON export.
          </p>
        </section>
      ) : (
        <section
          aria-labelledby="batch-status-heading"
          className="space-y-6 rounded-xl border border-stone-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/70"
        >
          {/* Job Metadata Header */}
          <div className="flex flex-col gap-3 border-b border-stone-100 pb-4 sm:flex-row sm:items-center sm:justify-between dark:border-zinc-800">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <h3
                  id="batch-status-heading"
                  className="font-serif text-lg font-bold text-stone-900 dark:text-zinc-50"
                >
                  Batch Job Status
                </h3>

                {statusMeta && (
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusMeta.badgeClass}`}
                  >
                    {statusMeta.animate ? (
                      <Loader2
                        className="spinner-icon h-3.5 w-3.5"
                        aria-hidden="true"
                      />
                    ) : jobStatus.status === 'completed' ? (
                      <CheckCircle2
                        className="h-3.5 w-3.5"
                        aria-hidden="true"
                      />
                    ) : jobStatus.status === 'failed' ? (
                      <AlertCircle
                        className="h-3.5 w-3.5"
                        aria-hidden="true"
                      />
                    ) : (
                      <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    <span>{statusMeta.label}</span>
                  </span>
                )}

                {isIdempotentReplay && (
                  <span className="inline-flex items-center rounded-md border border-stone-200 bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                    Idempotent Replay
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-stone-600 dark:text-zinc-400">
                <span>
                  Job ID:{' '}
                  <code className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-stone-900 dark:bg-zinc-800 dark:text-zinc-100">
                    {jobStatus.job_id}
                  </code>
                </span>
                <span className="font-mono tabular-nums">
                  {jobStatus.processed_headlines ?? jobStatus.results.length} /{' '}
                  {jobStatus.total_headlines} headlines
                </span>
                {jobStatus.queue_backend && (
                  <span>
                    Queue:{' '}
                    <span className="font-mono font-medium uppercase">
                      {jobStatus.queue_backend}
                    </span>
                  </span>
                )}
                {jobStatus.model_version && (
                  <span className="font-mono">v{jobStatus.model_version}</span>
                )}
                {(jobStatus.completed_at || jobStatus.created_at) && (
                  <time
                    dateTime={
                      jobStatus.completed_at ?? jobStatus.created_at ?? undefined
                    }
                  >
                    {formatStatusTimestamp(
                      jobStatus.completed_at ?? jobStatus.created_at,
                    )}
                  </time>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void handleManualPoll()}
                disabled={isManualPolling}
                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-stone-300 bg-stone-50 px-3 py-1.5 text-xs font-semibold text-stone-800 transition-colors hover:bg-stone-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:opacity-60 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800 dark:focus-visible:outline-blue-400"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${isManualPolling ? 'spinner-icon' : ''}`}
                  aria-hidden="true"
                />
                <span>Refresh Status</span>
              </button>

              <button
                type="button"
                onClick={handleDownloadJson}
                disabled={
                  jobStatus.results.length === 0 &&
                  jobStatus.status !== 'completed'
                }
                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg bg-stone-900 px-3.5 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-stone-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:bg-stone-300 disabled:text-stone-600 dark:bg-zinc-100 dark:text-zinc-950 dark:hover:bg-white dark:focus-visible:outline-blue-400 dark:disabled:bg-zinc-800 dark:disabled:text-zinc-500"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Download JSON</span>
              </button>
            </div>
          </div>

          {pollError && (
            <div
              role="alert"
              className="flex flex-col gap-2 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900 sm:flex-row sm:items-center sm:justify-between dark:border-amber-800/80 dark:bg-amber-950/50 dark:text-amber-200"
            >
              <span>
                Status polling interrupted: {pollError.message}
              </span>
              <button
                type="button"
                onClick={() => void handleManualPoll()}
                className="inline-flex min-h-[34px] shrink-0 items-center gap-1.5 self-start rounded-md border border-amber-400 bg-white px-2.5 py-1 font-semibold text-amber-900 hover:bg-amber-100 sm:self-center dark:border-amber-700 dark:bg-zinc-900 dark:text-amber-200 dark:hover:bg-amber-950"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                <span>Retry Poll</span>
              </button>
            </div>
          )}

          {jobStatus.status === 'failed' && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-800/80 dark:bg-rose-950/50 dark:text-rose-200"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0 text-rose-700 dark:text-rose-400"
                aria-hidden="true"
              />
              <div>
                <p className="font-semibold">Batch processing failed</p>
                <p className="mt-0.5 text-xs">
                  {jobStatus.error ??
                    'The batch worker encountered an error while processing this job.'}
                </p>
              </div>
            </div>
          )}

          {/* Category Summary Breakdown */}
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400">
              Category Summary Breakdown
            </h4>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {NEWS_CATEGORIES.map((category: NewsCategory) => {
                const count = summaryCounts[category] ?? 0;
                const share = classifiedTotal > 0 ? count / classifiedTotal : 0;
                const catStyle = CATEGORY_STYLE_MAP[category];

                return (
                  <div
                    key={category}
                    className="rounded-lg border border-stone-200 bg-stone-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950/50"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 text-xs font-semibold ${catStyle.accentTextClass}`}
                      >
                        <CategoryIcon category={category} className="h-3.5 w-3.5" />
                        <span>{category}</span>
                      </span>
                      <span className="font-mono text-xs tabular-nums text-stone-600 dark:text-zinc-400">
                        {formatPercent(share, 1)}
                      </span>
                    </div>

                    <p className="mt-2 font-mono text-2xl font-bold tabular-nums text-stone-950 dark:text-zinc-50">
                      {count}
                    </p>

                    <div
                      aria-hidden="true"
                      className="prob-bar-track mt-2 h-1.5 w-full overflow-hidden rounded-full bg-stone-200 dark:bg-zinc-800"
                    >
                      <div
                        className={`prob-bar-fill h-full w-full rounded-full ${catStyle.barClass}`}
                        style={{ transform: `scaleX(${share})` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Predictions Table */}
          <div>
            <div className="flex items-center justify-between gap-2">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400">
                Headline Predictions ({jobStatus.results.length})
              </h4>
            </div>

            {jobStatus.results.length === 0 ? (
              <div className="mt-3 rounded-lg border border-stone-200 bg-stone-50/60 px-4 py-6 text-center text-xs text-stone-600 dark:border-zinc-800 dark:bg-zinc-950/40 dark:text-zinc-400">
                {shouldPoll
                  ? 'Waiting for worker to complete batch predictions...'
                  : 'No prediction rows returned for this batch job.'}
              </div>
            ) : (
              <div className="mt-3 overflow-x-auto rounded-lg border border-stone-200 dark:border-zinc-800">
                <table className="w-full border-collapse text-left text-sm">
                  <thead className="bg-stone-50 text-xs font-semibold uppercase tracking-wider text-stone-600 dark:bg-zinc-950 dark:text-zinc-400">
                    <tr>
                      <th scope="col" className="px-3.5 py-2.5">
                        #
                      </th>
                      <th scope="col" className="px-3.5 py-2.5">
                        Headline
                      </th>
                      <th scope="col" className="px-3.5 py-2.5">
                        Category
                      </th>
                      <th scope="col" className="px-3.5 py-2.5 text-right">
                        Confidence
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100 bg-white dark:divide-zinc-800 dark:bg-zinc-900/40">
                    {jobStatus.results.map((item, idx) => (
                      <tr
                        key={`${idx}-${item.headline.slice(0, 24)}`}
                        className="transition-colors hover:bg-stone-50/80 dark:hover:bg-zinc-800/40"
                      >
                        <td className="px-3.5 py-3 align-top font-mono text-xs tabular-nums text-stone-500 dark:text-zinc-400">
                          {(item.index ?? idx) + 1}
                        </td>
                        <td
                          style={{ overflowWrap: 'anywhere' }}
                          className="max-w-xl px-3.5 py-3 align-top text-sm leading-relaxed text-stone-900 dark:text-zinc-100"
                        >
                          {item.headline}
                        </td>
                        <td className="px-3.5 py-3 align-top whitespace-nowrap">
                          <CategoryBadge
                            category={item.predicted_category}
                            size="sm"
                          />
                        </td>
                        <td className="px-3.5 py-3 text-right align-top font-mono text-sm font-semibold whitespace-nowrap tabular-nums text-stone-900 dark:text-zinc-100">
                          {formatPercent(item.confidence, 1)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
