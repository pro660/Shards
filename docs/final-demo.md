# 최종 시연 순서

[README](../README.md) · [실습 명령과 SQL](demo.md) · [성능 측정 기록](performance.md)

발표에서는 **주문 자동 분산 → 버킷 05를 A에서 원격 C로 이동 → 같은 주문 검증 → 성능 → 백업과 장애 복구** 순으로 진행한다.

## 발표 직전 준비

| 점검 | 확인할 상태 |
| --- | --- |
| 두 PC의 연결 | 같은 LAN 또는 핫스팟에 연결하고 `ipconfig`로 양쪽 IPv4를 확인한다. |
| 친구 PC | Docker Desktop에서 `shard-c`가 실행 중이다. 네트워크가 바뀌었으면 `SHARD_C_BIND_IP`와 방화벽의 양쪽 허용 주소를 확인한다. |
| 앱 PC | `.env`의 `SHARD_C_DB_HOST`와 pgAdmin의 C 접속 주소가 현재 C PC의 IPv4다. 메타·A·B, Spring Boot, React가 실행 중이다. |
| C 접속 | 앱 PC에서 `Test-NetConnection`의 `TcpTestSucceeded`가 `True`이고, pgAdmin의 원격 C에서 SQL 쿼리가 실행된다. |
| 시작 배치 | 미완료 작업이 없고 **05는 A, 10은 B**가 소유한다. 마지막 측정처럼 05가 C에 있으면 `C → A` 재배치를 완료해 시작 위치를 맞춘다. |

C PC는 기존 Compose 폴더와 볼륨에서 시작한다. 앱 PC의 프로젝트 루트에서는 메타·A·B를 시작한 뒤 Spring과 React를 각자 다른 창에서 실행한다. 백업·장애를 라이브로 보여줄 계획이라면 Spring을 시작하기 전에 로그 경로도 설정한다. [원격 C와 방화벽](backend-operations.md#별도-pc의-c) · [컨테이너·Spring·React 실행 명령](demo.md#첫-실행)

**앱 PC에서 접속 확인**

```powershell
$shardCAddress = Read-Host '친구 PC의 현재 IPv4'
Test-NetConnection -ComputerName $shardCAddress -Port 15435
```

```sql
-- pgAdmin에서 원격 C의 Query Tool을 열어 실행한다.
SELECT current_database(), current_setting('server_version'), to_regclass('public.orders');
```

## 1. 두 PC와 버킷 배치 소개

브라우저에서 읽기 토큰을 입력하고 **Load topology**를 누른다. A·B·C와 버킷 16개를 보여준 뒤 친구 PC에서 C 컨테이너를 확인한다.

> “내 PC에서 Spring Boot와 메타 DB, A·B를 실행하고, 친구 PC에서 C만 실행합니다. 사용자 ID로 버킷이 정해지면 메타 DB에서 담당 샤드를 찾습니다.”

## 2. 주문이 자동으로 저장되는 위치 확인

**Create order**에서 각각 주문 한 건을 만든다. 이후 조회에 사용할 주문 UUID를 적어 둔다.

| 사용자 | 버킷 | 처음 저장되는 샤드 |
| --- | --- | --- |
| 3, 10 | 05 | A |
| 101 | 10 | B |

SQL 터미널이나 pgAdmin에서 실제 행을 확인한다. 사용자 101의 주문은 이후 장애 시연에서 B가 계속 응답하는지 확인하는 데 쓴다. [주문 생성과 SQL 예제](demo.md#브라우저에서-주문-생성과-sql-조회)

## 3. 버킷 05를 A에서 C로 이동

**Bucket migration**에서 `05 · A`와 도착지 `C`를 고르고 쓰기 토큰으로 **Register migration**을 누른다. **Advance one step**을 눌러 아래 순서로 진행한다. `COPYING`이나 `CLEANING`에서는 한 단계가 여러 번 나타날 수 있다.

| 화면 상태 | 그때 보여줄 것 |
| --- | --- |
| `PENDING` | 작업 번호와 경로 A → C. 버킷 05의 소유자는 A다. |
| `COPYING` | 복사 건수가 늘어나면 A·C 양쪽에서 버킷 05의 행을 조회한다. 읽기는 A가 처리하고 복사 중인 버킷의 쓰기는 제한된다. |
| `VERIFYING` → `SWITCHING` | 두 DB의 주문을 대조한다. 소유권을 전환하기 전까지 05의 담당 샤드는 A다. |
| `CLEANING` | C로 소유자가 바뀌고 `version`이 1 증가한다. A의 이전 행을 정리한다. |
| `COMPLETED` | 재배치가 종료됐다. A의 버킷 05에 남은 행이 없다. |

```sql
-- pgAdmin에서 A와 원격 C에 각각 접속해 같은 SQL을 실행한다.
SELECT count(*) AS bucket_orders
FROM public.orders
WHERE bucket_id = 5;
```

> “복사 중엔 두 DB에서 같은 주문이 보이지만, 전체 주문 건수는 현재 소유자의 행만 셉니다.”

## 4. 같은 주문인지 확인

`COMPLETED` 뒤 pgAdmin에서 A의 05가 0건이고 C에 행이 있는지 확인한다. 사용자 3·10의 **기존 UUID**로 다시 조회해 주문 내용이 그대로인지 본다. 사용자 101의 주문은 B에서 계속 조회된다. [소유권과 실제 저장 위치를 검증하는 명령](demo.md#같은-주문-검증)

## 5. 성능 결과 설명

1. 11월 26일 한 PC에서 이동 전·복사 직후·완료 후 모두 주문을 조회했다. [최초 측정](performance.md#기존-한-pc-실측)
2. 12월 8일의 A·B, 로컬 C, 원격 C 비교는 현황판의 **Performance comparison**에서 보여준다. 이어 원격 C로 부하를 보내며 양쪽 PC의 CPU를 계측한 결과를 연다. [세 구성 실측](performance.md#2026년-12월-8일-세-구성-실측) · [두 PC의 CPU·디스크 실측](performance.md#연결-회복-후-재측정)
3. 12월 10일에는 로컬 k6로 지연 기준을 만족하는 처리량을 비교했고, 이후 메타 DB 연결 대기를 추적했다. [단계별 부하와 풀 크기 비교](performance.md#2026년-12월-10일-로컬-k6-실측)

> “버킷을 원격 C로 옮기니 A 컨테이너 평균 CPU는 6.71%에서 2.24%로 내려갔고, C는 4.32%에서 7.59%로 늘었습니다. 반면 A에 남은 사용자의 p95는 28.84ms에서 56.55ms로 늘었습니다. 당시 앱 PC의 디스크 사용률도 거의 100%였기 때문에, 조회 지연은 그 조건에서 관찰한 결과로 설명합니다.”

## 6. 정상 백업과 장애 복구

1. 모든 DB가 켜져 있을 때 메타·A·B·C의 백업 세트와 `verified-restore_*.json`을 보여준다. 외장하드 대용 폴더에 덤프를 보관하고, 새 DB에 복원해 매핑과 주문 내용을 대조한 결과다.
2. 친구 PC에서 C만 중지한다. **C의 사용자 3 주문·전체 집계는 `503`**, **B의 사용자 101 목록은 `200`**인지 확인한다. 장애 폴더의 로그·메타 상태·접근 가능한 DB 덤프를 보여준다.
3. C를 다시 시작한 뒤 같은 UUID가 조회되는지 확인한다.

시간이 짧으면 1~5단계는 라이브로 진행하고, 마지막 단계는 리허설에서 만든 백업·복원 파일과 장애 자료를 연다. [백업과 장애 대응 명령](demo.md#백업과-장애-대응)
