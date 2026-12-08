export const scenarios = [
  { id: 'ab-only', name: 'A + B only' },
  { id: 'local-c', name: 'Local C' },
  { id: 'remote-c', name: 'Remote C' },
] as const;

type Scenario = typeof scenarios[number]['id'];
type Metrics = { requests: number; successful: number; mean: number | null; p95: number | null };

export type PerformanceRun = {
  scenario: Scenario;
  measuredAt: string;
  workload: string;
  total: Metrics;
  byUser: Partial<Record<string, Metrics>>;
  successfulRate: number;
};

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function nonNegative(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0;
}

function readMetrics(value: unknown): Metrics {
  if (!object(value) || !nonNegative(value.requests) || !Number.isSafeInteger(value.requests)
      || !object(value.statuses) || !object(value.successful_latency_ms)) {
    throw new Error('Invalid request statistics');
  }

  const successful = value.statuses['200'] ?? 0;
  const { mean = null, p95 } = value.successful_latency_ms;
  if (!nonNegative(successful) || !Number.isSafeInteger(successful) || successful > value.requests
      || (mean !== null && !nonNegative(mean)) || (p95 !== null && !nonNegative(p95))) {
    throw new Error('Invalid latency statistics');
  }
  return { requests: value.requests, successful, mean, p95 };
}

export function readPerformanceRun(value: unknown): PerformanceRun | null {
  if (!object(value) || typeof value.label !== 'string') throw new Error('Missing measurement label');
  if (scenarios.some(({ id }) => value.label === id + '-warmup')) return null;

  const scenario = scenarios.find(({ id }) => value.label === id)?.id;
  if (!scenario || typeof value.measured_at !== 'string' || !object(value.by_user)
      || typeof value.seed !== 'number' || !Number.isInteger(value.seed)
      || !nonNegative(value.workers) || !Number.isInteger(value.workers) || value.workers === 0
      || !Array.isArray(value.users) || value.users.length === 0
      || !value.users.every(id => typeof id === 'number' && Number.isInteger(id) && id > 0)) {
    throw new Error('Invalid benchmark metadata');
  }

  const total = readMetrics(value);
  const byUser = Object.fromEntries(Object.entries(value.by_user).map(([id, stats]) => {
    if (!/^\d{1,19}$/.test(id)) throw new Error('Invalid user ID');
    return [id, readMetrics(stats)];
  }));
  const users = Object.values(byUser);
  if (total.requests === 0 || users.reduce((sum, stats) => sum + stats.requests, 0) !== total.requests
      || users.reduce((sum, stats) => sum + stats.successful, 0) !== total.successful) {
    throw new Error('Request totals do not match');
  }

  // Older reports provide only total throughput. The success share gives the corresponding rate.
  const successfulRate = value.successful_requests_per_second ?? (
    nonNegative(value.requests_per_second) ? value.requests_per_second * total.successful / total.requests : null
  );
  if (!nonNegative(successfulRate)) throw new Error('Invalid throughput');

  return {
    scenario,
    measuredAt: value.measured_at,
    workload: JSON.stringify([value.users, value.seed, value.workers, total.requests,
      value.scheduled_requests_per_second ?? null]),
    total,
    byUser,
    successfulRate,
  };
}

// Imported runs and the recorded demonstration data use the same format and validation.
export function parsePerformanceRun(json: string): PerformanceRun | null {
  return readPerformanceRun(JSON.parse(json));
}

function median(values: (number | null)[]): number | null {
  const sorted = values.filter(value => value !== null).sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  if (sorted.length === 0) return null;
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export function comparePerformance(runs: PerformanceRun[], user: string) {
  return scenarios.map(scenario => {
    const group = runs.filter(run => run.scenario === scenario.id);
    const rows = group.map(run => user ? run.byUser[user] : run.total).filter(row => row !== undefined);
    const requests = rows.reduce((sum, row) => sum + row.requests, 0);
    const successful = rows.reduce((sum, row) => sum + row.successful, 0);
    return {
      ...scenario, runs: group.length, requests, successful,
      mean: median(rows.map(row => row.mean)),
      p95: median(rows.map(row => row.p95)),
      failed: requests ? (requests - successful) / requests : null,
      successfulRate: median(group.map(run => run.successfulRate)),
    };
  });
}
