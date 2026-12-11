# Module 2 PR 평가와 Module 3·4 통합 인계 계획

> **아카이브:** 이 문서는 2026-12-06 당시의 브랜치·PR 통합 계획이다. 통합 완료 후
> 2026-12-11에 역사 기록으로 보관했으며, 현재 상태는 [아카이브 안내](README.md)와
> [Module 2 문서](../module2_preprocessing.md)를 따른다.

## 1. 목적

이 문서는 새 대화에서 다음 작업을 안전하게 이어가기 위한 컨텍스트와 실행 순서를 기록한다.

1. 원격 Module 2 구현 브랜치를 가져와 코드·계약·테스트를 평가한다.
2. 검증된 Module 2를 통합 기준 브랜치에 반영한다.
3. 변경된 모듈 간 데이터 계약에 맞춰 현재 Module 3·4 구현을 수정한다.
4. 여러 seed에서 모든 Module 3 모델 × Module 4 정책 조합을 비교한다.
5. 조합을 임의로 선정하지 않는 종단보고서를 구현한다.

최적 조합의 선정 기준과 최종 선정은 이 계획의 범위가 아니다. 다중 시나리오 결과와 변동성을
확인한 뒤 별도로 결정한다.

## 2. 현재 상태 스냅샷

작성일은 2026-12-06이며, 작업 브랜치는 `feat/integration-algorithm-comparison`이다.

현재 작업 트리에는 Module 2 온라인·전체 lag 피처, Module 3 확장 모델, Module 4 확장 정책과
비교 보고서 관련 변경이 **커밋되지 않은 상태로 함께 존재한다**. 원격 브랜치를 병합하거나
checkout하기 전에 이 변경을 검토하고 사용자 승인 아래 커밋 등으로 보존해야 한다. 임의로
stash, reset 또는 checkout하여 변경을 숨기거나 버리지 않는다.

현재 구현·검증된 주요 범위는 다음과 같다.

- Module 3 모델 5종
  - `rolling-mean-12`
  - `recent-trend`
  - `damped-holt`
  - `poisson-regression`
  - `hist-gradient-boosting-poisson`
- Module 4 배차 정책 2종
  - `nearest-idle`
  - `global-min-cost`
- Module 4 재배치 정책 4종
  - `none`
  - `forecast-surplus-greedy`
  - `forecast-surplus-min-cost-flow`
  - `forecast-mpc-weighted-min-cost-flow`
- 5분마다 관측·예측·계획을 갱신하는 receding-horizon 실행기
- 5개 모델 × 8개 정책의 40개 조합 비교 보고서
- 보고서는 전체 우승자나 잠정 최적 조합을 자동 선정하지 않음
- 전체 테스트 결과: `226 passed`
- 현재 생성 보고서:
  `data/generated/module4_policy_comparison_all_models_no_selection.html`

마지막 확인 시 원격 추적 브랜치에
`origin/feat/module2-preprocessing-pipeline`이 존재했다. 이 정보는 로컬 원격 추적 참조이므로
새 작업 시작 시 반드시 `git fetch --prune origin`으로 갱신한 뒤 실제 PR 브랜치와 대상 브랜치를
다시 확인한다.

## 3. seed와 모듈 책임

현재 공용 명세상 다중 seed 실험의 기본 흐름은 다음과 같다.

```text
Module 2 호출 시나리오 생성(seed)
  → Module 1에서 동일 호출 시나리오 실행
  → Module 2에서 집계·학습 피처·온라인 피처 생성
  → Module 3에서 수요 예측
  → Module 4에서 배차·재배치
  → 지표 수집과 종단 집계
```

- Module 2는 명시적인 seed로 재현 가능한 호출 시나리오를 생성한다.
- Module 1은 전달받은 호출을 시뮬레이션하고 상태·이벤트·지표를 만든다.
- Module 2는 Module 1 입력 또는 관측 이력에서 5분 집계와 예측 피처를 만든다.
- 한 seed 안에서는 40개 조합 모두 같은 호출, 초기 차량 상태, 도시 설정과 평가 시간을 사용한다.
- 호출 생성 seed와 모델·알고리즘 내부 난수 seed는 의미가 다르므로 별도 필드로 관리한다.
- 현재 정책과 기준 예측기가 결정론적이더라도 보고서에는 사용한 seed를 명시한다.

Module 1이 자체 개발 화면용 난수 호출을 만들 수 있더라도, 공정한 학습·평가 시나리오의 단일
생산자는 Module 2로 유지한다.

## 4. 작업 원칙과 병합 순서

### 단계 0. 현재 Module 3·4 작업 보존

1. `git status --short`와 변경 파일을 다시 확인한다.
2. Module 2와 겹치는 로컬 변경을 별도로 식별한다.
3. 테스트 결과와 생성물 제외 여부를 확인한다.
4. 사용자가 승인한 경우에만 현재 변경을 목적에 맞는 커밋으로 보존한다.

현재 변경이 보존되기 전에는 원격 Module 2 브랜치를 현재 작업 트리에 직접 병합하지 않는다.

### 단계 1. 원격 Module 2 브랜치 읽기 전용 평가

원격 정보를 갱신한 뒤 곧바로 병합하지 않고 차이부터 검사한다.

```powershell
git fetch --prune origin
git log --oneline --decorate --graph origin/develop..origin/feat/module2-preprocessing-pipeline
git diff --stat origin/develop...origin/feat/module2-preprocessing-pipeline
git diff --name-status origin/develop...origin/feat/module2-preprocessing-pipeline
```

PR의 실제 대상이 `develop`인지 GitHub PR 정보 또는 커밋 관계로 확인한다. 원격 브랜치 테스트는
현재 미커밋 작업을 건드리지 않는 별도 worktree나 깨끗한 검토 환경에서 수행한다. worktree 생성,
브랜치 checkout, 커밋과 병합은 Git 상태를 변경하므로 실행 전에 사용자 승인을 받는다.

### 단계 2. Module 2 평가 통과 조건

다음 항목을 코드, 문서와 테스트에서 함께 확인한다.

#### 시나리오 생성과 Module 1 호환성

- `schema_version: "0.1"` 호출 JSON을 생산하는가
- `call_id`, `requested_at_seconds`, `origin`, `destination` 계약을 지키는가
- 같은 seed와 설정으로 동일 결과가 나오는가
- 다른 seed가 실제로 다른 호출 시나리오를 만드는가
- 출발지와 목적지가 유효한 도시 좌표이고 필요한 경우 서로 다른가
- 호출 시각이 증가하며 tick·시뮬레이션 시간 규칙을 지키는가
- 미래 호출이 Module 1 관측이나 정책 입력으로 누출되지 않는가
- 기존 출력 파일을 임의로 덮어쓰지 않는가

#### 집계와 학습 데이터

- 수요를 출발 구역별 호출 발생 건수로 집계하는가
- 300초 구간과 `zone-x-y` 9개 구역을 일관되게 사용하는가
- 완전 수집 0건과 수집 누락을 구분하는가
- `coverage.csv`의 범위·중복·완료 여부를 검증하는가
- 피처가 예측 시점 이전의 완료된 구간만 사용하는가
- `target_1`~`target_6`가 미래 30분의 비누적 5분 수요인가
- Train·Validation·Test가 시간순으로 분리되고 타깃이 경계를 넘지 않는가
- `source_kind`, 예측 시각, 구역과 시간 단위가 계약과 일치하는가

#### 현재 Module 3과의 핵심 호환성

현재 확장된 Module 3 전체 모델 보고서는 연속된 `lag_1`~`lag_12`를 요구한다. 기존 공용 계약의
기본 CSV는 `lag_1`, `lag_2`, `lag_3`, `lag_6`, `lag_12`만 정의하므로 다음을 확인해야 한다.

- 원격 Module 2가 `lag_1`~`lag_12` 전체 생성 옵션을 제공하는가
- 제공하지 않으면 현재 로컬 `--full-lags` 구현과 원격 구현을 어떻게 통합할 것인가
- 기본 희소 lag 출력의 하위 호환성을 유지할 것인가
- 전체 lag 스키마와 열 순서를 어떤 공용 계약 버전으로 확정할 것인가
- 오프라인 학습 행과 온라인 피처가 동일한 lag 의미를 사용하는가

일부 lag를 rolling mean으로 추정하거나 누락값을 임의 보간하여 호환시키지 않는다.

#### 품질과 재현성

- 잘못된 입력을 조용히 보정하지 않고 구체적인 오류를 반환하는가
- CLI, 설정, 출력 경로와 재생성 명령이 문서화됐는가
- Module 2 단위·계약·통합 테스트가 통과하는가
- 전체 프로젝트 테스트에서 기존 Module 1 계약을 깨지 않는가
- 생성물과 대용량 결과가 `.gitignore` 규칙을 지키는가

평가 결과는 `통과`, `수정 후 통과`, `병합 보류` 중 하나로 결론 내리고 근거와 수정 필요 파일을
기록한다.

### 단계 3. Module 2 통합

Module 2 평가가 끝난 뒤 다음 순서로 통합한다.

1. 검증된 Module 2 PR을 `develop`에 merge commit 방식으로 반영한다.
2. 현재 Module 3·4 작업 브랜치에 갱신된 `develop`을 반영한다.
3. 충돌은 원격 Module 2 또는 현재 로컬 구현 중 하나를 통째로 선택하지 않고 계약 의미별로 해결한다.
4. 특히 `module2_preprocessing/dataset.py`, `module2_preprocessing/inference.py`, Module 2 문서와
   계약 테스트의 중복 구현을 비교한다.
5. 생산자(Module 2), 소비자(Module 3·4), 공용 계약과 테스트를 같은 변경에서 맞춘다.

Module 2와의 호환성 수정 및 전체 검증이 끝나기 전에 현재 Module 3·4 구현을 `develop`에 먼저
병합하지 않는다.

## 5. Module 3·4 수정 점검표

### Module 3

- Module 2의 최종 CSV 열과 형식을 `load_model_rows()`가 그대로 읽는가
- 모델별 필수 lag와 피처 검증이 계약과 일치하는가
- Train으로 적합하고 Validation으로 모델·하이퍼파라미터를 선택하는가
- Test가 선택 과정에 사용되지 않는가
- 온라인 9개 구역 피처가 오프라인 학습 피처와 같은 의미인가
- 예측 출력이 `module3-forecast-0.1` 또는 확정된 확장 계약을 지키는가
- 모델 artifact의 Python·scikit-learn·joblib 버전 검증이 유지되는가

### Module 4

- Module 3의 9개 구역 × H1~H6 예측을 변환 없이 소비하는가
- 300초마다 현재 관측으로 예측을 새로 만들고 재계획하는가
- 원래 예측의 H2를 다음 시점 H1로 이름만 바꿔 재사용하지 않는가
- 2개 배차 × 4개 재배치 정책이 모든 Module 3 모델과 실행되는가
- 각 조합이 같은 seed의 동일한 시작 상태와 호출 목록을 사용하는가
- 보고서가 40개 조합을 누락 없이 보여주는가
- 보고서가 전체 우승자 또는 잠정 최적 조합을 자동 선정하지 않는가

## 6. 다중 seed 평가 설계

### 실험 단위

하나의 실행 키는 최소한 다음 값을 가져야 한다.

```text
scenario_seed
model_id
dispatch_strategy
reposition_strategy
scenario_config_id
simulation_config_id
dataset_version
forecast_contract_version
plan_contract_version
```

각 `scenario_seed`에 대해 40개 조합을 모두 실행한다. 실행 순서가 결과에 영향을 주지 않도록
각 조합은 같은 초기 snapshot 또는 새 Simulation 인스턴스에서 시작한다.

### seed 집합

- seed 개수와 값은 결과를 보기 전에 설정 파일에 고정한다.
- 개발용 소규모 seed와 최종 Validation seed를 구분한다.
- 최종 Test seed는 모델·정책·평가 기준이 고정된 뒤 한 번만 사용한다.
- 호출량이 지나치게 작거나 모든 seed가 거의 같은 패턴이 되지 않도록 분포를 먼저 진단한다.
- seed별 실패나 무효 실행을 평균에서 조용히 제외하지 않는다.

### 저장할 결과

- seed별 40개 조합 원시 지표
- 완료·미처리 호출 수
- 평균·최대 대기시간과 가능한 경우 중앙값·상위 백분위수
- 픽업·재배치·전체 공차 시간과 거리
- 재배치 횟수와 거부된 명령 수
- `none` 대비 대기시간 절감과 재배치 비용
- 실행 실패 여부와 원인
- 재현에 필요한 설정·계약·코드 식별 정보

## 7. 종단보고서 구현 범위

종단보고서는 다음 네 층으로 구성한다.

1. 데이터와 재현성
   - seed 목록, 시나리오 설정, 데이터 분할, 호출량 분포, 계약 버전
2. Module 3 비교
   - 모델별 Validation/Test 예측 지표와 horizon·구역별 오차
3. Module 4 전체 조합 비교
   - 각 seed의 40개 결과와 조합별 평균·표준편차·중앙값·최악값·실패 횟수
4. 종단 서비스·효율 지표
   - 대기시간, 처리량, 공차 시간·거리, 실차율과 재배치 비용의 trade-off

보고서는 지표별 최솟값·최댓값을 강조할 수 있지만 이를 전체 최적 조합으로 표시하지 않는다.
최종 선정 기능은 사용자가 다음 사항을 별도로 확정한 뒤 추가한다.

- 최우선 목표 지표
- 서비스 품질 제한 조건
- 효율 지표의 허용 trade-off
- seed 간 안정성을 반영하는 방식
- 동률 처리 방식

## 8. 필수 검증

최소 검증 순서는 다음과 같다.

1. Module 2 단위 테스트
2. Module 1↔2 계약·통합 테스트
3. Module 2↔3 오프라인 및 온라인 피처 계약 테스트
4. Module 3↔4 예측·계획 계약 테스트
5. 단일 seed의 40개 조합 smoke test
6. 여러 seed의 결정론·공정성 테스트
7. 전체 `pytest`
8. 실제 생성 HTML의 40개 조합, seed 집계와 선정 필드 부재 확인
9. `git diff --check`

## 9. 완료 조건

- 원격 Module 2 브랜치 평가 결과와 병합 가능 여부가 문서화됨
- Module 2의 최종 시나리오·피처 계약이 공용 문서와 테스트에 반영됨
- Module 3·4가 최종 계약을 직접 소비하며 임시 변환이나 누락 보간이 없음
- 같은 seed에서 모든 40개 조합이 동일 조건으로 실행됨
- 여러 seed의 원시 결과와 집계 결과가 재현 가능함
- 종단보고서가 Module 3, Module 4와 전체 흐름을 구분하여 보여줌
- 종단보고서가 아직 합의되지 않은 최적 조합을 임의로 선정하지 않음
- 전체 테스트가 통과함

## 10. 새 대화 시작 문구

새 대화에서는 다음처럼 요청한다.

```text
docs/archive/module2_pr_module34_integration_handoff.md를 읽고 작업을 이어가 줘.
먼저 현재 작업 트리를 보존한 상태에서 원격 정보를 fetch하고,
origin/feat/module2-preprocessing-pipeline을 develop 기준으로 읽기 전용 평가해 줘.
아직 checkout, 병합, 커밋, push는 하지 말고 코드·계약·테스트 차이와
Module 3·4 호환성 문제를 보고해 줘.
```

첫 평가 보고를 확인한 뒤 브랜치 보존·병합과 호환성 수정 단계를 별도로 승인한다.
