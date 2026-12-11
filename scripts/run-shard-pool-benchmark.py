import argparse
import csv
from hashlib import sha256
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

from pg_ops import Database, OperationError, query, run, write_json


ROOT = Path(__file__).resolve().parents[1]
API = 'http://127.0.0.1:18080'
DB_NAME = 'shards_resource_bench'
EXPECTED = {'meta-db': 'META_DB', 'shard-a': 'SHARD_A_DB', 'shard-b': 'SHARD_B_DB', 'shard-c': 'SHARD_C_DB'}
POOL_LIMITS = {'meta-pool': 16, 'shard-a-pool': 4, 'shard-b-pool': 4, 'shard-c-pool': 8}


def log(message):
    print(f'{datetime.now(timezone.utc).isoformat()} {message}', flush=True)


def docker_json(*arguments):
    return json.loads(subprocess.check_output(['docker', *arguments], text=True, encoding='utf-8'))


def local_databases(project):
    databases, stopped = {}, []
    for service in EXPECTED:
        ids = subprocess.check_output(['docker', 'ps', '-aq', '--filter', f'label=com.docker.compose.project={project}',
                                       '--filter', f'label=com.docker.compose.service={service}'], text=True).split()
        if len(ids) != 1:
            raise RuntimeError(f'Expected one isolated container for {project}/{service}.')
        container = docker_json('inspect', ids[0])[0]
        if not container['State']['Running']:
            stopped.append(ids[0])
        env = dict(entry.split('=', 1) for entry in container['Config']['Env'])
        binding = container['HostConfig']['PortBindings'].get('5432/tcp', [])
        if env.get('POSTGRES_DB') != DB_NAME or len(binding) != 1:
            raise RuntimeError(f'Use a dedicated single-port {DB_NAME} database for {service}.')
        databases[service] = Database('127.0.0.1', int(binding[0]['HostPort']), DB_NAME,
                                      env['POSTGRES_USER'], env['POSTGRES_PASSWORD'], None)
    return databases, stopped


def profile(db):
    return json.loads(query(db, """SELECT json_build_object(
        'serverVersion', current_setting('server_version'), 'sharedBuffers', current_setting('shared_buffers'),
        'trackIoTiming', current_setting('track_io_timing'), 'orders', (SELECT count(*) FROM public.orders),
        'ordersBytes', pg_total_relation_size('public.orders'));"""))


def start_process(command, logfile, environment):
    with logfile.open('wb') as log_file:
        return subprocess.Popen(command, cwd=logfile.parent, env=environment, stdout=log_file,
                                stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        process.wait(timeout=20)


def wait_for_app(app):
    for _ in range(100):
        if app.poll() is not None:
            raise RuntimeError('The app stopped during startup.')
        try:
            with urlopen(f'{API}/health', timeout=2) as response:
                if json.load(response)['status'] == 'UP':
                    break
        except OSError:
            pass
        time.sleep(0.25)
    else:
        raise RuntimeError('The app did not become healthy.')
    for user, bucket in ((1, 3), (5, 13), (3, 5)):
        order = f'd3b6000{user}-0000-4000-8000-000000000001'
        with urlopen(f'{API}/orders/{order}?userId={user}', timeout=5) as response:
            data = json.load(response)
            if data['orderId'] != order or data['bucketId'] != bucket:
                raise RuntimeError(f'Unexpected routing for the benchmark user {user}.')


def wait_for_pools(sampler, output):
    for _ in range(60):
        if sampler.poll() is not None:
            raise RuntimeError('The JMX sampler stopped. See its log.')
        if output.is_file():
            with output.open(encoding='utf-8', newline='') as rows:
                pools = {row['pool']: int(row['poolMax']) for row in csv.DictReader(rows)
                         if row.get('poolMax')}
            if len(pools) == 4:
                if pools != POOL_LIMITS:
                    raise RuntimeError(f'Unexpected Hikari pool limits: {pools}')
                return
        time.sleep(0.25)
    raise RuntimeError('All four pool samples did not arrive.')


def main():
    cli = argparse.ArgumentParser(description='Compare local and remote C using dedicated benchmark databases.')
    cli.add_argument('--project', required=True, help='Compose project containing isolated metadata, A, B and C')
    cli.add_argument('--remote-config', type=Path, required=True, help='Private JSON with host, port and password')
    cli.add_argument('--out', type=Path, required=True)
    cli.add_argument('--k6', default='k6')
    cli.add_argument('--jar', type=Path, default=ROOT / 'build/libs/shards-pro-0.0.1-SNAPSHOT.jar')
    cli.add_argument('--stage-seconds', type=int, default=30)
    cli.add_argument('--rates', default='100,200,300,400,500')
    args = cli.parse_args()
    out = args.out.resolve()
    jar, remote_path = args.jar.resolve(), args.remote_config.resolve()
    java = shutil.which('java')
    k6 = shutil.which(args.k6)
    if not java or not k6 or not jar.is_file():
        raise RuntimeError('Provide Java, k6 and the backend bootJar before starting.')
    out.mkdir(parents=True, exist_ok=False)

    remote_config = json.loads(remote_path.read_text(encoding='utf-8-sig'))
    remote_c = Database(remote_config['host'], int(remote_config['port']), DB_NAME, 'benchmark',
                        remote_config['password'], None)
    local, stopped = local_databases(args.project)
    app = sampler = None
    try:
        if stopped:
            subprocess.run(['docker', 'start', *stopped], check=True, stdout=subprocess.DEVNULL)
        for _ in range(30):
            try:
                for db in local.values():
                    query(db, 'SELECT 1;')
            except OperationError:
                time.sleep(1)
            else:
                break
        else:
            raise RuntimeError('The benchmark databases did not become ready.')

        # 원격 C는 기존 합성 데이터를 조회한다. 실험용 B에만 신규 사용자의 주문을 보충한다.
        local_c_profile, remote_c_profile = profile(local['shard-c']), profile(remote_c)
        comparable = ('serverVersion', 'sharedBuffers', 'trackIoTiming', 'orders')
        if any(local_c_profile[k] != remote_c_profile[k] for k in comparable) or local_c_profile['orders'] != 5_000_000:
            raise RuntimeError('The local and remote C setup must match and have five million orders.')
        seed = ROOT / 'scripts/seed-shard-pool-benchmark.sql'
        run([*local['shard-b'].psql(), '-v', 'user_id=5', '-v', 'bucket_id=13', '-v', 'row_count=40000',
             '-f', str(seed)], local['shard-b'])
        route = query(local['meta-db'], "SELECT string_agg(bucket_id::text || ':' || shard_id::text, ',' ORDER BY bucket_id) "
                      'FROM public.bucket_mapping WHERE bucket_id IN (3, 5, 13);').decode().strip()
        if route != '3:1,5:3,13:2':
            raise RuntimeError('Expected buckets 03 → A, 05 → C and 13 → B.')
        write_json(out / 'environment.json', {
            'poolLimits': POOL_LIMITS, 'localC': local_c_profile, 'remoteC': remote_c_profile, 'bucketMapping': route,
            'stageSeconds': args.stage_seconds, 'rates': [int(rate) for rate in args.rates.split(',')],
            'k6Version': subprocess.check_output([k6, 'version'], text=True).strip(),
            'jarSha256': sha256(jar.read_bytes()).hexdigest(),
        })

        settings = ['--server.address=127.0.0.1', '--server.port=18080', '--spring.profiles.active=shard-c',
                    '--spring.datasource.hikari.pool-name=meta-pool', '--spring.datasource.hikari.maximum-pool-size=16',
                    '--spring.datasource.hikari.register-mbeans=true']
        for shard, maximum in (('a', 4), ('b', 4), ('c', 8)):
            settings += [f'--app.datasource.shard-{shard}.maximum-pool-size={maximum}',
                         f'--app.datasource.shard-{shard}.register-mbeans=true']

        for index, (placement, pair) in enumerate((('local', 0), ('remote', 0), ('remote', 1), ('local', 1)), 1):
            label = f'{index:02d}-{placement}'
            chosen = local | {'shard-c': remote_c} if placement == 'remote' else local
            app_env = os.environ | {'APP_ADMIN_READ_TOKEN': uuid4().hex, 'APP_ADMIN_WRITE_TOKEN': uuid4().hex}
            for service, db in chosen.items():
                prefix = EXPECTED[service]
                for field in ('host', 'port', 'name', 'user', 'password'):
                    app_env[f'{prefix}_{field.upper()}'] = str(getattr(db, field))
            app = start_process([java, '-jar', jar, *settings], out / f'{label}-app.log', app_env)
            wait_for_app(app)
            pools_csv = out / f'{label}-pools.csv'
            sampler = start_process([java, ROOT / 'scripts/Measure-ShardPools.java', str(app.pid), pools_csv],
                                    out / f'{label}-sampler.log', os.environ.copy())
            wait_for_pools(sampler, pools_csv)
            log(f'Starting {label} with confirmed pools 16/4/4/8.')
            with (out / f'{label}-k6.log').open('w', encoding='utf-8') as log_file:
                subprocess.run([k6, 'run', '--quiet', '--no-color', '--new-machine-readable-summary=false',
                                '-e', f'RATES={args.rates}', '-e', f'STAGE_SECONDS={args.stage_seconds}',
                                '-e', f'ROUND={pair}', '-e', f'REPORT_PATH={out / f"{label}.json"}',
                                ROOT / 'scripts/measure-shard-pools-k6.js'], cwd=ROOT, check=True,
                               stdout=log_file, stderr=subprocess.STDOUT)
            if sampler.poll() is not None:
                raise RuntimeError(f'Connection sampling ended early in {label}.')
            stop(sampler)
            sampler = None
            stop(app)
            app = None
            log(f'Finished {label}.')
        (out / 'finished').touch()
    finally:
        stop(sampler)
        stop(app)
        if stopped:
            subprocess.run(['docker', 'stop', *stopped], check=True, stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    main()
