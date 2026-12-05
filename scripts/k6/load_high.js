import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://host.docker.internal:8000';

export const options = {
  stages: [
    { duration: '10s', target: 15 },
    { duration: '20s', target: 30 },
    { duration: '10s', target: 0 },
  ],
  thresholds: {
    http_req_duration: ['p(95)<300'],
    http_req_failed: ['rate<0.01'],
  },
};

export default function () {
  const payload = JSON.stringify({
    headline: 'Global semiconductor makers expand chip fabrication capacity across Asia',
  });
  const res = http.post(`${BASE_URL}/api/predict`, payload, {
    headers: { 'Content-Type': 'application/json' },
  });
  check(res, {
    'predict 200': (r) => r.status === 200,
    'latency < 300ms': (r) => r.timings.duration < 300,
  });
  sleep(0.1);
}
