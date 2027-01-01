import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8000';

export const options = {
  vus: Number(__ENV.VUS || 5),
  duration: __ENV.DURATION || '30s',
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<500'],
  },
};

export default function () {
  const home = http.get(`${BASE_URL}/`);
  check(home, {
    'home 200': (r) => r.status === 200,
    'has csp header': (r) => Boolean(r.headers['Content-Security-Policy']),
    'has request id': (r) => Boolean(r.headers['X-Request-Id']),
  });

  const login = http.get(`${BASE_URL}/accounts/login/`);
  check(login, { 'login 200': (r) => r.status === 200 });

  const health = http.get(`${BASE_URL}/health/ready/`);
  check(health, { 'health 200 or 503': (r) => r.status === 200 || r.status === 503 });

  sleep(1);
}
