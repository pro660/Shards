import argparse
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median


PLACEMENTS = ('local', 'remote', 'remote', 'local')
SHARDS = ('a', 'b', 'c')
COUNTERS = ('started', 'succeeded', 'dropped', 'transportErrors', 'status503', 'otherStatus', 'uncompleted')


def load_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def load_pool_samples(path, limits):
    samples = {name: [] for name in limits}
    with path.open(encoding='utf-8', newline='') as file:
        for row in csv.DictReader(file):
            if int(row['poolMax']) != limits[row['pool']]:
                raise ValueError(f'Unexpected maximum in {path.name}: {row["pool"]}')
            timestamp = datetime.fromisoformat(row['utc'].replace('Z', '+00:00'))
            samples[row['pool']].append((timestamp, int(row['active']), int(row['pending'])))
    return samples


def stage_pools(samples, limits, begins, ends):
    results = {}
    for name, rows in samples.items():
        window = [(t, active, pending) for t, active, pending in rows if begins <= t < ends]
        if len(window) < 2:
            raise ValueError(f'{name} has insufficient samples in the k6 window beginning {begins}.')
        timestamps = [begins, *(sample[0] for sample in window), ends]
        results[name] = {
            'maximum': limits[name],
            'samples': len(window),
            'maxGapSeconds': max((b - a).total_seconds() for a, b in zip(timestamps, timestamps[1:])),
            'meanActive': mean(active for _, active, _ in window),
            'maxActive': max(active for _, active, _ in window),
            'atCapacitySamples': sum(active == limits[name] for _, active, _ in window),
            'waitingSamples': sum(pending > 0 for _, _, pending in window),
            'peakWaiting': max(pending for _, _, pending in window),
        }
    return results


def join_round(folder, label, metadata):
    load = load_json(folder / f'{label}.json')
    samples = load_pool_samples(folder / f'{label}-pools.csv', metadata['poolLimits'])
    if load['seconds'] != metadata['stageSeconds'] or [item['rate'] for item in load['reports']] != metadata['rates']:
        raise ValueError(f'Unexpected load settings in {label}.')
    for stage in load['reports']:
        shards = stage['groups']
        totals = {key: sum(shards[name][key] for name in SHARDS) for key in COUNTERS}
        if totals['dropped'] != stage['dropped'] or totals['succeeded'] / load['seconds'] != stage['successRps']:
            raise ValueError(f'Inconsistent request count in {label} at {stage["rate"]} RPS.')
        if any(group['targetRps'] != stage['rate'] * load['targets'][name]['share']
               for name, group in shards.items()):
            raise ValueError(f'Unexpected request mix in {label} at {stage["rate"]} RPS.')
        start_times = [datetime.fromtimestamp(group['windowStartUtcMs'] / 1000, timezone.utc)
                       for group in shards.values()]
        # 모든 샤드가 본측정 중인 공통 구간에서만 풀 표본을 읽는다.
        begins = max(start_times)
        ends = min(start_times) + timedelta(seconds=load['seconds'])
        stage['counts'] = totals
        stage['windowUtc'] = {'begin': begins.isoformat(), 'end': ends.isoformat()}
        stage['pools'] = stage_pools(samples, metadata['poolLimits'], begins, ends)
    return {'leg': label, 'orderSequence': load['round'], 'targets': load['targets'],
            'warmupSeconds': load['warmupSeconds'], 'stages': load['reports']}


def median_p95(values):
    observed = [value for value in values if value is not None]
    return median(observed) if observed else None


def summarize(stages, limits):
    totals = {key: sum(stage['counts'][key] for stage in stages) for key in COUNTERS}
    by_shard = {}
    for name in SHARDS:
        groups = [stage['groups'][name] for stage in stages]
        p95 = [group['p95Ms'] for group in groups if group['p95Ms'] is not None]
        by_shard[name] = {
            'medianP95Ms': median_p95(p95), 'maxP95Ms': max(p95, default=None),
            'minSuccessPercent': min(group['successPercent'] for group in groups),
        }
    pools = {}
    for name, maximum in limits.items():
        observations = [stage['pools'][name] for stage in stages]
        samples = sum(pool['samples'] for pool in observations)
        pools[name] = {
            'maximum': maximum,
            'maxActive': max(pool['maxActive'] for pool in observations),
            'peakWaiting': max(pool['peakWaiting'] for pool in observations),
            'waitingSamplesPercent': 100 * sum(pool['waitingSamples'] for pool in observations) / samples,
            'atCapacitySamplesPercent': 100 * sum(pool['atCapacitySamples'] for pool in observations) / samples,
        }
    return {
        'runs': len(stages), 'passed': sum(stage['passed'] for stage in stages), 'counts': totals,
        'medianSuccessRps': median(stage['successRps'] for stage in stages),
        'medianP95Ms': median_p95(stage['p95Ms'] for stage in stages),
        'successPercent': 100 * totals['succeeded'] / (totals['started'] + totals['dropped']),
        'byShard': by_shard, 'pools': pools,
    }


def main():
    parser = argparse.ArgumentParser(description='Join k6 and JMX evidence by each stage’s UTC window.')
    parser.add_argument('run_dir', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if not (args.run_dir / 'finished').exists():
        raise ValueError('The four-leg benchmark must finish before publication.')
    metadata = load_json(args.run_dir / 'environment.json')
    rounds = [join_round(args.run_dir, f'{index:02d}-{placement}', metadata)
              for index, placement in enumerate(PLACEMENTS, 1)]
    if [item['orderSequence'] for item in rounds] != [0, 0, 1, 1] or any(
        item['targets'] != rounds[0]['targets'] or item['warmupSeconds'] != rounds[0]['warmupSeconds'] for item in rounds
    ):
        raise ValueError('The request mix, warm-up or paired order sequences changed.')
    summaries = []
    for index, rate in enumerate(metadata['rates']):
        placements = {placement: summarize([rounds[r]['stages'][index] for r in range(4)
                                             if PLACEMENTS[r] == placement], metadata['poolLimits'])
                      for placement in ('local', 'remote')}
        summaries.append({'targetRps': rate, **placements})
    max_gap = max(pool['maxGapSeconds'] for item in rounds for stage in item['stages']
                  for pool in stage['pools'].values())
    output = {'environment': metadata, 'coverage': {'rounds': len(rounds),
              'rateWindows': len(rounds) * len(summaries), 'maxPoolSampleGapSeconds': max_gap},
              'summary': summaries, 'rounds': rounds}
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Published {len(rounds)} legs, {len(rounds) * len(summaries)} matched windows: {args.output}')


if __name__ == '__main__':
    main()
