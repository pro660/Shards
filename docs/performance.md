# 주문 조회 성능 측정

앱 PC에서 주문 목록 API를 호출하고 HTTP 응답을 끝까지 읽는 데 걸린 시간을 쟀다. 응답 시간에는 Spring의 요청 처리, 메타 DB와 주문 조회가 포함된다. 원격 C를 쓸 때는 두 PC 사이의 통신 시간도 포함된다.

[측정 장비](#측정-장비) · [k6와 자원 동시 측정](#2026년-12월-10일-k6와-자원-동시-측정) · [초기 로컬 k6 실측](#2026년-12월-10일-로컬-k6-실측) · [세 구성 실측](#2026년-12월-8일-세-구성-실측) · [양쪽 PC 자원표](#연결-회복-후-재측정) · [실험 재현](#k6-단계적-부하-테스트) · [최종 시연 순서](final-demo.md)

## 측정 장비

| 항목 | 앱 PC | 원격 샤드 C PC |
| --- | --- | --- |
| 역할 | Spring Boot, 부하 생성기, 메타 DB와 A·B. 로컬 C 실험에서는 C도 실행 | Docker Desktop에서 PostgreSQL 샤드 C 실행 |
| CPU | Intel Core Ultra 7 258V (8코어·8스레드) | 11세대 Intel Core i7-1195G7 @ 2.90 GHz |
| RAM | 31.5 GiB | 16 GB |
| GPU | Intel(R) Arc(TM) 140V GPU(16GB) | Intel Iris Xe Graphics (표시 메모리 128 MB) |
| 저장소 표시 용량 | 477 GB | 954 GB |

원격 C 연결에는 Wi-Fi를 사용했다. 당시 핫스팟 사용 여부는 기록하지 않았다.

## 2026년 12월 10일 k6와 자원 동시 측정

12월 10일 15:09에 시작한 최신 실행에서 기준을 충족한 최고 성공 처리량은 **A·B 500.13건/초**, **A·B + 로컬 C 400.07건/초**였다. 일곱 요청률에서 비교했을 때 **20.01% 감소**했다. 사용자 1·3 모두 세 회차에서 p95 50 ms 이하, 성공률 99% 이상이어야 통과로 판정했다.

![기준을 충족한 최고 처리량과 400건/초에서의 p95 및 자원 사용률 비교](images/2026-12-10-k6-instrumented-summary.png)

초기 로컬 k6 실험과 같은 단계·반복 수로 다시 측정했다. 한 Windows PC에서 k6 2.4.0, Spring Boot, 메타·A·B와 로컬 C를 실행했다. PostgreSQL은 모두 18.7이다. 사용자 1과 3에게 요청을 반씩 보냈고 각각 주문 6건을 읽었다. 작업 1이 완료된 뒤 A의 버킷 05 주문은 0건, C는 6건이었다. 두 사용자와 B에 있던 사용자 101의 주문 응답은 이동 전후에 일치했다.

### 요청률별 결과

표의 순서는 **A·B → A·B + 로컬 C**다. 처리량은 세 회차의 중앙값이다. p95는 사용자별 세 회차 중 가장 높은 값이며, 성공률은 두 사용자의 세 회차 중 최솟값이다.

| 목표 (건/초) | 성공 처리량 (건/초) | 사용자 1 p95 (ms) | 사용자 3 p95 (ms) | 최저 성공률 | PC 전체 CPU | 디스크 활동 시간 | 통과 여부 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 100 | 100.07 → 100.07 | 6.00 → 6.00 | 6.00 → 6.00 | 100% → 100% | 40.70% → 44.93% | 2.80% → 2.80% | 통과 → 통과 |
| 200 | 200.07 → 200.13 | 7.00 → 52.00 | 7.00 → 54.00 | 100% → 100% | 37.80% → 51.65% | 35.87% → 4.95% | 통과 → 미달 |
| 300 | 300.07 → 300.07 | 8.00 → 7.00 | 8.00 → 7.00 | 100% → 100% | 47.32% → 54.52% | 31.77% → 1.70% | 통과 → 통과 |
| 400 | 400.13 → 400.07 | 15.00 → 22.00 | 16.00 → 21.00 | 100% → 100% | 58.67% → 52.13% | 26.13% → 1.87% | 통과 → 통과 |
| 500 | 500.13 → 500.07 | 47.00 → 72.00 | 46.00 → 73.75 | 99.87% → 99.87% | 54.20% → 69.25% | 30.40% → 1.22% | 통과 → 미달 |
| 750 | 714.73 → 718.33 | 125.00 → 144.00 | 125.00 → 143.95 | 94.29% → 91.4% | 66.32% → 77.33% | 17.40% → 2.13% | 미달 → 미달 |
| 1,000 | 867.60 → 847.20 | 114.00 → 134.00 | 113.00 → 134.60 | 85.95% → 80.59% | 77.60% → 84.42% | 38.00% → 1.87% | 미달 → 미달 |

재배치 후 200건/초의 세 번째 회차에서는 두 사용자의 p95가 각각 **52 ms**, **54 ms**여서 미달했다. 300건/초와 400건/초는 세 회차 모두 통과했다. 따라서 400.07건/초는 이번에 **시험한 단계 중 통과한 최고 성공 처리량**이다.

#### 응답 지연과 요청 수

![전체 및 사용자 1·3의 HTTP 200 응답 평균·p50·p95](images/2026-12-10-k6-instrumented-latency.png)

지연 차트는 각 회차의 평균·p50·p95를 구한 뒤 세 값의 중앙값을 그렸다. 위 표의 사용자별 p95는 통과 여부를 판단하는 데 쓴 회차별 최댓값이다. 두 집계에서 HTTP 200 응답의 지연을 사용했다.

![초당 성공과 완료 요청, 예약 요청과 HTTP 200, 최저 및 사용자별 성공률, 미전송·오류와 단계별 통과 결과](images/2026-12-10-k6-instrumented-requests.png)

전후 21회씩의 본측정에서 HTTP 200은 각각 **139,251 / 146,280건**, **137,565 / 146,280건**이었다. 미시작 요청은 **7,029 → 8,715건**, HTTP 오류는 **0 → 0건**, 전송 오류는 **0 → 0건**이었다. 사용자별 가상 사용자 32개가 모두 사용 중일 때 k6가 시작하지 못한 요청도 성공률 분모에 포함했다. [k6 미시작 요청 지표](https://grafana.com/docs/k6/latest/using-k6/metrics/reference/)

#### 호스트와 컨테이너의 자원

![앱 PC 전체 CPU와 물리 디스크 활동 시간, 읽기·쓰기 속도](images/2026-12-10-k6-instrumented-host.png)

![메타·A·B·C의 컨테이너 CPU, 블록 읽기·쓰기 속도, PostgreSQL 공유 버퍼 적중과 미적중](images/2026-12-10-k6-instrumented-database.png)

사용자 1·3의 본측정이 겹친 UTC 구간에 Windows CPU·디스크 카운터, Docker 통계, `pg_stat_database`를 맞췄다. 수집 간격은 약 3초였고 집계에 포함한 회차에서 앱 PC 표본은 4~5개였다. 회차 평균을 구한 뒤 유효한 회차를 같은 비중으로 평균했다. 자원 표본이 부족했던 **A·B의 100건/초 2회차**의 CPU·디스크·DB 값은 자원 평균에서 제외했다. 응답 지연과 성공률, 통과 판정에는 전후 42회를 모두 포함했다. Docker의 읽기·쓰기는 표시된 누적 Block I/O 값을 시간 차로 나눴다. PostgreSQL 버퍼 적중·미적중은 각 구간의 카운터 증분을 초당 블록 수로 환산했다. [Docker stats](https://docs.docker.com/reference/cli/docker/container/stats/) · [PostgreSQL 통계 카운터](https://www.postgresql.org/docs/18/monitoring-stats.html)

400건/초에서 A 버퍼 적중은 **947.51 → 542.58블록/초**였고 C는 **648.35블록/초**를 기록했다. 같은 구간의 앱 PC 디스크 읽기는 **11.58 → 0.19 MB/s**, 쓰기는 **0.32 → 4.13 MB/s**였다. 750건/초에서는 앱 PC 전체 CPU가 **66.32% → 77.33%**, 사용자 1의 회차별 p95 중 최댓값이 **125.00 → 144.00 ms**였다. 한 PC에서 부하 생성기와 앱·DB·수집기가 자원을 공유하므로, 이 수치는 이번 배치와 요청률의 관측값이다.

초기 실행과 자원 동시 측정은 별도로 진행했다. 결과 차이의 원인을 수집 부하나 DB 병목으로 특정하려면 통제된 반복 실험이 필요하다.

Matplotlib과 한글 글꼴이 설치되어 있으면 저장소 루트에서 아래 명령으로 다섯 차트를 다시 그릴 수 있다.

```powershell
python scripts/render-k6-resource-report.py docs/measurements/2026-12-10-k6-instrumented.json docs/images --focus 400
```

[42회 응답·자원 집계 JSON](measurements/2026-12-10-k6-instrumented.json) · [차트 생성 코드](../scripts/render-k6-resource-report.py) · [재현 절차](#k6-단계적-부하-테스트)

## 2026년 12월 10일 로컬 k6 실측

초기에 응답 지표만 기록한 실행이다. CPU·디스크를 동시 수집한 재실행은 [k6와 자원 동시 측정](#2026년-12월-10일-k6와-자원-동시-측정)에 있다.

두 사용자가 3회 모두 p95 50 ms 이하, 성공률 99% 이상을 충족한 단계 중 가장 높은 실측 성공 처리량은 **A·B 400.07건/초**, **A·B + 로컬 C 749.53건/초**였다. 이번에 시험한 요청률에서 **349.46건/초, 87.35%** 증가했다.

![재배치 전후 사용자별 p95와 최저 성공률, 100~1,000건/초 단계별 통과 결과](images/2026-12-10-k6-local.png)

### 실험 조건

- 같은 Windows PC(Intel Core Ultra 7 258V)에서 k6 2.4.0, Spring Boot, 메타 DB와 샤드를 실행했다. 별도 Compose 볼륨을 사용했고 메타·A·B·C의 PostgreSQL은 모두 18.7이었다. 같은 Spring 프로세스를 유지하면서 A·B를 먼저 측정하고 로컬 C를 시작했다.
- 사용자 1의 버킷 03은 A에 유지했다. 작업 1로 사용자 3의 버킷 05를 A에서 로컬 C로 옮겼다. 측정 대상 사용자는 각 6건을 조회했다. 재배치 후 A의 05는 0건, 로컬 C의 05는 6건이었다. k6가 재배치 전후의 주문 응답이 같은지 확인했다. B의 사용자 101 주문 1건은 전후 조회 검증에 사용했다.
- 사용자 1과 3이 요청을 50:50으로 나눴다. 예열 5초 뒤 각 요청률을 15초씩 3회 측정했다. k6 가상 사용자는 사용자별 32개로 두 배치의 설정을 맞췄다. 본측정의 목표 요청은 배치별 146,250건이다.

### 요청률별 결과

각 셀은 **A·B → A·B + 로컬 C** 순서다. 처리량은 세 회차의 중앙값이다. p95는 사용자별 세 회차 중 가장 높은 값이며, 성공률은 두 사용자와 세 회차를 통틀어 가장 낮은 값이다.

| 목표 (건/초) | 성공 처리량 (건/초) | 사용자 1 p95 (ms) | 사용자 3 p95 (ms) | 최저 성공률 | 기준 통과 |
| ---: | ---: | ---: | ---: | ---: | --- |
| 100 | 100.13 → 100.13 | 14.00 → 6.50 | 14.50 → 6.00 | 100% → 100% | 통과 → 통과 |
| 200 | 200.13 → 200.07 | 5.00 → 5.00 | 5.00 → 5.00 | 100% → 100% | 통과 → 통과 |
| 300 | 300.07 → 300.07 | 6.00 → 6.00 | 6.00 → 6.00 | 100% → 100% | 통과 → 통과 |
| 400 | 400.07 → 400.13 | 22.00 → 7.00 | 23.00 → 7.00 | 100% → 100% | 통과 → 통과 |
| 500 | 500.07 → 500.13 | 35.00 → 7.00 | 34.65 → 7.00 | 98.83% → 100% | 실패 → 통과 |
| 750 | 748.67 → 749.53 | 77.00 → 30.00 | 77.00 → 28.85 | 94.95% → 99.34% | 실패 → 통과 |
| 1,000 | 991.60 → 973.20 | 82.00 → 81.55 | 83.40 → 82.00 | 95.89% → 96.04% | 실패 → 실패 |

750건/초의 중앙 처리량은 두 구성에서 비슷했다. 같은 목표 부하에서 로컬 C를 추가했을 때는 A에 남은 사용자 1의 p95가 **77 ms에서 30 ms**로 줄고, 최저 성공률이 **94.95%에서 99.34%**로 올라 사용자별 기준을 함께 충족했다. 1,000건/초에서는 양쪽 모두 p95와 성공률 기준을 놓쳤다.

수신한 본측정 응답은 모두 HTTP 200이었다. 기준에 미달한 성공률에는 k6가 가상 사용자 상한에 걸려 시작하지 못한 요청이 반영됐다. 두 구성은 부하 생성기, 애플리케이션, DB가 같은 하드웨어를 공유하는 조건에서 순차 실행됐다. A·B의 100·200건/초 구간에는 같은 PC에서 그래프 준비 작업도 진행했으므로 저부하 구간의 작은 지연 차이는 참고값으로 읽는다. **87.35%는 선정한 일곱 단계에서 기준을 충족한 처리량의 차이**다. 두 배치의 한계 사이를 더 촘촘하게 측정하거나 원격 C의 효과를 확인하는 데에는 별도 실험이 필요하다.

[초기 요약 차트](images/2026-12-10-k6-local-summary.png) · [전체 42회 실측 기록](measurements/2026-12-10-k6-local.json) · [k6 재현 절차](#k6-단계적-부하-테스트)

## 2026년 12월 8일 세 구성 실측

앱 PC에서 같은 Spring Boot JAR와 같은 주문 조회 API로 세 구성을 순서대로 측정했다. A·B는 PostgreSQL 18.6, 로컬 C와 원격 C는 모두 PostgreSQL 18.7이었다.

사용자 3의 버킷 05에 있던 주문 2건을 옮겼다. 사용자 3과 B에 남은 사용자 5는 각각 주문 1건을 조회했으며, 전체 주문 수는 9건이었다. A·B 기준 구간에서 로컬 C는 중지했고 원격 C는 켜 둔 상태에서 Spring의 C 연결을 제외했다. 작업 16으로 05를 로컬 C에 옮겨 측정한 뒤 작업 17로 A에 돌려보냈고, 작업 18로 원격 C에 다시 옮겼다. 세 작업이 모두 완료됐으며 각 측정 구간 전후에 두 사용자의 주문 응답이 같음을 확인했다.

| 구성 | HTTP 200 | 전체 평균 (ms) | 전체 p50 (ms) | 전체 p95 (ms) | 초당 성공 요청 | 실패율 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A·B만 사용 | 1,000/1,000 | 15.46 | 8.55 | 31.93 | 128.49 | 0% |
| 로컬 C | 1,000/1,000 | 12.94 | 6.69 | 31.02 | 152.38 | 0% |
| 원격 C | 1,000/1,000 | 21.34 | 22.89 | 38.59 | 93.10 | 0% |

| 구성 | 사용자 3 평균 (ms) | 사용자 3 p95 (ms) | 사용자 5 평균 (ms) | 사용자 5 p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| A·B만 사용 | 15.14 | 32.02 | 15.81 | 31.95 |
| 로컬 C | 12.24 | 30.99 | 13.40 | 31.31 |
| 원격 C | 24.70 | 39.73 | 18.76 | 32.05 |

사용자 3의 p95는 로컬 C에서 원격 C로 바꾼 뒤 **8.74 ms** 증가했다. 같은 구간에서 B에 남은 사용자 5의 p95는 **0.74 ms** 증가했고 평균은 **5.36 ms** 증가했다. 원격 C 설정에는 장비 차이와 네트워크 경로가 함께 반영된다. 고정된 실행 순서와 B의 응답 변화도 있으므로, 이 기록은 동시 요청 2개에서 관찰한 배치별 조회 성능으로 해석한다. CPU·디스크 사용률과 최대 처리량은 별도 측정 항목이다.

원본은 프로젝트의 `.local/measurements/three-configs-20261208-161648/`에 보관한다. 구간별 JSON 18개에는 예열 3회와 본측정 15회가 들어 있다. `conditions.json`과 `migration-jobs.json`에는 실행 조건과 재배치 작업을, `summary.json`에는 집계를 남겼다. 실행 로그도 같은 폴더에 있다.

## 초당 250건을 보내며 A와 원격 C 비교

사용자 3의 주문 조회를 집중적으로 보내면서 버킷 05 재배치 전후에 사용자 1의 p95를 쟀다. 사용자 1의 버킷 03은 두 구간 모두 A에 있었다. 사용자 3은 주문 한 건, 사용자 1은 여섯 건을 조회했다.

두 구간에서 Spring Boot와 메타 DB는 앱 PC에서 계속 실행했다. 부하 생성기도 앱 PC에서 실행했다. 예열은 150건/초로 5초, 본측정은 250건/초로 30초씩 2회였다. 매 회차 시드 42로 같은 사용자 순서를 재생했고, 본측정 15,000건 중 사용자 3이 13,550건, 사용자 1이 1,450건이었다. 동시 요청 상한은 32개였다.

### 연결 회복 후 재측정

2026년 12월 8일 17시 08분, 포트 연결이 회복된 뒤 같은 조건으로 다시 측정했다. 작업 23으로 05를 A에 돌리고 작업 24로 원격 C에 옮겼다. 두 작업이 완료됐고 측정 전후 사용자 1·3·10의 주문 조회 응답이 같았다. 원격 C에 05를 둔 상태로 마쳤다.

| 지표 | 05가 A에 있을 때 | 05가 원격 C에 있을 때 |
| --- | ---: | ---: |
| 본측정 시간대 (한국 시각) | 17:08:34~17:09:34 | 17:09:40~17:10:40 |
| 사용자 1 p95 · 계속 A (ms) | 28.84 | 56.55 |
| 사용자 3 p95 · 이동 대상 (ms) | 28.61 | 66.05 |
| 초당 성공 요청 | 249.44 | 240.00 |
| HTTP 200 | 14,980/15,000 | 14,419/15,000 |
| A 컨테이너 평균 CPU | 6.71% | 2.24% |
| C 컨테이너 평균 CPU | 4.32% | 7.59% |
| 앱 PC 전체 평균 CPU | 68.07% | 40.00% |
| C PC 전체 평균 CPU | 17.63% | 16.00% |
| 앱 PC 전체 평균 디스크 사용 시간 비율 | 69.97% | 99.86% |
| C PC 전체 평균 디스크 사용 시간 비율 | 1.57% | 1.66% |

실제 전송된 요청은 모두 HTTP 200이었다. 동시 요청 상한 때문에 부하 생성기가 보내지 못한 건수는 각각 20건과 581건이었다. 두 번째 CSV로 UTC 구간을 맞추니 두 PC 모두 이동 전 30개, 이동 후 29개 표본이 들어갔다.

이동 후 A 컨테이너 CPU는 **4.47%p 줄고** C 컨테이너 CPU는 **3.27%p 늘었다**. 주문 조회를 처리하는 DB 작업이 별도 장비로 넘어간 증거다. 같은 측정에서 A에 남은 사용자의 p95는 **27.71ms 증가**했다. 앱 PC 전체 디스크 사용률이 거의 100%였고 A 컨테이너의 누적 디스크 읽기·쓰기 값은 Docker 표시 정밀도에서 일정했다. 원격 통신과 앱 PC의 공통 자원 상태가 함께 달라졌으므로, 샤드 배치가 p95에 미친 영향만 따로 계산할 수 없다. 이 측정은 초당 250건을 예약한 실험이며 최대 처리량은 측정 범위 밖이다.

원본은 `.local/measurements/shard-offload-20261208-170826/`에 보관한다. 두 CSV의 UTC 구간, 표본 수, SHA-256과 요청·자원 집계를 저장했다. [공개 집계 JSON](measurements/2026-12-08-offload.json)

### 원격 C 연결 오류 기록

친구 PC에서 자원 수집을 시작한 뒤 같은 요청을 다시 보냈다. 작업 21로 05를 A에 돌려보냈고, A 구간 측정을 마친 뒤 작업 22로 원격 C에 옮겼다. 두 작업은 `COMPLETED`이고 05의 소유자는 원격 C다.

| 본측정 구간 (한국 시각) | HTTP 200 | 사용자 1 p95 · 계속 A | 사용자 3 p95 |
| --- | ---: | ---: | ---: |
| A · 17:03:35.872~17:04:36.109, 2회 | 15,000/15,000 | 28.84ms | 28.67ms |
| 원격 C 1회차 · 17:04:41.960~17:05:11.997 | 7,500/7,500 | 30.22ms | 37.07ms |
| 원격 C 2회차 · 17:05:12.166~17:05:48.704 | 6,591/7,500 | 48.44ms | 67.15ms |

원격 C의 2회차에는 HTTP 503이 29건, 통신 오류가 3건 발생했고 부하 생성기가 동시 요청 상한에서 877건을 보내지 못했다. 직후 앱 PC에서 원격 C의 TCP 15435 접속이 시간 초과됐다. 사용자 1은 계속 HTTP 200으로 조회됐고, 사용자 3 조회는 담당 DB에 접근할 수 없다는 503을 반환했다. 원격 C의 연결 문제 때문에 2회차 종료 시점의 주문 일치 여부는 검증하지 못했다. 정상 구간의 지연 비교와 연결 오류가 난 회차의 결과를 별도로 읽어야 한다.

친구 PC의 첫 번째 CSV를 같은 UTC 범위로 잘랐다. C 컨테이너 평균 CPU는 05가 A에 있을 때 **3.23%**, C로 옮긴 뒤 정상 응답한 1회차에는 **9.34%**였다. 친구 PC의 디스크 사용 시간 비율은 각각 **1.50%**, **2.00%**였다. 연결 오류가 난 C의 2회차는 C 표본 12개에서 CPU **10.33%**, 디스크 **2.58%**였다. 마지막 요청이 끝나기 약 11초 전에 이 회차의 C 표본이 끊겼으므로 오류 시점 전체의 자원 사용률은 확인할 수 없다.

이후 원격 C의 포트 접속과 사용자 3 조회 HTTP 200을 다시 확인했다. 원본은 `.local/measurements/shard-offload-20261208-170327/`에 있다. [회차별 응답과 양쪽 자원 집계](measurements/2026-12-08-offload.json)

### 첫 측정 · 앱 PC 자원

작업 19로 05를 원격 C에서 A에 돌려보낸 뒤 작업 20으로 다시 원격 C에 옮겼다. 두 작업 모두 `COMPLETED`였으며 재배치 전후 조회한 주문이 같았다.

| 지표 | 05가 A에 있을 때 | 05가 원격 C에 있을 때 |
| --- | ---: | ---: |
| 사용자 1 p95 · 계속 A (ms) | 29.49 | 44.20 |
| 사용자 3 p95 · 이동 대상 (ms) | 29.52 | 54.34 |
| 전체 평균 응답 시간 (ms) | 14.30 | 27.83 |
| 전체 p95 (ms) | 29.52 | 53.05 |
| 초당 성공 요청 | 249.79 | 249.36 |
| HTTP 200 | 15,000/15,000 | 14,977/15,000 |
| A 컨테이너 평균 CPU | 4.00% | 1.66% |
| 앱 PC 전체 평균 CPU | 43.55% | 48.33% |
| 앱 PC 전체 평균 디스크 사용 시간 비율 | 59.48% | 53.33% |
| C 컨테이너 평균 CPU | 미수집 | 미수집 |
| C PC 전체 평균 CPU | 미수집 | 미수집 |
| C PC 전체 평균 디스크 사용 시간 비율 | 미수집 | 미수집 |

지연 시간은 회차별 HTTP 200 통계 두 개의 중앙값이다. 원격 C 구간의 23건은 부하 생성기의 동시 요청 상한에서 보내지 못한 요청으로, 응답 시간 집계에서 제외했다. 두 구간의 실제 HTTP 오류는 0건이었다. 자원 지표는 예열과 재배치를 제외한 본측정 UTC 시간에 맞춰 표본 평균을 구했다. 앱 PC는 두 구간에서 각각 29개와 30개 표본을 사용했다. 컨테이너 CPU와 디스크 I/O 바이트는 Docker에서, PC 전체 CPU와 디스크 사용 시간은 Windows에서 수집했다. PC 수치에는 Spring Boot와 부하 생성기 등 같은 장비의 작업도 포함된다. [Docker stats](https://docs.docker.com/reference/cli/docker/container/stats/) · [Windows 디스크 카운터](https://learn.microsoft.com/en-us/previous-versions/aa394262(v=vs.85))

이 첫 실행에는 친구 PC의 CPU·디스크 기록이 없다. 두 PC에서 함께 수집한 값은 [연결 회복 후 재측정](#연결-회복-후-재측정)에서 확인할 수 있다.

버킷을 옮긴 뒤 A 컨테이너의 평균 CPU는 **2.34%p 감소**했고, A에 남은 사용자 1의 p95는 **14.71 ms 증가**했다. PostgreSQL의 버퍼 적중 횟수도 A에서 16,162 → 2,864회로 줄고 C에서 6,413 → 33,330회로 늘었다. 이 수치는 DB가 처리한 블록 접근량의 변화다. A의 평균 컨테이너 CPU가 이동 전에도 4% 수준이었으므로, 이번 실행에서 나온 결과는 **A의 DB 작업을 원격 장비로 분담한 것**까지 보여준다. A가 자원 한계에 있을 때의 p95 개선이나 최대 처리량은 이 조건으로 판단하기 어렵다.

원본은 `.local/measurements/shard-offload-20261208-164146/`에 보관한다. `conditions.json`과 `migration-jobs.json`은 실행 조건과 작업 기록, `hot-on-*.json`은 예열과 회차별 요청 결과, `summary.json`은 집계와 UTC 구간, `resource-summary.json`은 자원 표본 집계다.

## 기존 한 PC 실측

2026년 11월 26일 로컬 실험에서 버킷 05를 A에서 C로 옮겼다. 같은 주문 목록을 조회했을 때 전체 p95는 이동 전 29.64 ms, 복사본이 있는 상태에서 29.43 ms, 완료 후 27.57 ms였다. 세 구간의 본측정 3,000건은 모두 HTTP 200이었다.

### 측정 조건

- 한 PC에서 Spring Boot와 PostgreSQL 18 컨테이너 네 개(메타·A·B·C)를 실행했다. 주문 API를 호출해 응답 본문을 끝까지 읽는 데 걸린 시간을 측정했다.
- 사용자 3은 버킷 05의 이동 대상, 사용자 101은 줄곧 B에 있는 버킷 10의 대조군이다. 두 사용자의 주문은 각 한 건이다. 같은 05에 속하는 사용자 10의 주문 100건을 더해 이동 단위를 101건으로 만들었다. 세 구간에서 두 측정 사용자의 주문 목록 전체가 이동 전과 같음을 확인했다.
- 구간마다 예열 40건을 먼저 보냈다. 본측정은 동시 요청 2개, 회당 200건, 5회였다. 매회 난수 시드 42로 같은 사용자 순서를 재생했다. 각 구간에서 사용자 3이 515건, 사용자 101이 485건을 차지했다.
- 복사 구간은 100건과 1건을 복사하고 다음 진행 버튼을 누르기 전이다. A와 C에 각각 101건이 있고, 읽기는 여전히 A가 담당한다. 복사 SQL이 실행되는 순간의 부하는 이 측정에서 제외했다.

### 실측 결과

| 구간 | HTTP 200 | 처리량 (요청/초) | 전체 p50 (ms) | 전체 p95 (ms) | 사용자 3 p95 (ms) | 사용자 101 p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 이동 전 · A 소유 | 1,000/1,000 | 185.83 | 4.97 | 29.64 | 29.15 | 29.63 |
| 복사 직후 · A 소유 | 1,000/1,000 | 181.62 | 5.40 | 29.43 | 28.75 | 29.63 |
| 완료 후 · C 소유 | 1,000/1,000 | 221.74 | 3.62 | 27.57 | 27.07 | 29.46 |

p50은 요청의 절반이, p95는 요청의 95%가 응답을 받은 시간이다. 표의 처리량과 지연 시간은 각 회차에서 구한 값 다섯 개의 중앙값이다. 성공 건수는 다섯 회차의 합계다. 처리량은 이동 전 152.72~198.65, 복사 직후 165.13~233.88, 완료 후 191.40~262.74 요청/초 범위에서 변동했다.

이 실행에서는 완료 후 이동 사용자의 p95가 2.08 ms 줄었고, 같은 B에 머문 사용자의 p95도 0.17 ms 줄었다. 측정 순서는 이동 전부터 완료 후까지 고정됐고 모든 DB가 한 PC의 CPU와 디스크를 공유했다. 별도 장비로 부하가 분산될 때의 효과와 장비 간 통신 비용은 원격 C로 같은 실험을 반복해야 평가할 수 있다.

## A·B, 로컬 C, 원격 C 비교

[세 구성 실측](#2026년-12월-8일-세-구성-실측)을 재현할 때는 같은 주문 데이터와 요청 순서를 사용한다. B에 남는 사용자도 함께 측정한다.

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

### k6를 선택한 이유

재배치 전후에 주문 목록 API가 같은 부하를 받도록 k6의 고정 도착률(`constant-arrival-rate`)을 사용했다. k6는 앞선 요청의 응답을 기다리지 않고 정해진 속도로 조회를 예약한다. 예를 들어 목표가 초당 400건이면 A에 남는 사용자와 C로 옮기는 사용자에게 각각 200건을 배정한다. 이 방식으로 부하가 늘어날 때 어느 사용자부터 p95나 성공률 기준을 놓치는지 확인할 수 있다. [k6 고정 도착률](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-arrival-rate/)

테스트 스크립트는 가상 사용자가 부족해 시작하지 못한 요청도 성공률에 반영한다. 예를 들어 100건을 예약해 95건이 모두 HTTP 200으로 응답하고 5건이 시작되지 않았다면 성공률은 95%다. 스크립트는 사용자별 결과와 측정 시작 시각을 JSON으로 저장한다. 이 시각을 기준으로 별도 수집한 CPU·디스크 표본을 같은 구간에 맞춘다. [측정 스크립트](../scripts/measure-orders-k6.js) · [k6 지표](https://grafana.com/docs/k6/latest/using-k6/metrics/reference/)

### DB 환경 준비와 실행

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

## 한 PC 이동 전후 실험 재현

1. [시연 순서](demo.md#브라우저-재배치)에 따라 A가 버킷 05, B가 버킷 10을 소유하는 개발용 환경에 시연 주문을 먼저 준비한다. 위 데이터 규모를 재현할 때는 사용자 3·101이 각각 한 건, 사용자 10이 총 100건이 되게 준비한다. 마지막 측정까지 다른 주문 생성·수정·삭제와 테스트 실행을 멈춘다.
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
