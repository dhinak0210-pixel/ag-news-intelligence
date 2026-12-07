# AG News Intelligence Platform — Frontend

React `19` + TypeScript + Tailwind CSS `v4` + Vite single-page application for live AG News classification, async batch queueing, and service observability.

## Local Development

```bash
npm ci
npm run dev
```

Vite serves the UI at `http://localhost:5173` and proxies `/api/*` requests to `http://127.0.0.1:8000` (configured in `vite.config.ts`).

## Quality Checks & Production Build

```bash
npm run lint
npm run build
```

## Features

- **Single Headline Desk**: Real-time classification across `World`, `Sports`, `Business`, and `Sci/Tech` with confidence probabilities, keyboard shortcut (`Ctrl/Cmd + Enter`), dark/light mode, and `localStorage` prediction history.
- **Batch Queue**: Multi-headline async submission (`POST /api/batch`), optional idempotent `job_id`, live status polling (`GET /api/batch/{job_id}`), category distribution summary, and JSON export.
- **Observability**: Live request volume, error-rate and latency SLO status, prediction category skew visibility, and queue/DLQ depth (`GET /api/metrics`).
