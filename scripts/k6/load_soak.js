import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://host.docker.internal:8000';

// Configurable soak duration (override via `-e DURATION=15m` for long-duration soak runs)
export const options = {
  vus: 8,
  duration: __ENV.DURATION || '45s',
  thresholds: {
    http_req_duration: ['p(95)<300'],
    http_req_failed: ['rate<0.01'],
  },
};

export default function () {
  const pred = http.post(
    `${BASE_URL}/api/predict`,
    JSON.stringify({
      headline: 'Central banks coordinate digital currency settlement pilot across markets',
    }),
    { headers: { 'Content-Type': 'application/json' } },
  );
  check(pred, { 'soak predict 200': (r) => r.status === 200 });

  if (__ITER % 10 === 0) {
    const batch = http.post(
      `${BASE_URL}/api/batch`,
      JSON.stringify({
        headlines: [
          'European parliament approves landmark artificial intelligence safety accord',
          'Australian cricket team clinches test series victory in Melbourne',
        ],
      }),
      { headers: { 'Content-Type': 'application/json' } },
    );
    check(batch, {
      'batch accepted': (r) => r.status === 200 || r.status === 202,
      'batch job_id present': (r) => Boolean(r.json('job_id')),
    });
  }

  sleep(0.2);
}
