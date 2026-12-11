# Module 4 배차와 재배치 계획

Module 4는 현재 관측만 사용하는 결정적 기준 배차와 Module 3 예측을 사용하는 재배치
계획을 제공한다. 정책은 순수 함수이며 시뮬레이션 상태를 직접 변경하지 않는다.

```python
from module4_dispatch import build_plan

plan = build_plan(
    simulation.observe(),
    block_size_m=simulation.config.block_size_m,
)
for command in plan["commands"]:
    simulation.apply_command(command)
```

예측 기반 계획은 같은 계약 버전·예측 시각·모델을 사용하는 9개 구역 예측을 전달한다.
기존 `module3-forecast-0.1`의 두 기준 모델과 `module3-forecast-0.2`의
`damped-holt`, `poisson-regression`, `hist-gradient-boosting-poisson`을 수용한다.
두 계약 버전의 예측을 한 계획에 섞으면 오류로 거부한다.

```python
plan = build_plan(
    simulation.observe(),
    block_size_m=simulation.config.block_size_m,
    forecasts=zone_forecasts,
    dispatch_strategy="global-min-cost",
    reposition_strategy="forecast-surplus-min-cost-flow",
)
```

## 정책

- `dispatch_strategy="nearest-idle"`은 오래 기다린 호출부터 현재 도로 거리가 가장 가까운
  idle 택시를 선택한다.
- `dispatch_strategy="global-min-cost"`는 idle 택시 수만큼 FIFO 우선 호출을 먼저 고른 뒤
  Hungarian 방식의 일대일 배정으로 전체 픽업 비용 합을 최소화한다.
- `reposition_strategy="none"`은 재배치하지 않는다.
- `reposition_strategy="forecast-surplus-greedy"`는 부족량이 큰 구역부터 가까운 잉여 택시를
  탐욕적으로 이동한다.
- `reposition_strategy="forecast-surplus-min-cost-flow"`는 공급·부족 한도를 지키면서 이동 가능한
  최대 대수의 총 재배치 비용을 최소화한다.
- `reposition_strategy="forecast-mpc-weighted-min-cost-flow"`는 H1~H6에 `6:5:4:3:2:1`
  가중치를 둔 수요를 사용해 최소비용 흐름 재배치를 계산한다. 현재 경계의 명령만 실행하고
  5분 뒤 새 관측으로 다시 푸는 `MPC-style` 정책이다.
- 호출·거리 동률은 ID 순으로 해결하므로 같은 입력은 같은 명령을 만든다.
- `forecast-surplus-*`는 첫 5분 horizon의 구역별 수요 올림값을 필요 택시 수로 사용한다.
- MPC형 정책은 30분 전체 예측을 반영하지만 미래 차량 상태까지 시간축 제약으로 최적화하는
  완전한 동역학 MPC는 아니다.
- 배차 후에도 남는 택시 중 현재 구역 필요량을 초과한 택시만 부족 구역으로 옮긴다.
- 정책은 관측에 없는 미래 호출이나 이후 horizon의 실제 수요를 참조하지 않는다.

전략 인자를 생략하면 기존 동작과 `module4-plan-0.1` 출력을 그대로 유지한다. 새 전역 전략을
선택한 계획은 `module4-plan-0.2`를 반환한다. `commands`는 실행용이며
`decisions`는 같은 순서로 대기 시간, 픽업 거리, 출발·목적 구역, 예측 수요와
재배치 거리 등 선택 근거를 기록한다. 입력 객체는 변경하지 않는다. 잘못된 관측,
불완전한 9개 구역 예측 또는 관측과 시각이 다른 예측은 `ValueError`로 거부한다.

기본 비용은 현재 장애물 없는 3×3 도로의 Manhattan 거리다. 장애물 경로 비용을 연결할 때는
`cost_provider(taxi, destination, block_size_m)`을 전달할 수 있다. 유한한 0 이상 비용을
반환해야 하며 `None`은 도달 불가능한 경로를 뜻한다. 배차와 재배치는 같은 비용 제공자를 쓴다.

## 5분 반복 예측과 재계획

`build_plan()`은 한 시점의 순수 계획 함수다. Module 1~4 실험에서 5분 반복 실행이 필요하면
공용 실험 실행기를 사용한다.

```python
from scripts.receding_horizon import run_receding_horizon

result = run_receding_horizon(
    simulation,
    end_time_seconds=simulation.time_seconds + 1800,
    forecast_provider=forecast_provider,
    dispatch_strategy="global-min-cost",
    reposition_strategy="forecast-mpc-weighted-min-cost-flow",
)
```

실행기는 300초 경계마다 `forecast_provider(current_observation)`을 호출해 예측과 재배치를
새로 만들고, 경계 사이에는 1초마다 새 waiting 호출을 배차한다. 반환값의 `replans`에는
재계획 시각, H1과 H1~H6 전체 예측, 실행 계획이 기록된다.

## 전체 모델·정책 조합 비교 보고서

Module 4 보고서는 Module 3 예측 알고리즘 5종 × 배차 2종 × 재배치 4종의 모든 40개 조합을 동일한
30분 합성 Validation 시나리오에서 실행한다. 5분마다 현재 관측으로 Module 3 예측을 다시
만들고 Module 4 재배치를 재계획한다. 학습 모델의 설정은 Train·Validation으로만 선택하며
Test 데이터는 이 보고서에서 사용하지 않는다.

```powershell
python -m module4_dispatch.comparison_report `
  --train data/generated/module2_dataset/train.csv `
  --validation data/generated/module2_dataset/validation.csv `
  --output data/generated/module4_policy_comparison.html
```

입력 CSV는 `lag_1`~`lag_12` 전체가 필요하다. Module 2 데이터셋 생성 시 `--full-lags`를
사용한다. 보고서는 모델별 8개 정책 표, 6회의 재계획 기록, 완료·미처리 호출 수,
평균·최대·전체 대기시간, 픽업·재배치·공차 거리와 상태별 시간을 함께 표시한다.
`none` 대비 절약한 대기시간/재배치 km도 재배치 효율로 기록한다.

이 보고서는 전체 우승 조합이나 잠정 최적 조합을 선정하지 않는다. 각 알고리즘·정책 조합의 지표를
동일한 조건에서 모두 보여주는 것이 목적이다. 사용자는 적용할 수요 시나리오와 평가 목적에 따라
서비스 성과, 대기시간, 공차시간·거리와 재배치 비용을 함께 확인해 정책을 선택한다.
기존 파일은 덮어쓰지 않고 `_2`, `_3` 접미사를 붙인다.

## 현재 통합 제한

`dispatch`와 `reposition` 명령은 모두 `Simulation.apply_command()`로 변환 없이 실행한다.
재배치 실행은 공용 계약 9절을 따르며 외부 정책 사용 시 개발용 자동 배차를 끈다.
Module 2 온라인 피처도 구현되어 Module 3에 전달할 수 있다.

단일 합성 시나리오 비교 실행기는 Module 3 기준 알고리즘 또는 명시한 학습 artifact와 선택한
Module 4 전략을 연결한다. 전체 조합 보고서는 40개 조합을 비교하고, 발표용 보고서는 HGB와
seed 44를 고정하여 7개 시나리오의 정책 8종을 Test 창에서 설명용으로 비교한다. 이 결과는
상황별 선택 근거이며 보편적인 단일 정책을 정하기 위한 순위가 아니다. 장애물 비용 평가는 현재
완료 범위에 포함하지 않는다. 총 공차시간은 모든 택시의
`idle_seconds + pickup_seconds + reposition_seconds` 합계로 계산한다.

통합 당시의 검증 범위, 시각화 계획과 담당자 인계 내용은
[Module 4 검증·시각화 및 인계 가이드](archive/module4_integration_handoff.md)에 역사 기록으로
보존한다. 현재 검증 기준은 [공통 테스트·평가 기준](testing_and_evaluation.md)과
[통합 검증 체크리스트](integration_validation_checklist.md)를 따른다.
