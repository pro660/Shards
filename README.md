# Shards

**서비스를 실행하는 동안 주문이 들어 있는 버킷을 다른 PostgreSQL 샤드로 옮기는 캡스톤 프로젝트.**

사용자 ID를 해시해 주문을 16개 버킷으로 나눈다. 처음에는 A가 0~7, B가 8~15를 담당하고 C는 비어 있다. 다른 PC의 C로 버킷을 옮겨도 주문 UUID와 버킷 번호는 유지된다.

[최종 시연 순서](docs/final-demo.md) · [로컬 실행](#로컬-실행과-확인) · [두 PC에서 실행](#두-pc에서-실행) · [실측 결과](docs/performance.md)

## 프로젝트에서 확인한 것

| 검증 | 결과 |
| --- | --- |
| **두 PC 간 재배치** | 사용자 3·10의 주문 두 건을 A에서 C로 옮겼다. 완료 후 A는 0건, C는 2건이었으며 전체 주문 8건과 기존 UUID는 유지됐다. [재배치 검증 기록](docs/demo.md#별도-pc의-샤드-c-검증-결과) |
| **조회 성능** | A·B, 로컬 C, 원격 C에서 각각 1,000건을 조회했다. 전체 p95는 **31.93 / 31.02 / 38.59 ms**였다. [세 구성 비교](docs/performance.md#2026년-12월-8일-세-구성-실측) |
| **부하 분담** | 고정 도착률 부하 테스트에서 초당 250건을 예약했다. A 컨테이너 CPU는 **6.71% → 2.24%**, C는 **4.32% → 7.59%**였다. A에 남은 사용자 p95는 **28.84 → 56.55 ms**로 늘었다. [양쪽 PC 자원표](docs/performance.md#연결-회복-후-재측정) |
| **백업과 장애 복구** | 메타·A·B·C 덤프를 별도 DB에 복원해 매핑과 주문을 대조했다. C가 중단됐을 때의 `503`, B 조회 `200`, C 재연결 후의 주문 조회도 확인했다. [검증과 실행 명령](docs/demo.md#백업과-장애-대응) |

## 성능 측정 방법

**고정 도착률 부하 테스트 · 완료**

재배치 전후에 같은 사용자 순서로 주문 조회를 초당 250건씩 예약했다. 서버 응답이 느려져도 예약률이 줄어들지 않아 같은 목표 부하에서 p95와 초당 성공 요청을 비교할 수 있다. 동시 요청 상한 32개에 걸려 보내지 못한 건은 별도로 기록하고 성공률 계산에 포함했다. [실험 조건과 결과](docs/performance.md#초당-250건을-보내며-a와-원격-c-비교) · [부하 생성 스크립트](scripts/shards_experiment.py)

### k6 단계적 부하 테스트 · 로컬 실측

한 PC에서 버킷 05를 A에서 로컬 C로 옮겼다. 두 사용자 모두 모든 회차에서 **p95 50 ms 이하, 성공률 99% 이상**을 충족한 최고 실측 처리량은 **400.07 → 749.53건/초**였다. 이번에 시험한 요청률에서 **87.35%** 증가했다.

![기준을 충족한 최고 성공 처리량 비교. A·B는 400.07건/초, A·B에 로컬 C를 추가한 뒤는 749.53건/초다.](docs/images/2026-12-10-k6-local-summary.png)

초당 750건 단계에서 A에 남은 사용자 1의 가장 높은 회차 p95는 **77 → 30 ms**로 줄었다. 1,000건 단계에서는 두 구성 모두 기준에 미달했다. [요청률별 수치와 실험 조건](docs/performance.md#2026년-12월-10일-로컬-k6-실측) · [실측 데이터](docs/measurements/2026-12-10-k6-local.json) · [재현 절차](docs/performance.md#k6-단계적-부하-테스트)

## 로컬 실행과 확인

**필수 환경** · Java 21, Docker Desktop과 Compose, Node.js 22.12 이상

**프로젝트 버전** · Spring Boot 4.1.1, Gradle Wrapper 9.8.1, PostgreSQL 18, React·TypeScript·Vite

백업·복원과 실험에는 Python 3.11 이상과 PostgreSQL 18 클라이언트가 필요하다. C의 이미지는 `postgres:18.7-trixie`다.

### 1. 프로젝트 루트에 환경 변수 설정

루트의 `.env`에 아래 접두사별로 `NAME`, `USER`, `PASSWORD`를 넣는다. 예를 들어 메타 DB는 `META_DB_NAME`, `META_DB_USER`, `META_DB_PASSWORD`를 쓴다. `APP_ADMIN_READ_TOKEN`과 `APP_ADMIN_WRITE_TOKEN`에는 서로 다른 임의 값을 지정한다.

| DB | 접두사 | 권장 DB 이름 | 로컬 pgAdmin 주소 |
| --- | --- | --- | --- |
| 메타 | `META_DB_` | `shards_meta` | `127.0.0.1:15432` |
| A | `SHARD_A_DB_` | `shards_a` | `127.0.0.1:15433` |
| B | `SHARD_B_DB_` | `shards_b` | `127.0.0.1:15434` |
| C | `SHARD_C_DB_` | `shards_c` | `127.0.0.1:15435` |

### 2. DB와 Spring Boot 실행

프로젝트 루트의 PowerShell에서 실행한다.

```powershell
docker compose up -d --wait meta-db shard-a shard-b
docker compose -f compose.shard-c.yaml up -d --wait shard-c
```

새 볼륨은 첫 기동에 스키마와 초기 매핑을 만든다. 처음 준비한 DB라면 Spring을 켜기 전에 메타 DB에서 A·B·C를 활성화한다. [최초 활성화 SQL](docs/demo.md#첫-실행)

```powershell
.\gradlew.bat bootRun
```

별도 PowerShell에서 `Invoke-RestMethod http://127.0.0.1:8080/health`를 실행한다. `status`가 `UP`이면 Spring이 요청을 받고 있다. C의 상태는 C 소유 주문을 조회하거나 [C 연결 테스트](#두-pc에서-실행)로 확인한다.

### 3. 샤드 현황 화면 열기

새 PowerShell에서 프로젝트 루트 기준으로 실행한다.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

[http://127.0.0.1:5173](http://127.0.0.1:5173)에서 읽기 토큰을 입력하고 **Load topology**를 누른다. 버킷 재배치에는 쓰기 토큰이 필요하다.

| 화면 | 할 수 있는 일 |
| --- | --- |
| **Create order** · **SQL terminal** | 주문을 만들고 응답의 UUID로 각 샤드에서 실제 행을 확인한다. [주문과 SQL 예제](docs/demo.md#브라우저에서-주문-생성과-sql-조회) |
| **Bucket migration** | 작업을 등록하고 한 단계씩 진행한다. 복사 전에는 취소할 수 있고, 화면을 다시 열면 같은 미완료 작업을 이어간다. [단계별 확인 방법](docs/demo.md#브라우저-재배치) |
| **Performance comparison** | 저장된 실측을 바로 보거나 새 JSON을 불러와 평균, p95, 초당 성공 요청, 사용자별 수치를 비교한다. [실측 기록과 재현](docs/performance.md) |

<details>
<summary>IntelliJ 실행, 포트 변경, SQL Lab</summary>

**IntelliJ**에서는 `build.gradle`을 Gradle 프로젝트로 연결한다. Project SDK와 Gradle JVM은 JDK 21, Gradle 배포는 Wrapper를 선택한다. 작업 디렉터리를 루트로 두고 `ShardsProApplication.main()`을 실행한다. 기본 프로필은 `shard-c`다. 다른 프로필을 명시하면서 C를 사용할 때는 `shard-c`도 포함한다.

**8080이 사용 중이면** `.\gradlew.bat bootRun --args="--server.port=8081"`로 앱을 시작한다. 프론트엔드를 켜기 전에 `$env:SHARDS_BACKEND_ORIGIN = 'http://127.0.0.1:8081'`을 지정하고 확인 URL도 8081로 변경한다.

**SQL 직접 실행**은 `.\scripts\Enable-DirectSql.ps1` 실행과 Spring 재시작이 필요하다. C가 다른 PC에 있으면 `-SkipShardC`를 붙인다. 설정을 마친 DB에서 **Run native SQL on this database**와 쓰기 토큰을 사용한다. 프로젝트 테이블은 조회할 수 있고, 실습 데이터는 그 DB의 `sql_lab` 스키마에 저장된다. [프로젝트 DB에서 SQL 실행](docs/demo.md#프로젝트-db에-sql-직접-실행)

**임시 SQL Lab**은 `.\scripts\Start-SqlLab.ps1`을 실행하고 Spring을 재시작해 별도 컨테이너에서 사용한다. [SQL Lab 실행과 예제](docs/demo.md#sql-lab에서-postgresql-스크립트-실행)

</details>

## 두 PC에서 실행

| 앱 PC | 샤드 C PC |
| --- | --- |
| Spring Boot, React, pgAdmin, 메타 DB와 A·B | Docker Desktop과 PostgreSQL 18.7의 C |

1. 두 PC를 같은 LAN이나 핫스팟에 연결하고 IPv4를 확인한다. C PC에서 컨테이너를 준비한다. 망을 바꿨다면 C의 `SHARD_C_BIND_IP`, 방화벽 허용 주소, 앱 PC의 `SHARD_C_DB_HOST`, pgAdmin 주소도 확인한다. [원격 C 설정](docs/backend-operations.md#별도-pc의-c)
2. 앱 PC의 `.env`에서 `SHARD_C_DB_HOST`를 C의 IPv4로, `SHARD_C_DB_PORT`를 `15435`로 설정한다. 양쪽의 C DB 이름·계정·비밀번호를 맞춘다. 비어 있는 새 C로 바꿀 때는 기존 C 소유 버킷과 미완료 작업을 먼저 정리한다.
3. 앱 PC에서 JDBC 연결 테스트를 실행한다. 테스트가 `public.orders`에 접근하면 Spring을 시작한다.

```powershell
docker compose up -d --wait meta-db shard-a shard-b
$env:RUN_SHARD_C_TEST = 'true'
.\gradlew.bat test --tests 'com.example.shards.sharding.ShardCConnectionIntegrationTest' --rerun-tasks
```

## 테스트와 코드 위치

<details>
<summary>빌드와 회귀 테스트 명령</summary>

개발용 DB가 실행 중일 때 프로젝트 루트에서 Java와 Python을 검증한다.

```powershell
$env:RUN_SHARD_C_TEST = 'true'
.\gradlew.bat build --rerun-tasks
python -B -m unittest discover -s scripts -p test_shards_ops.py
```

Java 테스트 보고서는 `build/reports/tests/test/index.html`에서 확인한다. 프론트엔드는 `frontend` 폴더에서 `npm.cmd run build`로 타입 검사와 배포용 빌드를 수행한다.

</details>

| 위치 | 담당 |
| --- | --- |
| [order](src/main/java/com/example/shards/order) · [sharding](src/main/java/com/example/shards/sharding) | 주문 API, 사용자 ID 해시와 샤드 선택 |
| [meta](src/main/java/com/example/shards/meta) · [migration](src/main/java/com/example/shards/migration) | 버킷 매핑, 작업 등록, 단계별 복사·검증·정리 |
| [db](db) · [frontend](frontend) · [scripts](scripts) | 스키마와 초기 매핑, 관리 화면, 백업·성능 도구 |

`ACTIVE`는 메타 DB에 등록된 상태다. C가 `ACTIVE`인데 해당 주문이 `503`이면 컨테이너, DB 로그인, Spring의 `shard-c` 프로필을 확인한다. 메타 DB가 중단되면 주문을 보낼 샤드를 찾을 수 없어 주문 라우팅이 멈춘다. `.env`와 로컬 측정 원본은 Git에서 제외한다.

## 문서

- [최종 시연 순서](docs/final-demo.md) — 발표 직전 점검, 화면 순서, 발표 멘트
- [시연 실습 가이드](docs/demo.md) — PowerShell·SQL 예제, 백업·복구, 검증 기록
- [백엔드 운영 가이드](docs/backend-operations.md) — 관리 API, 원격 C, 운영 도구
- [성능 측정](docs/performance.md) — 실측 수치, 실험 조건, 재현 방법
- [프로젝트 기획서](docs/project-plan.md) — 최초 요구사항과 설계 결정
