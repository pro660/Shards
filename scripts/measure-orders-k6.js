import crypto from 'k6/crypto';
import exec from 'k6/execution';
import http from 'k6/http';
import { Counter, Gauge, Trend } from 'k6/metrics';

const phase = __ENV.PHASE;
if (phase !== 'before' && phase !== 'after') {
    throw new Error('Set PHASE to before or after.');
}

const origin = __ENV.ORDER_API_ORIGIN || 'http://127.0.0.1:8080';
if (!/^http:\/\/(127\.0\.0\.1|localhost):[1-9][0-9]{0,4}$/.test(origin)) {
    throw new Error('Use a local order API origin, such as http://127.0.0.1:8080.');
}

function integerSetting(name, fallback, min, max) {
    const value = Number(__ENV[name] ?? fallback);
    if (!Number.isInteger(value) || value < min || value > max) {
        throw new Error(`${name} must be an integer from ${min} to ${max}.`);
    }
    return value;
}

const rates = (__ENV.RATES ?? '100,150,200,250,300,400,500').split(',').map(Number);
if (rates.length > 12 || rates.some((rate, i) =>
    !Number.isInteger(rate) || rate < 2 || rate > 1000 || rate % 2 || (i > 0 && rate <= rates[i - 1]))) {
    throw new Error('RATES must contain up to 12 increasing even request rates from 2 to 1000.');
}

// 두 사용자에게 같은 요청률을 적용하고, 같은 사용자와 데이터를 이동 전후에 사용합니다.
const users = [{ userId: 1, bucketId: 3 }, { userId: 3, bucketId: 5 }];
const config = {
    origin,
    users,
    rates,
    stageSeconds: integerSetting('STAGE_SECONDS', 15, 2, 120),
    repetitions: integerSetting('REPETITIONS', 3, 1, 5),
    vusPerUser: integerSetting('VUS_PER_USER', 32, 1, 128),
    warmupSeconds: 5,
    warmupRate: Math.min(rates[0], 100),
    graceSeconds: 6,
    requestTimeout: '5s',
    p95LimitMs: 50,
    minSuccessPercent: 99,
};

const scenarios = {};
const measurements = {};
const thresholds = {};
const rounds = [];
const workloadVerified = new Gauge('order_capacity_workload_verified');

function addScenario(name, userId, totalRate, offset, seconds) {
    scenarios[name] = {
        executor: 'constant-arrival-rate',
        rate: totalRate / users.length,
        timeUnit: '1s',
        startTime: `${offset}s`,
        duration: `${seconds}s`,
        gracefulStop: `${config.graceSeconds}s`,
        preAllocatedVUs: config.vusPerUser,
        env: { BENCH_USER_ID: String(userId) },
    };
}

// 두 시나리오를 같은 시각에 시작합니다. 예열은 본측정 지표에 넣지 않습니다.
for (const { userId } of users) {
    addScenario(`warmup_u${userId}`, userId, config.warmupRate, 0, config.warmupSeconds);
}

let nextStart = config.warmupSeconds + config.graceSeconds + 1;
for (const rate of rates) {
    for (let repetition = 1; repetition <= config.repetitions; repetition++) {
        const combinedLatency = `r${rate}_n${repetition}_latency`;
        const roundTrend = new Trend(combinedLatency, true);
        const names = users.map(({ userId }) => {
            const name = `r${rate}_n${repetition}_u${userId}`;
            addScenario(name, userId, rate, nextStart, config.stageSeconds);
            measurements[name] = {
                completed: new Counter(`${name}_completed`),
                successful: new Counter(`${name}_successful`),
                latency: new Trend(`${name}_latency`, true),
                roundTrend,
                transportErrors: new Counter(`${name}_transport_errors`),
                unavailable: new Counter(`${name}_http_503`),
                startTime: new Gauge(`${name}_start_time`),
            };
            // 시나리오별 미전송 건수를 요약에 포함시킵니다. 성능 통과 여부는 아래에서 판정합니다.
            thresholds[`dropped_iterations{scenario:${name}}`] = ['count>=0'];
            return name;
        });
        rounds.push({ rate, repetition, names, combinedLatency });
        nextStart += config.stageSeconds + config.graceSeconds + 1;
    }
}

export const options = {
    scenarios,
    thresholds,
    discardResponseBodies: true,
    summaryTrendStats: ['avg', 'p(50)', 'p(95)'],
    maxRedirects: 0,
};

function orderUrl(userId) {
    return `${origin}/orders?userId=${userId}`;
}

function readWorkload() {
    const orders = users.map(({ userId, bucketId }) => {
        const response = http.get(orderUrl(userId), { responseType: 'text', timeout: config.requestTimeout });
        if (response.status !== 200) {
            throw new Error(`Order check failed for user ${userId} (HTTP ${response.status}).`);
        }

        // 빈 목록으로 부하를 재지 않도록 검사하고, 비교를 위해 주문 내용의 해시만 남깁니다.
        const rows = response.json();
        if (!Array.isArray(rows) || rows.length === 0 || rows.some(row =>
            row?.userId !== userId || row.bucketId !== bucketId || typeof row.orderId !== 'string')) {
            throw new Error(`Seed orders for user ${userId} in bucket ${bucketId}.`);
        }
        return { userId, count: rows.length, sha256: crypto.sha256(response.body, 'hex') };
    });

    const readToken = __ENV.SHARDS_BENCH_READ_TOKEN;
    if (!readToken) {
        return { orders, buckets: null };
    }

    const request = { headers: { Authorization: `Bearer ${readToken}` }, timeout: config.requestTimeout };
    const topology = http.get(`${origin}/admin/migrations/topology`, { ...request, responseType: 'text' });
    const unfinished = http.get(`${origin}/admin/migrations/unfinished`, request);
    if (topology.status !== 200 || unfinished.status !== 204) {
        throw new Error(`Check the read token and finish pending migrations (HTTP ${topology.status}/${unfinished.status}).`);
    }

    const { buckets, shards } = topology.json();
    const mappings = users.map(({ userId, bucketId }) => {
        const bucket = buckets.find(value => value.bucketId === bucketId);
        const shard = shards.find(value => value.shardId === bucket?.shardId);
        const expectedOwner = phase === 'after' && userId === 3 ? 'shardC' : 'shardA';
        if (bucket?.state !== 'NORMAL' || shard?.status !== 'ACTIVE' || shard.connectionKey !== expectedOwner) {
            throw new Error(`Bucket ${bucketId} must be NORMAL on active ${expectedOwner} for ${phase}.`);
        }
        return { bucketId, owner: shard.connectionKey, version: bucket.version };
    });
    return { orders, buckets: mappings };
}

export function setup() {
    const snapshot = readWorkload();
    if (!snapshot.buckets) {
        console.warn('Confirm bucket owners in the dashboard; no read token was provided.');
    }
    return snapshot;
}

export default function () {
    const stats = measurements[exec.scenario.name];
    if (stats && exec.scenario.iterationInTest === 0) {
        stats.startTime.add(exec.scenario.startTime);
    }

    // GET 요청 시작부터 응답을 끝까지 받기까지 잽니다.
    const started = Date.now();
    const response = http.get(orderUrl(__ENV.BENCH_USER_ID), { timeout: config.requestTimeout });
    const elapsed = Date.now() - started;
    if (!stats) return;

    stats.completed.add(1);
    stats.successful.add(response.status === 200 ? 1 : 0);
    if (response.status === 200) {
        stats.latency.add(elapsed);
        stats.roundTrend.add(elapsed);
    } else if (response.status === 0) {
        stats.transportErrors.add(1);
    } else if (response.status === 503) {
        stats.unavailable.add(1);
    }
}

function workloadSignature(snapshot) {
    // k6가 setup 데이터를 전달할 때 객체 키 순서를 바꿀 수 있습니다.
    return JSON.stringify([
        snapshot.orders.map(order => order.sha256),
        snapshot.buckets?.map(bucket => [bucket.owner, bucket.version]),
    ]);
}

export function teardown(before) {
    if (workloadSignature(readWorkload()) !== workloadSignature(before)) {
        throw new Error('Order data or bucket ownership changed during measurement. Repeat this phase.');
    }
    workloadVerified.add(1);
}

function summarizeRound(round, metrics) {
    const targetRequests = round.rate / users.length * config.stageSeconds;
    const results = round.names.map((name, i) => {
        const completed = metrics[`${name}_completed`]?.values.count ?? 0;
        const successful = metrics[`${name}_successful`]?.values.count ?? 0;
        const dropped = metrics[`dropped_iterations{scenario:${name}}`]?.values.count ?? 0;
        const latency = metrics[`${name}_latency`]?.values;
        const p95Ms = latency?.['p(95)'] ?? null;
        const transportErrors = metrics[`${name}_transport_errors`]?.values.count ?? 0;
        const unavailable = metrics[`${name}_http_503`]?.values.count ?? 0;
        const started = metrics[`${name}_start_time`]?.values.value;
        // k6가 종료 경계에서 추가로 예약한 요청도 분모에 넣습니다.
        const scheduled = Math.max(targetRequests, completed + dropped);
        const successPercent = successful / scheduled * 100;
        return {
            userId: users[i].userId,
            startedAtUtc: started ? new Date(started).toISOString() : null,
            targetRequests,
            scheduled,
            completed,
            successful,
            dropped,
            otherUncompleted: scheduled - completed - dropped,
            transportErrors,
            unavailable,
            otherHttpErrors: completed - successful - transportErrors - unavailable,
            averageMs: latency?.avg ?? null,
            p50Ms: latency?.['p(50)'] ?? null,
            p95Ms,
            successPercent,
            passed: p95Ms !== null && p95Ms <= config.p95LimitMs
                && successful * 100 >= scheduled * config.minSuccessPercent,
        };
    });
    const latency = metrics[round.combinedLatency]?.values;
    return {
        rate: round.rate,
        repetition: round.repetition,
        users: results,
        averageMs: latency?.avg ?? null,
        p50Ms: latency?.['p(50)'] ?? null,
        p95Ms: latency?.['p(95)'] ?? null,
        completedRps: results.reduce((total, user) => total + user.completed, 0) / config.stageSeconds,
        successfulRps: results.reduce((total, user) => total + user.successful, 0) / config.stageSeconds,
        passed: results.every(user => user.passed),
    };
}

export function handleSummary(data) {
    if (!data.metrics || !data.state) {
        return { stdout: 'Run k6 with --new-machine-readable-summary=false to save a capacity report.\n' };
    }
    const results = rounds.map(round => summarizeRound(round, data.metrics));
    const durationMs = data.state.testRunDurationMs;
    const lastWindowEndMs = (nextStart - config.graceSeconds - 1) * 1000;
    const complete = data.metrics.order_capacity_workload_verified?.values.value === 1
        && durationMs >= lastWindowEndMs;
    const path = __ENV.REPORT_PATH || `.local/measurements/k6-capacity-${phase}-${Date.now()}.json`;
    const report = { schemaVersion: 1, phase, config, complete, snapshot: data.setup_data, rounds: results };
    const status = complete ? 'complete' : 'incomplete; do not compare';
    return {
        stdout: `\n${phase} ${status}: ${path}\n`,
        [path]: JSON.stringify(report, null, 2) + '\n',
    };
}
