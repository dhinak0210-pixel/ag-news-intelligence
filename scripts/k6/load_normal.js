import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://host.docker.internal:8000';
const HEADLINES = [
  'United Nations Security Council meets for emergency peace talks in Geneva',
  'Manchester United wins Premier League clash after late penalty goal',
  'Federal Reserve holds interest rates steady amid Wall Street earnings report',
  'NASA launches deep space telescope with next generation quantum sensor',
];

export const options = {
  vus: 5,
  duration: '20s',
  thresholds: {
    http_req_duration: ['p(95)<300'],
    http_req_failed: ['rate<0.01'],
  },
};

export default function () {
  const healthRes = http.get(`${BASE_URL}/api/health`);
  check(healthRes, {
    'health status 200': (r) => r.status === 200,
    'model loaded true': (r) => r.json('model_loaded') === true,
  });

  const headline = HEADLINES[Math.floor(Math.random() * HEADLINES.length)];
  const predRes = http.post(
    `${BASE_URL}/api/predict`,
    JSON.stringify({ headline }),
    { headers: { 'Content-Type': 'application/json' } },
  );
  check(predRes, {
    'predict status 200': (r) => r.status === 200,
    'valid category': (r) =>
      ['World', 'Sports', 'Business', 'Sci/Tech'].includes(r.json('predicted_category')),
  });

  sleep(0.2);
}
