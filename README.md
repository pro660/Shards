# Shards

주문을 사용자 ID로 해시해 PostgreSQL 샤드에 저장하고, 서비스 실행 중 버킷을 다른 샤드로 옮기는 캡스톤 프로젝트다. 16개 버킷은 처음에 A와 B가 8개씩 담당한다. 재배치가 완료되면 메타 DB의 소유자가 바뀌고 기존 주문 UUID는 유지된다.

[로컬 실행](#로컬-실행과-확인) · [두 PC 연결](#두-pc에서-실행) · [성능 기록](docs/performance.md) · [최종 시연](docs/final-demo.md)

## 실험 기록

### 12월 12일 100~500건/초 최종 부하 시험

메타 16개, A·B 각 4개, C 8개로 로컬 C와 원격 C를 비교했다. 500건/초에서 둘 다 **500.08건/초**를 처리했고, 전체 p95는 **로컬 5 ms, 원격 14.5 ms**였다. 미전송은 전 구간 0건이었다. 원격 C의 500건/초 구간에서 메타 연결 최대 대기 155개도 기록됐다. [결과·차트와 실험 한계](docs/performance.md#2026년-12월-12일-샤드-연결-풀-최종-실험) · [측정 재현](docs/performance-runbook.md#최종-샤드-풀-실험-재현)

### 12월 12일 대용량 주문에서 로컬 C와 원격 C 비교

샤드 C에 주문 500만 건을 적재한 뒤 같은 성공 처리량에서 자원 사용량을 비교했다. 초당 **60.01건**을 처리할 때 로컬 C의 블록 읽기는 **28.0 → 0 MiB**, 친구 PC의 C는 **0 → 33.4 MiB**였다. 전체 p95는 **8 → 23.5 ms**였다. [두 PC 자원과 연결 대기](docs/performance.md#2026년-12월-12일-대용량-주문-조회)

### 12월 12일 로컬 C와 원격 C 동시 계측

메타 DB 연결 풀을 16개로 고정하고 양쪽 PC의 자원을 k6 본측정 16회와 맞췄다. 목표 750건/초에서 C를 원격에 연결하자 로컬 C의 CPU 시간은 **20초당 2.20 → 0.93초**, 친구 PC의 C는 **1.04 → 1.89초**로 바뀌었다. 같은 구간의 실제 성공 처리량은 **750.05 → 660.17건/초**, 전체 p95 중앙값은 **10.5 → 61.5 ms**였다. [두 PC의 CPU·메모리·디스크와 조회 결과](docs/performance.md#2026년-12월-12일-두-pc-동시-계측)

### 이전 실험

- **11월 26일 · 한 PC 재배치.** 이동 전·복사 직후·완료 후 각각 1,000건을 조회했다. 모든 요청이 성공했고 전체 p95는 **29.64 → 29.43 → 27.57 ms**였다. [실측](docs/performance.md#기존-한-pc-실측)
- **12월 8일 · 로컬 C와 원격 C.** 같은 주문을 구성별로 1,000건씩 조회했다. A·B, 로컬 C, 원격 C 순서로 전체 p95는 **31.93 → 31.02 → 38.59 ms**였다. [세 구성 비교](docs/performance.md#2026년-12월-8일-세-구성-실측)
- **12월 8일 · 초당 250건과 양쪽 PC 계측.** 원격 C로 옮긴 뒤 A 컨테이너 CPU는 **6.71% → 2.24%**, A에 남은 사용자의 p95는 **28.84 → 56.55 ms**였다. [원격 C 재측정](docs/performance.md#연결-회복-후-재측정)
- **12월 10일 · 로컬 k6 전후 비교.** 100~1,000건/초 일곱 단계에서 처음에는 최고 통과 처리량이 **87.35% 증가**했다. CPU·디스크를 함께 기록한 두 실행에서는 각각 **33.35% 증가**, **20.01% 감소**했다. [실험별 차이와 차트](docs/performance.md#2026년-12월-10일-k6와-자원-동시-측정)
- **12월 10일 · 메타 DB 연결 풀 진단.** 목표 500건/초에서 메타 풀 3개는 0/4회, 12개는 2/2회 통과했다. [진단](docs/performance.md#2026년-12월-10일-메타-풀-병목-진단)
- **12월 10일 · 메타 DB 연결 풀 16개.** 12개와 16개 모두 목표 750건/초를 4회 통과했다. 12개에서 16개로 늘렸을 때 가장 높은 p95는 **16 → 9 ms**, 동시에 연결을 기다린 요청의 최댓값은 **35 → 7개**였다. [12개·16개 비교](docs/performance.md#2026년-12월-10일-메타-풀-16개-검증)
- **12월 10일 · 원격 C에서 메타 풀 3개와 16개.** 목표 750건/초에서 C 사용자 최고 p95는 **530 → 60 ms**, 전체 성공률은 **55.95% → 99.79%**였다. 두 사용자가 모두 기준을 충족한 회차는 **0/4 → 3/4회**였다. [원격 C 비교와 차트](docs/performance.md#2026년-12월-10일-원격-c에서-메타-풀-3개와-16개-비교)

## 로컬 실행과 확인

Java 21, Docker Desktop과 Compose, Node.js 22.12 이상이 필요하다. 백업·복원과 일부 성능 측정에는 Python 3.11 이상과 PostgreSQL 18 클라이언트를 사용한다.

### 1. 환경 변수 설정

프로젝트 루트의 `.env`에 DB마다 `NAME`, `USER`, `PASSWORD`를 지정한다. 메타 DB라면 `META_DB_NAME`, `META_DB_USER`, `META_DB_PASSWORD`를 사용한다. `APP_ADMIN_READ_TOKEN`과 `APP_ADMIN_WRITE_TOKEN`에는 서로 다른 값을 지정한다.

| DB | 변수 접두사 | 권장 DB 이름 | 로컬 포트 |
| --- | --- | --- | ---: |
| 메타 | `META_DB_` | `shards_meta` | 15432 |
| A | `SHARD_A_DB_` | `shards_a` | 15433 |
| B | `SHARD_B_DB_` | `shards_b` | 15434 |
| C | `SHARD_C_DB_` | `shards_c` | 15435 |

### 2. DB와 Spring Boot 실행

프로젝트 루트의 PowerShell에서 실행한다. 새 볼륨으로 시작했다면 백엔드를 실행하기 전에 [최초 활성화 SQL](docs/demo.md#첫-실행)로 A·B·C를 활성화한다.

```powershell
docker compose up -d --wait meta-db shard-a shard-b
docker compose -f compose.shard-c.yaml up -d --wait shard-c
.\gradlew.bat bootRun
```

다른 PowerShell에서 `Invoke-RestMethod http://127.0.0.1:8080/health`를 실행해 `UP`을 확인한다. 메타 DB의 Hikari 연결 풀 기본 상한은 앱 프로세스당 **16개**다. [설정 파일](src/main/resources/application.properties#L16)

### 3. 관리 화면 열기

새 PowerShell을 프로젝트 루트에서 열어 실행한다.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

[관리 화면](http://127.0.0.1:5173)에서 읽기 토큰을 입력하고 **Load topology**를 누른다. 주문 생성·SQL과 버킷 재배치는 [시연 실습 가이드](docs/demo.md)의 화면 순서대로 확인한다. 재배치에는 쓰기 토큰이 필요하다.

<details>
<summary>IntelliJ, 포트 변경, SQL Lab</summary>

- IntelliJ에서 Gradle 프로젝트로 열고 Project SDK와 Gradle JVM에 JDK 21을 사용한다. 작업 디렉터리를 루트로 두고 `ShardsProApplication.main()`을 실행한다. C를 쓸 때는 기본 프로필 `shard-c`를 사용한다.
- 8080이 사용 중이면 `.\gradlew.bat bootRun --args="--server.port=8081"`로 시작한다. 프론트엔드 실행 창에서 `$env:SHARDS_BACKEND_ORIGIN = 'http://127.0.0.1:8081'`을 지정한다.
- 직접 SQL 실행은 [프로젝트 DB의 SQL 설정](docs/demo.md#프로젝트-db에-sql-직접-실행), 실습용 컨테이너는 [SQL Lab 설정](docs/demo.md#sql-lab에서-postgresql-스크립트-실행)을 따른다.

</details>

## 두 PC에서 실행

앱 PC에 Spring, 메타 DB와 A·B를 두고 친구 PC에서 C 컨테이너를 실행한다. 같은 LAN이나 핫스팟에 연결하고, 앱 PC의 `SHARD_C_DB_HOST`를 친구 PC의 IPv4로 바꾼다. `SHARD_C_DB_PORT`는 `15435`이며 양쪽 C의 DB 이름·계정·비밀번호를 맞춘다. 네트워크를 바꿨다면 C의 바인딩 주소와 방화벽 설정도 확인한다. [원격 C 설정](docs/backend-operations.md#별도-pc의-c)

앱 PC의 프로젝트 루트에서 JDBC 연결을 확인한다. 기존 C 소유 버킷이 있는 환경에서 새 C로 교체할 때는 먼저 해당 버킷과 미완료 작업을 정리한다.

```powershell
docker compose up -d --wait meta-db shard-a shard-b
$env:RUN_SHARD_C_TEST = 'true'
.\gradlew.bat test --tests 'com.example.shards.sharding.ShardCConnectionIntegrationTest' --rerun-tasks
```

## 테스트와 코드 위치

- 주문 조회와 라우팅은 [order](src/main/java/com/example/shards/order)와 [sharding](src/main/java/com/example/shards/sharding)에 있다. 버킷 매핑과 이동은 [meta](src/main/java/com/example/shards/meta)와 [migration](src/main/java/com/example/shards/migration)이 담당한다.
- 스키마는 [db](db), 관리 화면은 [frontend](frontend), 백업과 측정은 [scripts](scripts)에 있다. [회귀 테스트](docs/backend-operations.md#회귀-테스트) · [측정 재현](docs/performance-runbook.md)

## 문서

- [프로젝트 기획서](docs/project-plan.md)
- [시연 실습과 SQL 예제](docs/demo.md)
- [백엔드 운영 가이드](docs/backend-operations.md)
- [성능 실험 기록](docs/performance.md)과 [측정 재현](docs/performance-runbook.md)
- [최종 시연 순서](docs/final-demo.md)
