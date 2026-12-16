// k6 and a private copy of the gateway's HAProxy share the temporary pod's loopback.
import http from 'k6/http';
import { check } from 'k6';
import { Counter } from 'k6/metrics';

const target = 'http://127.0.0.1:8081/operations';
const replicas = Number(__ENV.REPLICAS || 3);
if (![2, 3].includes(replicas)) throw new Error('Expected 2 or 3 replicas');
if (!__ENV.TEST_SESSION) throw new Error('Missing temporary viewer session');
const seconds = 60;
const rate = 60;
const counts = {};
const thresholds = {
  checks: ['rate==1'],
  http_req_failed: ['rate==0'],
  http_req_duration: ['p(95)<=1000'],
  dropped_iterations: ['count==0'],
  http_reqs: [`count>=${seconds * rate - 1}`],
};
for (let i = 0; i < replicas; i++) {
  const metric = `operations_${i}`;
  counts[`operations-${i}`] = new Counter(metric);
  // Detect traffic going to just one backend even with 100% HTTP success.
  const share = seconds * rate / replicas;
  thresholds[metric] = [`count>=${share * 0.9}`, `count<=${share * 1.1}`];
}

export const options = {
  scenarios: {
    read_operations: {
      executor: 'constant-arrival-rate', rate, timeUnit: '1s', duration: `${seconds}s`,
      preAllocatedVUs: 72, maxVUs: 72, gracefulStop: '5s',
    },
  },
  thresholds,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
  maxRedirects: 0,
};

export default function () {
  const response = http.get(target, { timeout: '4s', cookies: { '__Host-kopilka': __ENV.TEST_SESSION } });
  const pod = response.headers['X-Pod'];
  let validBody = false;
  try {
    validBody = Array.isArray(response.json('operations'));
  } catch (_) {
    // Invalid JSON counts as an unsuccessful request.
  }
  const ok = check(response, {
    'HTTP 200': r => r.status === 200,
    'operations list from PostgreSQL': r => validBody && r.headers['X-Data-Source'] === 'database',
    'HAProxy backend matches the responding pod': r =>
      Object.prototype.hasOwnProperty.call(counts, pod) && r.headers['X-Backend'] === pod,
  });
  if (ok) counts[pod].add(1);
}

export function handleSummary(data) {
  const metrics = data.metrics;
  const perPod = {};
  for (let i = 0; i < replicas; i++) {
    perPod[`operations-${i}`] = metrics[`operations_${i}`]?.values.count || 0;
  }
  const failed = [];
  for (const [name, conditions] of Object.entries(thresholds)) {
    for (const condition of conditions) {
      if (!metrics[name]?.thresholds?.[condition]?.ok) failed.push(`${name}: ${condition}`);
    }
  }
  const result = {
    finished_utc: new Date().toISOString(), target, method: 'GET', duration_s: seconds,
    scope: 'private HAProxy, operations pods and PostgreSQL', replicas,
    target_rps: rate, requests: metrics.http_reqs.values.count, rps: metrics.http_reqs.values.rate,
    http_errors: metrics.http_req_failed.values.passes,
    dropped_iterations: metrics.dropped_iterations?.values.count || 0,
    failed_checks: metrics.checks.values.fails,
    latency_ms: metrics.http_req_duration.values,
    verified_requests_by_pod: perPod, failed_thresholds: failed,
  };
  return { stdout: JSON.stringify(result, null, 2) + '\n' };
}
