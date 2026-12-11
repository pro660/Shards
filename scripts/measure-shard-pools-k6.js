import http from 'k6/http';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';

const origin = (__ENV.ORDER_API_ORIGIN ?? 'http://127.0.0.1:18080').replace(/\/$/, '');
const rates = (__ENV.RATES ?? '100,200,300,400,500').split(',').map(Number);
const seconds = Number(__ENV.STAGE_SECONDS ?? 30);
const round = Number(__ENV.ROUND ?? 0);
const targets = {
    a: { user: 1, bucket: 3, rows: 40000, share: 0.25, vus: 64 },
    b: { user: 5, bucket: 13, rows: 40000, share: 0.25, vus: 64 },
    c: { user: 3, bucket: 5, rows: 5000000, share: 0.5, vus: 128 },
};
if (rates.some((rate, index) => !Number.isInteger(rate) || rate < 4 || rate % 4 ||
    (index > 0 && rate <= rates[index - 1])) || !Number.isInteger(seconds) || seconds < 10 ||
    !Number.isInteger(round) || round < 0 || !__ENV.REPORT_PATH) {
    throw new Error('Use increasing rates divisible by 4, at least 10 seconds, and REPORT_PATH.');
}

const scenarios = {};
const thresholds = {};
const measurements = {};
const stages = [];
const graceSeconds = 6;
const warmupSeconds = 20;
const startedAt = new Trend('first_iteration_utc_ms');

function addScenario(name, shard, rate, duration, offset) {
    scenarios[name] = {
        executor: 'constant-arrival-rate', rate: rate * targets[shard].share,
        timeUnit: '1s', duration: `${duration}s`, startTime: `${offset}s`,
        gracefulStop: `${graceSeconds}s`, preAllocatedVUs: targets[shard].vus,
        env: { BENCHMARK_SHARD: shard, BENCHMARK_RATE: String(rate) },
    };
}

for (const shard of Object.keys(targets)) {
    addScenario(`warm_${shard}`, shard, rates[0], warmupSeconds, 0);
}

for (const [index, rate] of rates.entries()) {
    const combinedLatency = new Trend(`r${rate}_success_latency`, true);
    const startOffset = warmupSeconds + graceSeconds + 1 + index * (seconds + graceSeconds + 1);
    const names = {};
    for (const shard of Object.keys(targets)) {
        const name = `r${rate}_${shard}`;
        addScenario(name, shard, rate, seconds, startOffset);
        names[shard] = name;
        measurements[name] = {
            started: new Counter(`${name}_started`),
            succeeded: new Counter(`${name}_succeeded`),
            transport: new Counter(`${name}_transport_errors`),
            status503: new Counter(`${name}_status_503`),
            other: new Counter(`${name}_other_status`),
            latency: new Trend(`${name}_latency`, true),
            combinedLatency,
        };
        thresholds[`dropped_iterations{scenario:${name}}`] = ['count>=0'];
        thresholds[`first_iteration_utc_ms{scenario:${name}}`] = ['min>0'];
    }
    stages.push({ rate, names, combinedLatency: `r${rate}_success_latency` });
}

export const options = {
    scenarios, thresholds, discardResponseBodies: true,
    systemTags: ['status', 'method', 'name', 'scenario', 'expected_response', 'error', 'error_code'],
    summaryTrendStats: ['min', 'avg', 'p(95)'],
};

function requestOrder(shard, row, responseType = 'none') {
    const { user } = targets[shard];
    const id = `d3b6000${user}-0000-4000-8000-${row.toString(16).padStart(12, '0')}`;
    const response = http.get(`${origin}/orders/${id}?userId=${user}`, {
        timeout: '5s', responseType, tags: { name: 'GET /orders/:orderId' },
    });
    return { response, id };
}

function verifyOrders() {
    for (const [shard, { user, bucket, rows }] of Object.entries(targets)) {
        for (const row of [1, 12345, Math.floor(rows / 2), rows]) {
            const { response, id } = requestOrder(shard, row, 'text');
            if (response.status !== 200) throw new Error(`Cannot read benchmark order on ${shard}.`);
            const order = response.json();
            if (order.orderId !== id || order.userId !== user || order.bucketId !== bucket ||
                order.amount !== 1000 + row % 50000) {
                throw new Error(`Unexpected benchmark order on ${shard}.`);
            }
        }
    }
}

export function setup() { verifyOrders(); }
export function teardown() { verifyOrders(); }

export default function () {
    const shard = __ENV.BENCHMARK_SHARD;
    const rate = Number(__ENV.BENCHMARK_RATE);
    const stats = measurements[exec.scenario.name];
    const sequence = exec.scenario.iterationInTest;
    // 한 쌍을 이루는 로컬·원격 회차에 같은 주문 UUID 순서를 적용한다.
    const offset = round * 124777 + rate * 1009 + (stats ? 0 : 27777);
    const row = 1 + ((sequence * 104729 + offset) % targets[shard].rows);
    if (stats) {
        if (sequence === 0) startedAt.add(exec.scenario.startTime);
        stats.started.add(1);
    }
    const begin = Date.now();
    const { response } = requestOrder(shard, row);
    if (!stats) return;

    if (response.status === 200) {
        const duration = Date.now() - begin;
        stats.succeeded.add(1);
        stats.latency.add(duration);
        stats.combinedLatency.add(duration);
    } else if (response.status === 0) {
        stats.transport.add(1);
    } else if (response.status === 503) {
        stats.status503.add(1);
    } else {
        stats.other.add(1);
    }
}

export function handleSummary({ metrics }) {
    const count = (name) => metrics[name]?.values.count ?? 0;
    const reports = stages.map(({ rate, names, combinedLatency }) => {
        const groups = {};
        for (const [shard, name] of Object.entries(names)) {
            const started = count(`${name}_started`);
            const succeeded = count(`${name}_succeeded`);
            const dropped = count(`dropped_iterations{scenario:${name}}`);
            const transportErrors = count(`${name}_transport_errors`);
            const status503 = count(`${name}_status_503`);
            const otherStatus = count(`${name}_other_status`);
            groups[shard] = {
                targetRps: rate * targets[shard].share,
                windowStartUtcMs: metrics[`first_iteration_utc_ms{scenario:${name}}`]?.values.min ?? null,
                started, succeeded, dropped, transportErrors, status503, otherStatus,
                uncompleted: started - succeeded - transportErrors - status503 - otherStatus,
                p95Ms: metrics[`${name}_latency`]?.values['p(95)'] ?? null,
                successPercent: started + dropped > 0 ? 100 * succeeded / (started + dropped) : 0,
            };
        }
        const shards = Object.values(groups);
        return {
            rate, groups, p95Ms: metrics[combinedLatency]?.values['p(95)'] ?? null,
            successRps: shards.reduce((sum, shard) => sum + shard.succeeded, 0) / seconds,
            dropped: shards.reduce((sum, shard) => sum + shard.dropped, 0),
            passed: shards.every(({ started, targetRps, dropped, p95Ms, successPercent }) =>
                Math.abs(started - seconds * targetRps) <= 2 && dropped === 0 &&
                p95Ms !== null && p95Ms <= 50 && successPercent >= 99),
        };
    });
    return {
        stdout: `${reports.map(({ rate, successRps, p95Ms, dropped, passed }) =>
            JSON.stringify({ rate, successRps, p95Ms, dropped, passed })).join('\n')}\n`,
        [__ENV.REPORT_PATH]: `${JSON.stringify({ seconds, round, warmupSeconds, targets, reports }, null, 2)}\n`,
    };
}
