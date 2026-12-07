import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://host.docker.internal:8000';

export const options = {
  stages: [
    { duration: '5s', target: 5 },
    { duration: '10s', target: 50 },
    { duration: '10s', target: 50 },
    { duration: '5s', target: 5 },
  ],
  thresholds: {
    http_req_duration: ['p(95)<300'],
    http_req_failed: ['rate<0.01'],
  },
};

export default function () {
  const res = http.post(
    `${BASE_URL}/api/predict`,
    JSON.stringify({
      headline: 'Olympic sprinter breaks world record at championship finals in Sydney',
    }),
    { headers: { 'Content-Type': 'application/json' } },
  );
  check(res, { 'spike status 200': (r) => r.status === 200 });
  sleep(0.05);
}
