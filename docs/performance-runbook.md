# 주문 조회 성능 측정 재현

[실험 결과](performance.md) · [로컬 실행](../README.md#로컬-실행과-확인) · [원격 C 설정](backend-operations.md#별도-pc의-c)

명령은 앱 PC의 프로젝트 루트 PowerShell에서 실행한다. 예전 측정과 같은 조건을 재현하려면 Spring을 시작하기 전에 실행할 PowerShell 창에서 메타 풀 크기를 지정한다. 초기 실험은 3개였다. 현재 기본값 16개를 확인할 때는 환경 변수나 실행 인자로 풀 크기를 덮어쓰지 않은 상태에서 시작한다.

```powershell
$env:SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE = '3'
```

아래 절차는 첫 실험부터 순서대로 배치했다. 한 번의 실험 안에서는 주문 데이터와 요청 설정을 유지한다.

## 측정 장비

| 항목 | 앱 PC | 원격 샤드 C PC |
| --- | --- | --- |
| 역할 | Spring Boot, 부하 생성기, 메타 DB와 A·B. 로컬 C 실험에서는 C도 실행 | Docker Desktop에서 PostgreSQL 샤드 C 실행 |
| CPU | Intel Core Ultra 7 258V (8코어·8스레드) | 11세대 Intel Core i7-1195G7 @ 2.90 GHz |
| RAM | 31.5 GiB | 16 GB |
| GPU | Intel(R) Arc(TM) 140V GPU(16GB) | Intel Iris Xe Graphics (표시 메모리 128 MB) |
| 저장소 표시 용량 | 477 GB | 954 GB |

원격 C 연결에는 Wi-Fi를 사용했다. 당시 핫스팟 사용 여부는 기록하지 않았다.

## 한 PC 이동 전후 실험 재현

1. [시연 순서](demo.md#브라우저-재배치)에 따라 A가 버킷 05, B가 버킷 10을 소유하는 개발용 환경에 시연 주문을 먼저 준비한다. 기존 한 PC 실험의 데이터 규모를 재현할 때는 사용자 3·101이 각각 한 건, 사용자 10이 총 100건이 되게 준비한다. 마지막 측정까지 다른 주문 생성·수정·삭제와 테스트 실행을 멈춘다.
2. 프로젝트 루트에서 아래 함수를 한 번 정의한다. 실행마다 새 폴더에 저장하므로 이전 측정 파일을 보존할 수 있다.

   ```powershell
   $api = 'http://127.0.0.1:8080'
   $measurementRoot = Join-Path (Get-Location).Path ('.local\measurements\' + [guid]::NewGuid().ToString('N'))

   function Measure-DemoPhase([ValidateSet('before','copying','after')][string]$Phase) {
       foreach ($round in 0..5) {
           # 0번은 예열이고, 1~5번이 비교할 본측정입니다.
           $samples = if ($round -eq 0) { 40 } else { 200 }
           $output = Join-Path $measurementRoot "$Phase-$round.json"
           python -B scripts/shards_experiment.py measure --url $api --label $Phase --users 3 101 --samples $samples --workers 2 --seed 42 --output $output
           if ($LASTEXITCODE -ne 0) { throw "Measurement failed for $Phase round $round" }
           $report = Get-Content -Raw -LiteralPath $output | ConvertFrom-Json
           if ($report.statuses.'200' -ne $samples) { throw "Inspect HTTP results in $output" }
       }
   }
   ```

3. 아래 세 명령은 각각 해당 시점에 실행한다. 복사 건수가 여러 번에 걸쳐 증가하면 마지막 배치가 화면에 반영된 뒤 `copying`을 측정한다.

   | 시점 | 터미널 3에서 실행 |
   | --- | --- |
   | 주문 준비가 끝나고 재배치 작업을 등록하기 전 | `Measure-DemoPhase before` |
   | `COPYING`에서 행을 복사한 뒤, 다음 **Advance one step**을 누르기 전 | `Measure-DemoPhase copying` |
   | `COMPLETED` 직후, 복원이나 장애 시연을 시작하기 전 | `Measure-DemoPhase after` |

4. 동일 회차의 원본 JSON에서 `requests_per_second`, `latency_ms`, `statuses`, `by_user`를 확인한다. 다음 예시는 완료 후 첫 회차에서 두 사용자의 p95를 나란히 출력한다.

   ```powershell
   $run = Get-Content -Raw -LiteralPath (Join-Path $measurementRoot 'after-1.json') | ConvertFrom-Json
   $run.by_user.'3', $run.by_user.'101' | Select-Object requests, error_rate, @{Name='p95_ms'; Expression={$_.latency_ms.p95}}
   ```

## A·B, 로컬 C, 원격 C 비교

[세 구성 실측](performance.md#2026년-12월-8일-세-구성-실측)을 재현할 때는 같은 주문 데이터와 요청 순서를 사용한다. B에 남는 사용자도 함께 측정한다.

| 측정 구간 | 버킷 05 소유자 | C 구성 | 확인하는 변화 |
| --- | --- | --- | --- |
| `ab-only` | 로컬 A | C 미사용 | A·B에서 조회할 때의 기준값 |
| `local-c` | 로컬 C | 앱 PC에 PostgreSQL 18.7 실행 | 한 PC의 DB 인스턴스에 주문을 분담한 뒤의 변화 |
| `remote-c` | 원격 C | 두 번째 PC에 PostgreSQL 18.7 실행 | 같은 C 소유 배치에서 장비와 통신 경로를 바꾼 뒤의 변화 |

사용자 3의 버킷 05를 옮기고, 사용자 5의 버킷 13은 B에 둔다. 시작 전에 현황판에서 실제 매핑을 확인한다. 사용자 3과 5의 주문을 각 한 건 준비하고, 세 구간에서 같은 주문을 조회한다. 버킷 05에 사용자 10의 주문이 이미 있다면 함께 옮긴다. 각 구간의 측정이 끝날 때까지 주문을 추가하거나 수정하지 않는다.

예열 40건, 본측정 회당 200건씩 5회, 동시 요청 2개, 시드 42를 세 구간에 공통으로 쓴다. 앱과 요청을 보내는 PowerShell은 같은 PC에서 실행한다. 측정 전에 네트워크를 정하고 실험이 끝날 때까지 같은 LAN 또는 핫스팟을 사용한다. 각 구간의 실행 시각과 양쪽 PostgreSQL 버전도 남긴다.

### 측정 전 준비

1. 이미 버킷 05가 C 소유라면 C에 연결된 Spring Boot와 프론트엔드에서 **C → A**를 `COMPLETED`까지 진행한다. A와 B가 모든 버킷을 소유하고 미완료 재배치가 없는지 확인한다. 기존 C의 주소를 바꾸기 전에 C 소유 버킷을 모두 돌려보내야 한다.
2. 사용자 3과 5에게 주문이 없다면 **Create order**에서 한 건씩 만든다. `GET /orders?userId=3`과 `GET /orders?userId=5`의 응답에 각각 예상한 주문 UUID가 있는지 확인한다.
3. 아래 함수를 앱 PC의 프로젝트 루트 PowerShell에 붙여넣는다. 측정용 창은 세 구간을 마칠 때까지 유지한다.

```powershell
$api = 'http://127.0.0.1:8080'
$measurementRoot = Join-Path (Get-Location).Path (
    '.local\measurements\three-configs-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
)

function Measure-PerformanceCase {
    param([ValidateSet('ab-only', 'local-c', 'remote-c')][string]$Case)

    foreach ($round in 0..5) {
        # 예열은 라벨을 따로 붙여 화면 집계에서 제외한다.
        $samples = if ($round -eq 0) { 40 } else { 200 }
        $label = if ($round -eq 0) { "$Case-warmup" } else { $Case }
        $output = Join-Path $measurementRoot "$Case-$round.json"
        python -B scripts/shards_experiment.py measure --url $api --label $label `
            --users 3 5 --samples $samples --workers 2 --seed 42 --output $output
        if ($LASTEXITCODE -ne 0) { throw "Measurement failed: $Case / $round" }
    }
}
```

### 세 구성의 실행 순서

1. **A·B만 사용.** C → A가 완료된 뒤 기존 Spring Boot를 종료해 8080 포트를 비운다. 두 PC의 C를 중지하고 앱 PC의 프로젝트 루트 PowerShell에서 메타 DB와 A·B를 띄운다. `ab-only` 프로필로 시작하면 Spring의 C 연결 풀을 사용하지 않는다. 주문 목록 두 개가 정상 조회되면 측정용 창에서 `Measure-PerformanceCase ab-only`를 실행한다. `:bootRun FAILED`에 `Port 8080 was already in use`가 나오면 8080의 기존 Spring Boot를 종료한 뒤 다시 실행한다.

   ```powershell
   docker compose up -d --wait meta-db shard-a shard-b
   .\gradlew.bat bootRun --args="--spring.profiles.active=ab-only"
   ```

2. **로컬 C.** Spring을 종료하고 앱 PC의 `.env`에 `SHARD_C_DB_HOST=127.0.0.1`, `SHARD_C_DB_PORT=15435`를 지정한다. C의 DB 이름·계정·비밀번호는 원격과 맞춘다. 아래 명령은 로컬 C를 별도 Compose 프로젝트로 띄워 기존 로컬 C의 데이터 볼륨과 분리한다. 같은 포트를 쓰는 기존 로컬 C는 먼저 중지한다.

   ```powershell
   $env:SHARD_C_BIND_IP = '127.0.0.1'
   docker compose -p shards-perf-c -f compose.shard-c.yaml up -d --wait shard-c
   .\gradlew.bat bootRun
   ```

   기본 `shard-c` 프로필로 앱이 실행되면 **05를 A → 로컬 C**로 옮긴다. `COMPLETED`와 주문 UUID를 확인한 뒤 `Measure-PerformanceCase local-c`를 실행한다. 측정이 끝나면 **05를 로컬 C → A**로 돌려보내고 `COMPLETED`를 확인한다. 앱을 종료하고 아래 명령으로 측정용 로컬 C를 중지한다.

   ```powershell
   docker compose -p shards-perf-c -f compose.shard-c.yaml stop shard-c
   ```

3. **원격 C.** 친구 PC에서 C를 기동한다. 앱 PC의 `.env`에 친구 PC의 현재 IPv4를 `SHARD_C_DB_HOST`로 지정하고 DB 포트·계정·비밀번호를 맞춘다. [별도 PC의 C 설치와 연결 확인](backend-operations.md#별도-pc의-c) 후 앱 PC의 프로젝트 루트에서 `.\gradlew.bat bootRun`으로 Spring을 시작한다. **05를 A → 원격 C**로 옮겨 `COMPLETED`와 동일 주문 UUID를 확인한 뒤 `Measure-PerformanceCase remote-c`를 실행한다.

### 화면과 문서에 기록

프론트엔드 **Performance comparison**은 12월 8일에 기록한 세 구성의 결과를 처음부터 표시한다. 새로 측정했다면 PowerShell에서 `$measurementRoot`의 위치를 확인하고 **Import measurement JSON**에서 `ab-only-*.json`, `local-c-*.json`, `remote-c-*.json`을 함께 선택한다. 예열은 자동으로 제외된다. 사용자 3과 5를 골라 평균·p95·실패율을 확인할 수 있고 **Use recorded results**를 누르면 기존 실측으로 돌아간다. [화면에 포함한 회차별 수치](../frontend/src/data/recorded-performance.json)

표의 평균 응답 시간과 p95는 **각 회차의 성공 응답으로 계산한 값의 중앙값**이다. 초당 성공 요청 수도 회차별 값의 중앙값을 사용한다. 실패율의 분모에는 모든 본측정 요청이 들어간다. 한 회차에 성공 응답이 없으면 그 회차의 지연 시간은 비워 둔다. JSON의 오류, HTTP 상태와 처리량은 원본에 보존한다.

재현할 때는 구간별 지표와 네트워크·장비·데이터 조건을 함께 남긴다. `COPYING`에서의 조회와 C 중단 시의 `503`·복구는 각각 재배치 구간 실험과 장애 실험으로 기록한다.

## 고정 요청량 실험 재현

1. 05를 A 소유로 맞추고 03도 A 소유인지 확인한다. 원격 C는 연결 상태로 둔다. 앱 PC의 프로젝트 루트에서 `./scripts/Measure-ShardResources.ps1 -Service shard-a -DurationSeconds 600`을 실행한다. 친구 PC에서는 [수집 스크립트](../scripts/Measure-ShardResources.ps1)를 복사한 폴더에서 PowerShell을 연다. `Test-Path -LiteralPath '.\Measure-ShardResources.ps1'`이 `True`면 `.\Measure-ShardResources.ps1 -Service shard-c -DurationSeconds 600`을 실행한다. 두 PC의 시각을 동기화하고, PowerShell에 표시된 경로에 CSV가 생겨 데이터 행이 추가되는지 확인한다.
2. 아래 함수를 앱 PC의 프로젝트 루트에 연 별도 PowerShell에서 정의한다. 초기에는 `Measure-OffloadPhase hot-on-a`를 실행한다. 05를 A에서 원격 C로 옮겨 `COMPLETED`와 주문 응답을 확인한 뒤 `Measure-OffloadPhase hot-on-c`를 실행한다.

   ```powershell
   $api = 'http://127.0.0.1:8080'
   $measurementRoot = Join-Path (Get-Location).Path (
       '.local\measurements\shard-offload-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
   )

   function Measure-OffloadPhase([ValidateSet('hot-on-a', 'hot-on-c')][string]$Phase) {
       foreach ($round in 0..2) {
           # 0회차는 예열이다. 1·2회차는 초당 250개씩 약 30초간 보낸다.
           $samples = if ($round -eq 0) { 750 } else { 7500 }
           $rate = if ($round -eq 0) { 150 } else { 250 }
           $label = if ($round -eq 0) { "$Phase-warmup" } else { "$Phase-$round" }
           $output = Join-Path $measurementRoot "$label.json"
           # 목록에 사용자 3을 9번, 사용자 1을 1번 넣고 같은 시드로 요청 순서를 재현한다.
           python -B scripts/shards_experiment.py measure --url $api --label $label `
               --users 3 3 3 3 3 3 3 3 3 1 --samples $samples --workers 32 `
               --rate $rate --seed 42 --output $output
           if ($LASTEXITCODE -ne 0) { throw "Measurement failed: $label" }
       }
   }
   ```

3. 두 PC의 CSV를 한 폴더에 저장한다. 각 본측정 JSON의 `measured_from`과 `measured_at` 사이에 들어오는 CSV 표본만 골라 컨테이너 CPU, PC 전체 CPU와 디스크 사용 시간 비율의 평균을 구한다. `client-saturated`가 있으면 보내지 못한 건수도 결과에 함께 적는다.

친구 PC에서 파일을 찾지 못하면 탐색기에서 파일 확장명을 표시하고 `.ps1.txt`로 저장됐는지 확인한다. PowerShell 실행 정책으로 막혔다면 `Get-ExecutionPolicy -List`로 적용 범위를 확인한다. 개인 PC에서 `MachinePolicy`와 `UserPolicy`가 모두 `Undefined`인 경우, 신뢰하는 프로젝트 스크립트를 실행하는 창에서 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned`로 해당 세션의 정책을 설정할 수 있다. [PowerShell 실행 정책](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_execution_policies?view=powershell-5.1)

## k6 단계적 부하 테스트

12월 10일 실측은 별도 Compose 프로젝트와 새 볼륨, 별도 포트에서 진행했다. 같은 초기 버킷 매핑과 테스트 주문으로 시작하고, 버킷 05를 실제로 옮겨 A의 주문 행이 삭제되고 C에 남는 것을 확인하기 위해서였다. 전후 측정에는 같은 메타·A·B 컨테이너와 Spring 프로세스를 사용했고, 두 번째 측정 직전에 C만 추가했다. 기존 개발·시연 컨테이너는 그대로 두었다. 두 프로젝트가 한 PC에서 실행되므로 CPU와 디스크는 공유한다. [Docker Compose 프로젝트 이름](https://docs.docker.com/compose/how-tos/project-name/)

시연 환경을 대상으로 조회 성능을 확인할 때는 기존 컨테이너를 사용할 수 있다. 전후 비교를 재현하려면 측정 시작 시점의 버킷 소유자와 주문 데이터를 확인하고, 두 구간에 같은 부하 설정을 적용한다.

버킷 03의 사용자 1은 A에 유지하고, 버킷 05의 사용자 3을 A에서 C로 옮긴다. 두 사용자에게 같은 비중으로 조회를 보낸다. 각 요청률에서 15초씩 3회 측정한다. 두 사용자가 매 회차 p95 50 ms 이하, 성공률 99% 이상을 충족해야 해당 단계가 통과한다.

1. **배치 준비.** 로컬 비교는 메타·A·B를 실행하고 C의 JDBC 주소를 로컬로 지정한 상태에서 시작한다. 원격 비교라면 별도 PC에서 C 컨테이너를 실행하고 앱 PC에서 그 주소로 연결한다. [로컬 C와 원격 C 설정](#세-구성의-실행-순서)
2. **앱 PC.** Spring을 실행한다. 현황판에서 03과 05가 모두 A 소유이고 진행 중인 재배치가 없는지 확인한다. 사용자 1과 3에게 실제 주문이 있어야 한다. 부하가 진행되는 동안 주문 데이터를 수정하지 않는다.
3. **앱 PC의 측정 창.** 프로젝트 루트에서 다음 명령을 실행한다. Windows에 k6가 없으면 `winget install k6 --source winget`으로 설치한다. [k6 설치 문서](https://grafana.com/docs/k6/latest/set-up/install-k6/#windows)

   ```powershell
   $out = ".local/measurements/k6-capacity-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
   $rates = '100,200,300,400,500,750,1000'
   New-Item -Path $out -ItemType Directory
   k6 run --new-machine-readable-summary=false -e PHASE=before -e "RATES=$rates" -e "REPORT_PATH=$out/before.json" ./scripts/measure-orders-k6.js
   ```

4. **재배치 후.** 로컬 비교는 C 컨테이너를 시작하고 메타 DB에서 C를 활성화한다. 05만 A → C로 옮긴다. `COMPLETED`, 03 → A, 05 → C와 주문 UUID가 같은지 확인하고 같은 측정 창에서 실행한다.

   ```powershell
   k6 run --new-machine-readable-summary=false -e PHASE=after -e "RATES=$rates" -e "REPORT_PATH=$out/after.json" ./scripts/measure-orders-k6.js
   ./scripts/Compare-OrderCapacity.ps1 -Before "$out/before.json" -After "$out/after.json" -CsvPath "$out/comparison.csv"
   ```

읽기 토큰을 `SHARDS_BENCH_READ_TOKEN` 환경 변수로 두면 k6가 본측정 전후에 버킷 소유자와 미완료 작업도 확인한다. 두 실행에서 같은 검증 방식을 사용한다. `RATES`, `STAGE_SECONDS`, `REPETITIONS`, `VUS_PER_USER`를 지정할 때도 전후의 값을 맞춘다.

자원 사용량을 함께 측정할 때는 k6보다 먼저 다른 PowerShell 창에서 [자원 수집 스크립트](../scripts/Measure-ShardResources.ps1)를 실행한다. 같은 Compose 프로젝트에서 DB를 실험할 때에는 프로젝트 이름과 실행 중인 서비스 이름을 전달한다.

```powershell
# docker compose ls에서 실험 프로젝트 이름을 확인한다.
$composeProject = '실험 프로젝트 이름'
$out = 'k6 실행 창에서 사용한 결과 경로'

# 아래 두 명령은 각 구간을 시작할 때 하나씩 실행한다.
./scripts/Measure-ShardResources.ps1 -Service meta-db,shard-a,shard-b -Project $composeProject `
    -IncludeDatabaseStats -IntervalSeconds 3 -OutputPath "$out/before-resources.csv"

# 로컬 C를 시작한 뒤 두 번째 구간에 사용할 수집 명령이다.
./scripts/Measure-ShardResources.ps1 -Service meta-db,shard-a,shard-b,shard-c -Project $composeProject `
    -IncludeDatabaseStats -IntervalSeconds 3 -OutputPath "$out/after-resources.csv"
```

서로 다른 Compose 프로젝트에 속한 DB는 해당 프로젝트 이름으로 따로 수집한다. 원격 C는 C 컨테이너가 실행 중인 PC에서 `-Service shard-c`로 수집한다. 집계에는 사용자 1·3의 k6 본측정이 겹치는 UTC 시간에 기록된 표본을 사용한다.

`Dropped`는 예약했으나 k6에서 시작하지 못한 요청이다. 성공률의 분모에는 모든 예약 요청을 넣고, p95는 HTTP 200 응답의 소요 시간으로 계산한다. 성공 처리량은 각 회차의 HTTP 200 건수를 단계 시간으로 나눈 뒤 중앙값을 사용한다. 가장 높은 시험 요청률도 통과하면 그 요청률까지 검증된 것으로 기록한다. k6 결과 JSON에는 각 사용자 측정의 UTC 시작 시각이 있으므로 양쪽 자원 CSV와 대조할 수 있다. [k6 지표 설명](https://grafana.com/docs/k6/latest/using-k6/metrics/reference/)

## 메타 풀 크기 비교

로컬 C가 버킷 05를 맡는 상태에서 두 사용자의 주문을 확인한다. 같은 DB와 주문 데이터에 연결한 채 Spring 프로세스만 조건별로 시작한다. 비교군은 `SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE=12`를 설정하고, 다른 창에서 기본값 16을 실행할 때는 해당 변수를 지운다. 샤드 연결 풀은 기본 설정을 사용한다.

각 Spring 프로세스에서 아래 명령을 실행한다. 결과 파일 이름에는 실제 풀 크기와 실행 순서를 붙인다.

```powershell
New-Item -ItemType Directory -Force -Path '.local/measurements' | Out-Null
k6 run --new-machine-readable-summary=false -e PHASE=after -e 'RATES=500,750' -e STAGE_SECONDS=10 -e REPETITIONS=2 -e VUS_PER_USER=32 -e REPORT_PATH=.local/measurements/pool-16-run-1.json ./scripts/measure-orders-k6.js
```

연결 대기를 함께 보려면 로컬 JVM의 Hikari JMX MBean에서 `ActiveConnections`와 `ThreadsAwaitingConnection`을 수집한다. 진단 실행에서만 `spring.datasource.hikari.register-mbeans`를 활성화했다. 누적 표본은 k6에 기록된 두 사용자의 UTC 본측정 시간과 맞춰 비교한다. [Hikari JMX 지표](https://github.com/brettwooldridge/HikariCP/wiki/MBean-%28JMX%29-Monitoring-and-Management)

Matplotlib과 맑은 고딕 또는 Noto Sans CJK KR이 설치되어 있으면, 저장소 루트에서 아래 명령으로 기록된 두 비교 차트를 다시 그릴 수 있다.

```powershell
python scripts/render-k6-pool-report.py docs/measurements/2026-12-10-k6-meta-pool.json docs/images
```

## 원격 C 실험 차트 재생성

저장소 루트에서 원격 k6 집계를 사용해 흑백 차트 세 개를 생성한다. 실선은 메타 풀 3개, 점선은 16개다.

```powershell
python scripts/render-k6-remote-pool-report.py docs/measurements/2026-12-10-k6-remote-meta-pool.json docs/images
```

## 로컬 C와 원격 C의 자원 비교

[12월 12일 두 PC 동시 계측](performance.md#2026년-12월-12일-두-pc-동시-계측)은 메타 풀 **16개**에서 C의 위치만 비교한다. 별도 Compose 프로젝트와 포트에서 메타·A·B·로컬 C를 준비했다. 원격 C는 조회용으로 사용하고, 원격 주문 데이터의 사본을 실험용 로컬 C에 적재했다. 버킷 03은 A, 버킷 05는 C로 맞춘 뒤 두 사용자의 주문 UUID와 내용이 두 구성에서 일치하는지 확인한다.

1. 앱 PC와 친구 PC의 시각을 동기화한다. 두 C를 켜 둔 채 친구 PC에서는 C 서비스, 앱 PC에서는 실험용 네 DB 서비스를 수집한다. 두 수집 창에서 CSV에 표본이 기록된 걸 보고 k6를 시작한다.
2. 앱의 `SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE=16`을 유지한다. **로컬 → 원격 → 원격 → 로컬** 순서로 매번 앱을 같은 포트에서 재기동한다. C의 주소·포트·DB·접속 계정은 해당 위치에 맞춘다. 메타·A·B 접속 정보와 읽기 토큰은 유지한다.
3. 각 실행에서 아래의 k6 설정으로 측정한다. 결과 파일 이름에는 실행 순서와 C 위치를 넣는다. 두 사용자의 응답 해시와 버킷 매핑을 비교하고 `complete`가 `true`인 결과를 집계한다.
4. 두 사용자의 k6 측정 시간과 CSV의 UTC 시각을 맞춘다. PC CPU·메모리·디스크는 해당 구간에서 집계하고, 컨테이너 CPU와 디스크는 누적 카운터의 변화를 본다. 표본이 없는 구간은 해당 지표의 집계에서 빼고 측정 범위를 기록한다.

앱 PC에서는 프로젝트 루트 PowerShell에서 실행한다. `$composeProject`와 `$out`은 서로 다른 실험을 섞지 않도록 사용 중인 프로젝트 이름과 결과 폴더로 맞춘다. 친구 PC에서는 같은 수집 스크립트에서 `-Service shard-c`를 지정해 별도 CSV를 남긴다.

```powershell
./scripts/Measure-ShardResources.ps1 -Service meta-db,shard-a,shard-b,shard-c -Project $composeProject `
    -DurationSeconds 900 -IntervalSeconds 3 -IncludeContainerCounters -IncludeDatabaseStats `
    -OutputPath "$out/app-pc.csv"
```

아래는 로컬 C를 연결한 첫 실행의 예다. k6를 실행하는 창에 `SHARDS_BENCH_READ_TOKEN`을 설정한다. `$out`은 수집을 시작한 창과 같은 폴더를 가리켜야 한다.

```powershell
k6 run --new-machine-readable-summary=false -e PHASE=after -e ORDER_API_ORIGIN=http://127.0.0.1:18080 `
    -e 'RATES=500,750' -e STAGE_SECONDS=20 -e REPETITIONS=2 -e VUS_PER_USER=32 `
    -e "REPORT_PATH=$out/01-local.json" ./scripts/measure-orders-k6.js
```

친구 PC의 Windows CSV는 PostgreSQL 통계로 대체할 수 없다. `pg_stat_database`는 쿼리가 원격 DB에서 실행됐는지 확인하는 보조 자료로 쓴다.

## 최종 샤드 풀 실험 재현

앱 PC의 프로젝트 루트 PowerShell에서 실행한다. JDK 21, Docker Desktop, Python 3.11 이상, PostgreSQL 18의 `psql`, k6가 필요하다. 실험용 DB 이름은 `shards_resource_bench`이고 앱은 `127.0.0.1:18080`에서 실행한다. 기존 실험용 Compose 프로젝트를 재사용할 수 있다. 새로 준비할 때는 별도 프로젝트, 포트와 볼륨을 사용한다.

```powershell
# 포트 27432~27435를 다른 실험이 사용 중이면 다른 네 포트를 지정한다.
$benchProject = 'shards-final-pools'
$benchEnv = '.local/shard-pool-benchmark.env'
New-Item -ItemType Directory -Path .local -Force | Out-Null
@{ META_DB=27432; SHARD_A_DB=27433; SHARD_B_DB=27434; SHARD_C_DB=27435 }.GetEnumerator() |
    ForEach-Object {
        $prefix = $_.Key
        "${prefix}_NAME=shards_resource_bench"
        "${prefix}_PORT=$($_.Value)"
        "${prefix}_USER=benchmark"
        "${prefix}_PASSWORD=$([guid]::NewGuid().ToString('N'))"
    } | Set-Content -LiteralPath $benchEnv -Encoding ascii
$composeArgs = @('compose', '-p', $benchProject, '--env-file', $benchEnv, '-f', 'compose.yaml',
    '-f', 'compose.shard-c.yaml', '-f', 'compose.shard-pool-benchmark.yaml')
docker @composeArgs up -d --wait
docker @composeArgs exec -T meta-db psql -U benchmark -d shards_resource_bench -v ON_ERROR_STOP=1 `
    -c "UPDATE shards SET status='ACTIVE'; UPDATE bucket_mapping SET shard_id=3 WHERE bucket_id=5;"
$seed = Get-Content -Raw -LiteralPath .\scripts\seed-shard-pool-benchmark.sql
$seed | docker @composeArgs exec -T shard-a psql -U benchmark -d shards_resource_bench -v user_id=1 -v bucket_id=3 -v row_count=40000
$seed | docker @composeArgs exec -T shard-b psql -U benchmark -d shards_resource_bench -v user_id=5 -v bucket_id=13 -v row_count=40000
$seed | docker @composeArgs exec -T shard-c psql -U benchmark -d shards_resource_bench -v user_id=3 -v bucket_id=5 -v row_count=5000000
```

친구 PC의 실험용 C에는 같은 `postgres:18.7-trixie` 이미지와 C 설정의 메모리 한도 512 MiB, `shared_buffers=128MB`, `track_io_timing=on`을 적용한다. DB 이름과 접속 계정은 `shards_resource_bench`와 `benchmark`를 사용한다. 위 C 적재 명령과 같은 SQL에 `user_id=3`, `bucket_id=5`, `row_count=5000000`을 전달한다. 방화벽은 앱 PC에서 사용하는 주소를 허용한다. 접속 정보를 앱 PC에 저장할 때는 아래처럼 비밀번호를 입력한다.

```powershell
$remoteHost = Read-Host '친구 PC의 실험용 C IPv4'
$remotePort = [int](Read-Host '친구 PC의 실험용 C 포트')
$secret = Read-Host '실험용 C 비밀번호' -AsSecureString
$remoteFile = '.local/shard-pool-remote.json'
@{ host=$remoteHost; port=$remotePort; password=[System.Net.NetworkCredential]::new('', $secret).Password } |
    ConvertTo-Json | Set-Content -LiteralPath $remoteFile -Encoding utf8
```

`psql`과 `k6`가 `PATH`에 있는 창에서 앱을 패키징하고 실행한다. 실행기는 메타 16개와 A·B 각 4개, C 8개를 실제 JMX 값으로 확인한 뒤 시작한다. A·B·C에 요청을 25:25:50으로 나눠서 100~500건/초를 단계마다 30초씩 보낸다. 네 회차의 순서는 로컬 → 원격 → 원격 → 로컬이다. 로컬과 원격에서 각각 동일한 합성 주문 순서 두 개를 사용한다.

```powershell
.\gradlew.bat bootJar
$out = '.local/measurements/final-shard-pools-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python .\scripts\run-shard-pool-benchmark.py --project $benchProject --remote-config $remoteFile --out $out
python .\scripts\summarize-shard-pools.py $out "$out/summary.json"
python .\scripts\render-shard-pool-benchmark.py "$out/summary.json" "$out/images"
```

`summary.json`에는 목표와 성공 처리량, 전체 및 샤드별 p95, 미전송, 오류, 각 풀의 최대 대기 및 포화 표본 비율이 들어간다. 원자료는 `*-local.json`, `*-remote.json`, `*-pools.csv`에서 확인한다. 마지막 차트 생성에는 `matplotlib`과 한글 글꼴이 필요하다. [최종 계측 결과](performance.md#2026년-12월-12일-샤드-연결-풀-최종-실험)
