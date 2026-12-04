import {
  MAX_HISTORY_ITEMS,
  NEWS_CATEGORIES,
  type NewsCategory,
  type PredictionHistoryItem,
  type ThemeMode,
} from '../types/news.ts';

export const THEME_STORAGE_KEY = 'agnews_theme';
export const HISTORY_STORAGE_KEY = 'agnews_prediction_history_v1';

function isNewsCategory(value: unknown): value is NewsCategory {
  return (
    typeof value === 'string' &&
    (NEWS_CATEGORIES as readonly string[]).includes(value)
  );
}

function isValidHistoryItem(value: unknown): value is PredictionHistoryItem {
  if (!value || typeof value !== 'object') return false;
  const item = value as Record<string, unknown>;

  if (
    typeof item.id !== 'string' ||
    typeof item.headline !== 'string' ||
    !isNewsCategory(item.predicted_category) ||
    typeof item.confidence !== 'number' ||
    !Number.isFinite(item.confidence) ||
    typeof item.model_version !== 'string' ||
    typeof item.timestamp !== 'string' ||
    !item.probabilities ||
    typeof item.probabilities !== 'object'
  ) {
    return false;
  }

  const probs = item.probabilities as Record<string, unknown>;
  for (const category of NEWS_CATEGORIES) {
    const prob = probs[category];
    if (typeof prob !== 'number' || !Number.isFinite(prob)) {
      return false;
    }
  }

  return true;
}

export function getStoredTheme(): ThemeMode {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    return stored === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export function applyTheme(theme: ThemeMode): void {
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) {
    meta.setAttribute('content', theme);
  }
  document.documentElement.classList.toggle('dark', theme === 'dark');

  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Ignore storage errors when browser privacy settings block localStorage
  }
}

export function loadPredictionHistory(): PredictionHistoryItem[] {
  try {
    const raw = window.localStorage.getItem(HISTORY_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isValidHistoryItem).slice(0, MAX_HISTORY_ITEMS);
  } catch {
    return [];
  }
}

export function savePredictionHistory(items: PredictionHistoryItem[]): void {
  try {
    window.localStorage.setItem(
      HISTORY_STORAGE_KEY,
      JSON.stringify(items.slice(0, MAX_HISTORY_ITEMS)),
    );
  } catch {
    // Ignore quota or privacy storage failures cleanly
  }
}

export function clearPredictionHistory(): void {
  try {
    window.localStorage.removeItem(HISTORY_STORAGE_KEY);
  } catch {
    // Ignore storage errors cleanly
  }
}
