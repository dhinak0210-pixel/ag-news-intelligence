import {
  AlertCircle,
  Loader2,
  RotateCcw,
  Sparkles,
  X,
} from 'lucide-react';
import {
  useId,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react';
import type { ApiRequestError } from '../api/client.ts';
import {
  MAX_HEADLINE_CHARS,
  MIN_HEADLINE_CHARS,
  SAMPLE_HEADLINES,
  type NewsCategory,
} from '../types/news.ts';
import { CategoryIcon } from './CategoryBadge.tsx';

interface HeadlineFormProps {
  headline: string;
  onHeadlineChange: (nextValue: string) => void;
  onSubmitHeadline: (trimmedHeadline: string) => Promise<void>;
  isAnalyzing: boolean;
  isSlowRequest: boolean;
  apiError: ApiRequestError | null;
  onDismissApiError: () => void;
  onAnnounce: (message: string) => void;
}

export function HeadlineForm({
  headline,
  onHeadlineChange,
  onSubmitHeadline,
  isAnalyzing,
  isSlowRequest,
  apiError,
  onDismissApiError,
  onAnnounce,
}: HeadlineFormProps) {
  const inputId = useId();
  const constraintsId = useId();
  const errorId = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const [hasInteracted, setHasInteracted] = useState(false);
  const [hasBlurred, setHasBlurred] = useState(false);

  const trimmed = headline.trim();
  const charCount = trimmed.length;
  const isTooShort = charCount < MIN_HEADLINE_CHARS;
  const isTooLong = charCount > MAX_HEADLINE_CHARS;
  const isValidLength = !isTooShort && !isTooLong;

  // Avoid premature errors while typing on initial entry; show immediately if > max or after blur
  const shouldShowValidationError =
    isTooLong || (hasInteracted && hasBlurred && isTooShort);

  const validationMessage = isTooLong
    ? `Headline must be ${MAX_HEADLINE_CHARS} characters or fewer (currently ${charCount}).`
    : shouldShowValidationError
      ? `Enter at least ${MIN_HEADLINE_CHARS} non-whitespace characters (currently ${charCount}).`
      : null;

  const describedBy = validationMessage
    ? `${constraintsId} ${errorId}`
    : constraintsId;

  const handleChange = (nextValue: string) => {
    setHasInteracted(true);
    onHeadlineChange(nextValue);
    if (apiError) {
      onDismissApiError();
    }
  };

  const handleBlur = () => {
    setHasBlurred(true);
    if (hasInteracted && !isValidLength) {
      const msg = isTooLong
        ? `Headline must be ${MAX_HEADLINE_CHARS} characters or fewer.`
        : `Headline must be at least ${MIN_HEADLINE_CHARS} characters.`;
      onAnnounce(`Headline input error: ${msg}`);
    }
  };

  const handleSampleSelect = (category: NewsCategory, sampleText: string) => {
    setHasInteracted(false);
    setHasBlurred(false);
    if (apiError) {
      onDismissApiError();
    }
    onHeadlineChange(sampleText);
    onAnnounce(`Loaded ${category} sample headline. Ready to analyze.`);
  };

  const handleClearInput = () => {
    setHasInteracted(false);
    setHasBlurred(false);
    if (apiError) {
      onDismissApiError();
    }
    onHeadlineChange('');
    onAnnounce('Headline cleared.');
    textareaRef.current?.focus();
  };

  const triggerSubmit = async () => {
    setHasInteracted(true);
    setHasBlurred(true);
    if (!isValidLength || isAnalyzing) {
      textareaRef.current?.focus();
      return;
    }
    await onSubmitHeadline(trimmed);
  };

  const handleFormSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void triggerSubmit();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key === 'Enter' &&
      (event.metaKey || event.ctrlKey) &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      void triggerSubmit();
    }
  };

  return (
    <section
      aria-labelledby="analyzer-heading"
      className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/70"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-4 dark:border-zinc-800">
        <div>
          <h2
            id="analyzer-heading"
            className="font-serif text-lg font-bold text-stone-900 dark:text-zinc-50"
          >
            Headline Classification
          </h2>
          <p className="mt-0.5 text-sm text-stone-600 dark:text-zinc-400">
            Paste a news headline or choose a beat sample below to inspect
            category probabilities.
          </p>
        </div>
      </div>

      {/* Quick-try sample headline chips */}
      <div className="mt-4">
        <p className="text-xs font-semibold uppercase tracking-wider text-stone-600 dark:text-zinc-400">
          Quick-try samples
        </p>
        <div
          role="group"
          aria-label="Sample headlines by category"
          className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2"
        >
          {SAMPLE_HEADLINES.map((sample) => {
            const isActive = headline.trim() === sample.headline;
            return (
              <button
                key={sample.category}
                type="button"
                onClick={() =>
                  handleSampleSelect(sample.category, sample.headline)
                }
                disabled={isAnalyzing}
                aria-pressed={isActive}
                className={`group flex min-h-[44px] items-start gap-2.5 rounded-lg border px-3 py-2 text-start text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:opacity-60 dark:focus-visible:outline-blue-400 ${
                  isActive
                    ? 'border-stone-800 bg-stone-100/90 text-stone-950 dark:border-zinc-400 dark:bg-zinc-800 dark:text-zinc-50'
                    : 'border-stone-200 bg-stone-50/70 text-stone-700 hover:border-stone-300 hover:bg-stone-100 dark:border-zinc-800 dark:bg-zinc-950/50 dark:text-zinc-300 dark:hover:border-zinc-700 dark:hover:bg-zinc-800/80'
                }`}
              >
                <span className="mt-0.5 inline-flex shrink-0 items-center gap-1 rounded bg-white px-1.5 py-0.5 font-semibold text-stone-800 ring-1 ring-stone-200 dark:bg-zinc-900 dark:text-zinc-200 dark:ring-zinc-700">
                  <CategoryIcon category={sample.category} className="h-3 w-3" />
                  <span>{sample.category}</span>
                </span>
                <span className="line-clamp-2 leading-relaxed">
                  {sample.headline}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Classification Form */}
      <form onSubmit={handleFormSubmit} noValidate className="mt-5">
        <div className="flex flex-col gap-1.5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <label
              htmlFor={inputId}
              className="text-sm font-semibold text-stone-900 dark:text-zinc-100"
            >
              News headline
            </label>
            <div className="flex items-center gap-3">
              {headline.length > 0 && !isAnalyzing && (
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
                  isTooLong
                    ? 'font-semibold text-rose-700 dark:text-rose-400'
                    : isValidLength
                      ? 'text-emerald-700 dark:text-emerald-400'
                      : 'text-stone-600 dark:text-zinc-400'
                }`}
              >
                {charCount} / {MAX_HEADLINE_CHARS} chars
              </span>
            </div>
          </div>

          <p
            id={constraintsId}
            className="text-xs text-stone-600 dark:text-zinc-400"
          >
            Enter {MIN_HEADLINE_CHARS}–{MAX_HEADLINE_CHARS} characters. Press{' '}
            <kbd className="rounded border border-stone-300 bg-stone-100 px-1 py-0.5 font-mono text-[11px] text-stone-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
              Ctrl
            </kbd>{' '}
            +{' '}
            <kbd className="rounded border border-stone-300 bg-stone-100 px-1 py-0.5 font-mono text-[11px] text-stone-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
              Enter
            </kbd>{' '}
            to analyze.
          </p>

          <textarea
            ref={textareaRef}
            id={inputId}
            name="headline"
            rows={3}
            required
            aria-invalid={validationMessage ? 'true' : 'false'}
            aria-describedby={describedBy}
            value={headline}
            onChange={(e) => handleChange(e.target.value)}
            onBlur={handleBlur}
            onKeyDown={handleKeyDown}
            placeholder="e.g., European Central Bank Holds Benchmark Rates Steady as Inflation Moderates"
            className={`mt-1 block min-h-[108px] w-full resize-y rounded-lg border bg-white px-3.5 py-2.5 text-base leading-relaxed text-stone-900 placeholder:text-stone-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder:text-zinc-500 dark:focus-visible:outline-blue-400 ${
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

        <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <button
            type="submit"
            disabled={isAnalyzing || !isValidLength}
            className="inline-flex min-h-[48px] items-center justify-center gap-2 rounded-lg bg-stone-900 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-stone-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:bg-stone-300 disabled:text-stone-600 dark:bg-zinc-100 dark:text-zinc-950 dark:hover:bg-white dark:focus-visible:outline-blue-400 dark:disabled:bg-zinc-800 dark:disabled:text-zinc-500"
          >
            {isAnalyzing ? (
              <>
                <Loader2
                  className="spinner-icon h-4 w-4 shrink-0"
                  aria-hidden="true"
                />
                <span>Analyzing...</span>
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Analyze Headline</span>
              </>
            )}
          </button>

          {!isValidLength && !validationMessage && !isAnalyzing && (
            <p className="text-xs text-stone-600 dark:text-zinc-400">
              Enter at least {MIN_HEADLINE_CHARS} characters to enable analysis.
            </p>
          )}

          {isAnalyzing && isSlowRequest && (
            <p className="text-xs text-amber-800 dark:text-amber-300">
              Model server may be waking from a free-tier cold start (~45s)...
            </p>
          )}
        </div>

        {/* Backend / Network / Rate-limit Error Banner */}
        {apiError && (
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
                  {apiError.kind === 'rate_limit'
                    ? 'Rate limit reached (HTTP 429)'
                    : apiError.kind === 'validation'
                      ? 'Validation failed (HTTP 422)'
                      : apiError.kind === 'service_unavailable'
                        ? 'Model temporarily unavailable (HTTP 503)'
                        : apiError.kind === 'cold_start_timeout' ||
                            apiError.kind === 'network'
                          ? 'Model server unreachable or waking up'
                          : 'Classification request failed'}
                </p>
                <p className="mt-0.5 text-xs leading-relaxed opacity-90">
                  {apiError.message}
                </p>
              </div>
            </div>

            {apiError.kind !== 'validation' && isValidLength && (
              <button
                type="button"
                onClick={() => void triggerSubmit()}
                disabled={isAnalyzing}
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
  );
}
