# Module 2 데이터 처리

첫 구현은 Module 1의 기존 호출 입력 계약을 사용하는 재현 가능한 유한 시나리오 생성기다.
실제 수요를 재현하는 모델이 아닌 통합·회귀 테스트용 합성 데이터다.
필드·좌표·시간 의미는 [공용 계약](contracts/common_contracts.md#호출-입력module-2--module-1)을 따른다.

## 시나리오 생성

저장소 루트에서 Python 3.13으로 실행한다. 추가 의존성은 없다.

```powershell
.\.venv\Scripts\python.exe -m module2_preprocessing --config configs/module2_scenario.toml --simulation-config configs/module1_demo.toml --output data/generated/module2_calls.json
.\.venv\Scripts\python.exe -m module1_simulation --config configs/module1_demo.toml --scenario data/generated/module2_calls.json
.\.venv\Scripts\python.exe -m pytest
```

`data/generated/`는 Git에서 제외한다. 출력 파일이 이미 있으면 덮어쓰지 않고 실패한다.
생성 파일은 Module 1이 읽는 호출 JSON이며 메타데이터 필드를 추가하지 않는다.
재현 시 사용한 TOML 설정과 코드 버전을 함께 보존해야 한다.

`--simulation-config`를 지정하면 Module 1 공개 설정 로더에서 `tick_seconds`를 읽는다.
이 경우 생성 설정의 `tick_seconds`는 생략할 수 있으며, 둘 다 지정하면 값이 같아야 한다.
시나리오를 재생할 때도 같은 Module 1 설정 파일을 사용한다.

`generate_scenario(*, seed, call_count, start_seconds, interval_seconds, tick_seconds)`를
패키지의 공개 진입점으로 제공한다. 모든 인자는 필수다.
`tick_seconds`는 실행할 Module 1 설정과 같아야 한다.
호출 수는 0 이상 정수이며 시작 시각은 0 이상, 간격·tick은 양수다.
시작 시각과 간격은 tick에 정렬되어야 한다. 잘못된 값은 `ValueError`로 거부한다.

호출은 일정 간격으로 생성하며 전용 `random.Random(seed)`로 각 교차로를 균등 추출한다.
출발지와 목적지는 서로 다르게 선택한다. 동일 시드·설정은 같은 순서의 호출을 만든다.
이 선택은 Module 2 생성기 한정이며 현실 수요 분포나 프로젝트 공통 수요 정책으로 확정하지 않는다.
구역별 균등 분포도 의미하지 않는다. 외곽 교차로의 구역 귀속 규칙 때문이다.
전역 난수 상태와 Module 1 런타임 호출 생성 규칙을 사용하지 않는다.

### 변동 수요 평가 시나리오

Module 3·4 비교용 생성기는 5분 단위 `stable`, `trend`, `moving_hotspot`, `shock`,
`random`을 지원한다. 기존 일정 간격 생성기와 호출 JSON 계약은 유지한다.

```powershell
.\.venv\Scripts\python.exe -m module2_preprocessing pattern --config configs/module2_pattern_scenario.toml --simulation-config configs/module1_demo.toml --output data/generated/module2_pattern
.\.venv\Scripts\python.exe -m module2_preprocessing dataset --calls data/generated/module2_pattern/calls.json --coverage data/generated/module2_pattern/coverage.csv --start-seconds 0 --end-seconds 86400 --tick-seconds 0.05 --source-kind synthetic --coverage-evidence "data/generated/module2_pattern/manifest.json" --full-lags --output data/generated/module2_pattern_dataset
```

출력은 기존 계약의 `calls.json`, 전 구간 생성 완료를 기록한 `coverage.csv`, 종류·seed·범위·호출 수를
기록한 `manifest.json`이다. `trend` 설정은 `trend_direction="increase"` 또는 `"decrease"`,
`shock`은 `shock_direction="spike"` 또는 `"drop"`을 추가한다. 같은 설정과 seed는 같은 묶음을
만든다. `shock`은 시간순 Train/Validation/Test 각 구간에 짧게 나타나며 manifest 값은
학습 피처로 사용하지 않는다.

## 학습 데이터셋 생성

처리 의미와 출력 열·JSON 스키마는 [공용 계약 7절](contracts/common_contracts.md#7-module-2--module-3-데이터-처리-기준)이 단일 원본이다.
Module 1 호출 JSON을 변경하지 않으며 새 라이브러리를 사용하지 않는다.

먼저 전체 관측 기간과 실제 수집 기록을 확인한다. 다음 예시는 24시간 관측 범위다.
마지막 호출 시각을 관측 종료 시각으로 추측하면 안 된다.

```powershell
.\.venv\Scripts\python.exe -m module2_preprocessing dataset --coverage-template --start-seconds 0 --end-seconds 86400 --output data/generated/coverage.csv
```

생성 템플릿은 모든 셀이 false다. 수집 로그 또는 완결된 합성 시나리오 생성 기록으로
확인한 셀만 true로 바꾼다. 호출 0건은 완료의 근거가 아니다.
실제 데이터의 경우 수집 완료 시점이 예측 시각보다 늦지 않은지도 확인해야 한다.

```powershell
.\.venv\Scripts\python.exe -m module2_preprocessing dataset --calls data/generated/calls.json --coverage data/generated/coverage.csv --start-seconds 0 --end-seconds 86400 --tick-seconds 0.05 --source-kind synthetic --coverage-evidence "완료를 확인한 생성 실행 기록 또는 수집 로그 위치" --output data/generated/training
```

Module 4의 전체 모델 비교처럼 `damped-holt`까지 사용할 데이터는 같은 명령에
`--full-lags`를 추가한다. 이 경우 CSV가 추측값 없이 `lag_1`~`lag_12` 전체를 포함한다.

실제 호출에는 `--source-kind real`을 명시한다. 한 실행에서 실제·합성 데이터를 혼합하지 않는다.
근거 문자열을 필수로 저장하지만 외부 수집 로그의 진위까지 자동 검증하지는 않는다.
기존 출력 디렉터리는 덮어쓰지 않는다. 출력은 분할 CSV 3개, 집계 CSV,
정규화한 coverage.csv, 품질·분할·누락·제외 행 수를 담은 report.json이다.
빈 분할은 헤더만 출력하고 보고서에서 경고한다. 데이터가 없는데 학습 성공으로 간주하면 안 된다.
부정확한 좌표·시각·중복 ID·중복 coverage·잘못된 열은 오류로 거부한다.
피처나 타깃의 결측은 보간하지 않는다. 분할은 원래 관측 기간 기준이므로 제외 후 행 비율은 달라진다.

공개 API는 `aggregate_calls`, `build_dataset`, `write_dataset`, `write_coverage_template`이다.
`aggregate_calls`와 `build_dataset`은 호출 JSON 객체와 coverage 행 목록을 받는다.
관측 시작·종료 시각과 tick을 명시한다. `build_dataset`은 출처·완료 근거도 필수다.
반환값은 `aggregates`, `splits`, `report`이며 `write_dataset`으로 저장한다.
Module 3의 기준 예측기와 학습 알고리즘이 이 CSV를 직접 검증하여 소비한다. 학습 알고리즘과
Damped Holt까지 비교하려면 `--full-lags`로 연속된 `lag_1`~`lag_12`를 생성한다.
[Module 3 사용법](module3_prediction.md)에서 평가 명령과 한계를 확인할 수 있다.

## 온라인 추론 피처

PR #4의 Module 2 인계 요청에 따라 `build_inference_features()`를 제공한다.
입력·완료 coverage·시간 경계·출력 의미는 [공용 계약 7절](contracts/common_contracts.md#module-2-온라인-추론-피처-인계-요청)을 따른다.

```python
from module2_preprocessing import build_inference_features

rows = build_inference_features(
    observed_calls, coverage,
    prediction_time_seconds=3600, source_kind="synthetic", full_lags=True,
)
from module3_prediction import predict
forecasts = [predict(row) for row in rows]
```

전체 시나리오 대신 현재까지 관측된 네 필드 호출 배열을 전달한다.
파일 생성이나 타깃 계산은 하지 않는다. coverage의 완료 시점이 예측 시각까지임은
입력 제공자가 확인해야 한다.
계약 테스트는 저장소에 포함된 Module 3의 공개 `predict()`를 직접 호출한다.
`full_lags=False`는 기존 5개 lag 형상을 유지하고, `True`는 전체 12개 관측 lag를 반환한다.
최초 PR #4 head의 소비자 파일로 수행한 임시 검증을 최신 develop의 실제 소비자 검증으로 대체했다.
추가 환경 변수나 생성 파일 없이 `python -m pytest`로 실행한다.

### 실행 중인 합성 시뮬레이션 연결

`build_simulation_features()`는 Module 1 공개 관측의 누적 이력을 네 호출 필드로
변환하고, 호출자가 확인한 관측 기간의 coverage를 구성한다. 실제 수집 데이터에는 사용하지 않는다.
완료 시각·근거의 의미는 공용 계약 7절을 따른다. 별도 미래 호출 파일을 읽지 않는다.

다음 예시는 저장소 루트에서 실행할 수 있으며 60분 진행 후 9개 구역 예측을 출력한다.

```python
from module1_simulation import Simulation, load_config
from module2_preprocessing import generate_scenario, build_simulation_features
from module3_prediction import predict

config = load_config("configs/module1_demo.toml")
scenario = generate_scenario(seed=42, call_count=400, start_seconds=0,
                             interval_seconds=10, tick_seconds=config.tick_seconds)
simulation = Simulation(config, scenario["calls"])
simulation.advance(round(3600 / config.tick_seconds))
rows = build_simulation_features(
    simulation.observe(), complete_since_seconds=0,
    coverage_evidence="Simulation 생성 시점부터 전체 호출 이력을 보존한 합성 실행",
)
forecasts = [predict(row) for row in rows]
print(forecasts)
```

`tests/integration/test_online_simulation_features.py`에서 실제 운행 완료 호출과
시각 경계 호출을 포함한 관측, 재실행 재현성, 0건 구간, 미래 호출 거부와 Module 3 예측
연결을 검증한다. Module 4 계획과 Module 1 재배치 실행까지 종단 통합 테스트로 검증한다.

개발 시 생성한 실행 예시는 `data/generated/module2_training_demo/`에 있다(버전 관리 제외).
`generation_settings.json`은 기존 일정 간격 생성기의 재현 인자를 기록하고,
`coverage.csv`는 해당 유한 합성 생성이 완료된 기간에 한해서만 true다.
`dataset/`에는 Train 477행, Validation 90행, Test 90행과 보고서가 있다.
이는 처리 흐름 확인용이며 시간대별 변동 수요 모델로 생성한 데이터가 아니다.

## 샘플 한계와 변동 데이터

기존 샘플 60건은 0~590초에 10초마다 발생한다. 5분당 도시 전체 30건으로 일정하며,
과거 60분과 미래 30분을 구성할 수 없어 학습용으로 사용할 수 없다.
관측 범위와 수집 근거도 호출 파일만으로는 확인할 수 없다.
보고서는 완전 관측된 도시 전체 구간의 총 호출량이 일정하면 경고한다.
구역별 위치가 무작위라도 도시 총량의 시간 변화를 학습하기에는 한계가 있다.

새 변동 수요 생성기는 구역을 먼저 고른 뒤 해당 구역의 유효 교차로를 선택하고, 전용 seed로
구간 내 tick 정렬 시각과 목적지를 만든다. 안정·증감 추세·이동 핫스폿·급증/급감·무작위 조건을
분리해 모델과 정책의 반응을 확인할 수 있다. 이는 실제 수요 성능의 근거가 아니며 최종 평가는
여러 seed와 실제 데이터로 별도 수행해야 한다.
