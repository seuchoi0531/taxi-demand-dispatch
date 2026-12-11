# Module 3 수요 예측 알고리즘 확장 계획

> **아카이브:** 이 문서는 확장 구현 전후의 계획과 인계 내용을 보존한다. 2026-12-11부터
> 현재 기능의 기준 문서가 아니며, 현재 상태는 [아카이브 안내](README.md)와
> [Module 3 문서](../module3_prediction.md)를 따른다.

이 문서는 초기 MVP 이후 Module 3의 구역별 수요 예측 알고리즘을 확장하고 비교하기 위한
다음 작업 인계 문서다. 현재 구현과 확장 계획을 구분하며, 아직 합의되지 않은 계약·의존성을
구현된 프로젝트 표준으로 취급하지 않는다.

작성 기준일은 2026년 12월 4일이다. 목표일은 아직 정하지 않았으며, 일정이 합의되면
`project_schedule.md`에 기록한다. 배차·재배치 확장은 `module4_dispatch_extension_plan.md`에서 관리한다.

## 1. 목표와 완료 조건

최종 발표에서 다음 내용을 설명하고 재현할 수 있어야 한다.

- 과거 60분으로 향후 30분의 구역별 호출 수요를 예측하는 원리
- 각 예측 알고리즘의 선택 이유와 기준 방식보다 나아지거나 나빠진 조건
- 안정·추세·핫스폿 이동·돌발·무작위 시나리오와 여러 seed에서의 성능
- 예측 오차가 Module 4의 운행 결과에 미치는 영향

완료 조건은 다음과 같다.

1. 기존 2개 기준 방식과 신규 3개 알고리즘을 같은 입력·분할·지표로 비교할 수 있다.
2. 미래 정보 유출 없이 H1~H6 예측과 horizon별 평가를 수행한다.
3. 시나리오·seed별 결과와 평균·분산을 재현 가능한 보고서로 만든다.
4. 선택한 모델과 Module 4에 전달하는 출력이 공용 계약을 따른다.
5. 최종 보고서에 알고리즘의 원리, 선택 근거, 한계와 성능 역전 조건을 기록한다.

## 2. 현재 구현

현재 입력은 구역별 과거 60분을 5분 간격으로 집계한 피처이며, 향후 30분을
5분 간격의 `target_1`~`target_6`으로 평가한다.

| 구분 | 이름 | 원리 |
|---|---|---|
| 기준 | `rolling-mean-12` | 직전 60분 평균을 H1~H6에 동일하게 사용 |
| 휴리스틱 | `recent-trend` | `lag_1` 수준과 `(lag_1-lag_6)/5` 추세의 절반을 horizon별로 반영 |

두 방식 모두 학습된 모델이 아니다. 규칙 또는 통계적 기준 예측기라고 부르는 편이 정확하다.
현재 기본값은 `recent-trend`이며 출력 계약은 `module3-forecast-0.1`이다.

### 2026-12-04 구현 진행 상태

사용자가 Module 3·4 담당 범위의 추천안을 승인하여 다음 항목을 구현했다.

- 기존 `0.1` 예측 API와 `recent-trend` 기본값을 유지하는 공통 Predictor 확장 계층
- 직접 구현한 Damped Holt 식과 Validation 기반 `alpha`, `beta`, `phi` 선택
- 모든 구역이 공유하는 horizon별 Poisson regression 및 Histogram Gradient Boosting 모델 6개
- Validation 전체 MAE 기반 선택, horizon별 MAE, mean Poisson deviance와 예측 시간 평가
- 명시적 artifact 저장·로드, JSON manifest, `train/evaluate/predict/report` CLI
- `module3-forecast-0.2` schema와 Module 4의 `0.1`·`0.2` 동시 수용

Poisson과 Histogram Gradient Boosting은 현재 Module 2 행으로 학습할 수 있다.
Damped Holt 구현과 단위 테스트는 완료했지만 공개 CSV·온라인 연결은 Module 2가 연속
`lag_1`~`lag_12`를 제공할 때까지 대기한다. 시나리오·seed별 반복 평가와 최종 모델 선택도
Module 2의 manifest·분할 입력이 확정된 뒤 진행한다. 누락 lag나 실험 메타데이터를
Module 3이 추측하여 채우지 않는다.

## 3. 추가할 알고리즘

기존 2개 방식을 기준선으로 유지하고 다음 3개를 추가한다. 최종 비교 대상은 총 5개다.

| 우선순위 | 알고리즘 | 구현 방향 | 선택 이유 |
|---|---|---|---|
| 1 | Damped Holt | 구역별 level·trend를 적합하고 감쇠된 추세로 H1~H6 예측 | 평균·단순 추세보다 체계적인 고전 시계열 기준선이며 먼 horizon의 추세 폭주를 줄임 |
| 2 | Poisson regression | `PoissonRegressor` 계열의 H1~H6용 direct model 6개를 각각 학습 | 호출 수는 0 이상의 count이고 계수 해석이 가능하여 피처 영향 설명에 적합 |
| 3 | Histogram Gradient Boosting with Poisson loss | `HistGradientBoostingRegressor(loss="poisson")` 계열의 H1~H6용 direct model 6개를 각각 학습 | 비선형 관계와 피처 상호작용을 학습하면서 딥러닝보다 데이터·구현 부담이 작음 |

`direct model`은 H1 예측을 다시 H2의 입력으로 사용하는 재귀 방식이 아니라 각 horizon의
타깃을 직접 학습하는 방식이다. horizon별 오차 누적을 줄이고 H1~H6 성능 차이를 명확히
비교할 수 있다.

## 4. 입력과 계약 보완

- Damped Holt에는 직전 12개 구간의 연속된 구역별 수요 계열이 필요하다.
- 현재 행에는 `lag_1`, `lag_2`, `lag_3`, `lag_6`, `lag_12`만 있으므로
  `lag_1`~`lag_12` 전체를 추가할지 별도 연속 시계열 구조를 제공할지 합의해야 한다.
- 완료된 무호출 구간은 0으로 보존하고 수집 누락과 구분한다.
- `source_kind`, 시나리오 종류·ID와 seed는 실험 메타데이터이며 예측 피처로 자동 사용하지 않는다.
- Module 3은 Module 2가 제공하는 전처리 결과만 소비한다. Module 1의 전체 호출 파일이나
  예측 시각 이후 실제 호출을 직접 읽어서는 안 된다.
- 신규 모델 식별자를 수용하도록 `module3-forecast` 계약과 JSON schema의 버전 변경 여부를 결정한다.

## 5. 학습과 평가 원칙

- Train/Validation/Test는 시간 순서를 지키고 미래 타깃이 분할 경계를 넘는 행을 제외한다.
- 같은 시나리오의 거의 동일한 인접 구간이 임의 분할로 Train과 Test에 섞이지 않도록 한다.
- 하이퍼파라미터와 기본 모델은 Validation으로 선택하고 Test는 최종 비교에만 사용한다.
- 모든 예측은 유한한 0 이상 값이며 같은 출력 경계로 Module 4에 전달한다.
- 전체 및 H1~H6별 MAE, Poisson deviance, 학습 시간과 예측 시간을 기록한다.
- 단일 결과가 아니라 시나리오별 여러 seed의 평균·표준편차 또는 신뢰구간과 승률을 보고한다.

## 6. 평가 시나리오

| 시나리오 | 규칙 | 확인 목적 |
|---|---|---|
| 안정 | 평균 수요와 구역 분포가 거의 유지됨 | 수준 추정과 기준선 성능 |
| 추세 | 전체 또는 특정 구역 수요가 점진적으로 증가·감소함 | 추세 추종 성능 |
| 핫스폿 이동 | 높은 수요 구역이 시간에 따라 이동함 | 시공간 변화 대응 |
| 돌발 | 평소 패턴과 다른 급증·급감이 짧게 발생함 | 규칙이 깨질 때의 반응과 한계 |
| 무작위 | 뚜렷한 시간 규칙이 약함 | 예측 불가능성에 대한 대조 조건 |

과거 60분으로 미래 30분을 예측하려면 안정·추세·핫스폿 이동 시나리오에는 학습 가능한
시간적 규칙이 있어야 한다. 돌발·무작위 시나리오는 규칙이 약하거나 깨지는 조건에서 모델의
한계를 확인하는 용도다. “머신러닝이 항상 우수하다”는 결론을 전제로 시나리오를 만들지 않는다.

## 7. 이번 확장에서 제외하는 알고리즘

- SARIMAX, Negative Binomial과 zero-inflated count model
- LightGBM, XGBoost와 딥러닝 시계열 모델

현재 데이터 규모, 설명 가능성, 구현·튜닝 비용과 비교 대상의 중복을 고려한 범위 결정이다.
반복 실험에서 명확한 한계가 발견되고 일정이 허용될 때 별도 결정으로 재검토한다.

## 8. 구현 전에 확정할 사항

1. Damped Holt용 연속 12구간 입력 구조 — Module 3은 전체 lag 행을 받기로 결정, Module 2 인계 대기
2. 시나리오 종류·ID·seed를 기록할 manifest 또는 sidecar 형식 — Module 2 협의 대기
3. `scikit-learn`, Holt 구현 라이브러리의 선택·버전·라이선스 — `scikit-learn` 1.9 계열과 직접 Holt 구현으로 확정
4. 학습 명령, 모델 artifact의 저장 위치·형식과 `.gitignore` 처리 — `data/generated/module3/`, joblib와 JSON manifest로 확정
5. 신규 모델 식별자와 계약 버전, 기존 `0.1` 호환 방식 — `0.2` 추가와 `0.1` 병행으로 확정
6. 시나리오 단위 분리와 시간순 분리를 함께 적용하는 정확한 규칙 — Module 2 협의 대기

확정 결과는 `project_decisions.md`에 근거와 영향 범위를 기록한다. 입력 필드가 바뀌면
Module 2 담당자와 협의하여 `contracts/common_contracts.md`, JSON schema와 계약 테스트를 함께 수정한다.

## 9. 우선순위와 다음 작업

| 우선순위 | 작업 | 완료 기준 |
|---|---|---|
| P0 | 입력·의존성·계약 결정 | 결정 기록과 Module 2 영향 범위가 합의됨 |
| P1 | 공통 예측기·학습 인터페이스 | 기존 2개 방식의 동작과 출력 호환 유지 |
| P2 | 신규 3개 알고리즘 구현 | 단위·누출 방지·재현성 테스트 통과 |
| P3 | 반복 평가 실행기와 보고서 | 시나리오·seed·horizon별 결과 생성 |
| P4 | 모델 선택과 Module 4 인계 | 선택 근거와 출력 계약 검증 완료 |

새 채팅에서는 이 문서를 먼저 읽고 P0부터 시작한다. Module 3 작업을 별도 브랜치로 나누면
권장 이름은 `feat/module3-prediction-models`이며 실제 생성 전 최신 `develop`을 확인한다.

## 10. 관련 단일 원본 문서

- `common_project_spec.md`
- `contracts/common_contracts.md`
- `testing_and_evaluation.md`
- `project_decisions.md`
- `project_schedule.md`
- `module3_prediction.md`
- `module4_dispatch_extension_plan.md`

## 11. 다른 작업영역 인계 요청

다음은 Module 3 P3·P4를 완료하기 위해 필요한 Module 2 인계이며 이 작업에서는
Module 2 코드를 수정하지 않는다.

### 필수 입력 보완

- 오프라인 `train.csv`, `validation.csv`, `test.csv`와 온라인 추론 행에
  `lag_1`~`lag_12`를 빠짐없이 같은 의미와 순서로 제공한다.
- 각 lag는 완료된 5분 구간의 0 이상 정수 호출 수다. 미완료·누락 구간은 0으로 바꾸지 않고
  해당 학습 행을 제외하거나 온라인 입력을 오류로 처리한다.
- 기존 일부 lag 계약을 바로 덮어쓰지 않고 Module 2 학습 행 JSON schema의 버전과
  Module 3 전환 방법을 함께 결정한다.
- Module 3은 새 전체 lag 행을 이미 엄격하게 검증할 수 있지만, 공용 Module 2 계약이
  확정되기 전에는 이를 Module 2의 현재 출력이라고 문서화하지 않는다.

### 반복 실험 manifest 제안

시나리오 실행마다 다음 메타데이터를 JSON manifest 또는 동등한 sidecar로 제공하는 방안을
Module 2 담당자와 협의한다.

- `scenario_type`: `stable`, `trend`, `moving_hotspot`, `shock`, `random`
- `scenario_id`, `seed`와 재현 가능한 생성 설정
- 관측 시작·종료 시각, 5분 구간과 coverage 근거
- 호출 시나리오, dataset 디렉터리와 품질 보고서의 상대 경로
- 사용한 분할과 각 분할에 포함된 실행 ID

위 값은 실험 집계와 재현 메타데이터이며 Module 3 학습 피처로 사용하지 않는다.

### 별도 합의가 필요한 분할 규칙

현재 공용 계약의 단일 시계열 70/15/15 시간 분할과 여러 시나리오·seed 실행 단위 분할을
어떻게 결합할지는 아직 확정하지 않았다. Module 3은 같은 실행의 인접 행이 임의로
Train과 Test에 섞이는 방식은 받지 않는다. 실행 전체를 한 분할에 배정하는 group split과
각 실행 내부의 시간순 분할 중 어느 방식을 사용할지, 시나리오마다 Train·Validation·Test에
필요한 최소 seed 수와 함께 결정해야 한다.
