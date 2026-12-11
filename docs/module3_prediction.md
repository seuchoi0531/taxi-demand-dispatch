# Module 3 수요 예측

Module 2의 과거 피처만 사용하는 예측 알고리즘 다섯 가지를 제공한다. 두 기준 방식은
학습하지 않으며, 세 확장 방식은 Validation으로 설정을 선택하거나 모델을 학습한다.

- `rolling-mean-12`: 직전 60분의 구역별 평균을 6개 구간에 동일하게 예측하는 baseline
- `recent-trend`: 직전 5분 수요와 `lag_1`·`lag_6`의 최근 추세를 사용해
  horizon별 변화를 완만하게 반영하는 개선 모델

기본 `0.1` 예측 경로는 `recent-trend`다. 두 기준 방식은 초기 흐름과 계약을 검증하기 위한
예측기이며 실제 데이터로 학습한 최종 모델이 아니다. 확장 알고리즘은 아래의 `0.2` 경계를 쓴다.

## 평가

Module 2가 만든 `validation.csv` 또는 `test.csv`를 명시하여 실행한다.
출력 파일이 이미 있으면 덮어쓰지 않고 실패한다.

```powershell
.\.venv\Scripts\python.exe -m module3_prediction evaluate --input data/generated/module2_training_demo/dataset/validation.csv --output data/generated/module3_validation.json --model recent-trend
```

결과는 전체 MAE와 horizon별 MAE, 행 수, 데이터 출처와 경고를 JSON으로 기록한다.
이 MAE는 첫 구현을 검증하기 위한 진단값이며 프로젝트 최종 평가 지표로 확정한 값이 아니다.
빈 CSV는 성공으로 처리하지 않는다. 열 순서, 중복·역순 행, 유효하지 않은 구역·시각·수치를
오류로 거부한다.

`rolling-mean-12`와 `recent-trend`는 파라미터를 학습하거나 검증·테스트 결과로 자동
조정하지 않는다. 확장 알고리즘의 학습 명령과 artifact는 아래 절에서 별도로 설명한다.

## HTML 평가 보고서

같은 CSV에서 브라우저로 볼 수 있는 자체 포함 HTML 보고서를 생성할 수 있다.
외부 서버나 네트워크 연결은 필요하지 않는다. 출력 파일이 이미 존재하면 기존 파일을
보존하고 이름 뒤에 `_2`, `_3`처럼 다음 번호를 붙여 자동 생성한다.

```powershell
.\.venv\Scripts\python.exe -m module3_prediction report --input data/generated/module2_training_demo/dataset/validation.csv --output data/generated/module3_report.html --model recent-trend
```

보고서는 다음 내용을 제공한다.

- 개선 모델 MAE, 60분 평균 baseline MAE와 개선율
- 첫 번째 5분 구간의 실제·baseline·개선 모델 수요 시간 그래프
- 6개 horizon별 MAE 그래프와 표
- 전체 평균과 시점별 개별 값을 전환하는 3×3 구역별 실제 수요·예측 수요·절대 오차 히트맵
- 합성 데이터 사용과 그래프 축약 등 해석 주의사항

시간 그래프는 사용 가능한 구역 행만 시각별로 합산한다. 240개가 넘는 시점은
브라우저 가독성을 위해 균등 간격으로 축약하지만 MAE 계산에는 전체 행을 사용한다.
히트맵의 `시점별 값`에서는 예측 시각과 H1~H6를 선택해 각 구역의 원래 실제값,
선택 모델의 예측값과 절대 오차를 확인할 수 있다. 선택을 바꿀 때 같은 값의 색이 달라져
변화가 과장되지 않도록 개별 값 모드의 색상 척도는 전체 시점·horizon 기준으로 고정한다.

## 단일 예측

`target_1`~`target_6`이 없는 피처 JSON 한 행을 입력으로 사용할 수 있다.

```powershell
.\.venv\Scripts\python.exe -m module3_prediction predict --input data/generated/module3_features.json --output data/generated/module3_forecast.json --model recent-trend
```

입력 피처의 의미는 [공용 계약 7절](contracts/common_contracts.md#7-module-2--module-3-데이터-처리-기준),
출력 구조는 [공용 계약 8절](contracts/common_contracts.md#8-module-3-수요-예측-출력--임시-01)과
`docs/contracts/module3_forecast.schema.json`을 따른다. 공개 API는 다음과 같다.

```python
from module3_prediction import evaluate, load_rows, predict, write_html_report, write_json
```

## 한계

- `rolling-mean-12`는 수요 추세, 요일, 날씨나 구역 간 관계를 학습하지 않는다.
- `recent-trend`는 최근 변화에 반응하지만 반복 패턴, 요일, 날씨와 구역 간 관계를 학습하지 않는다.
- 급격한 방향 전환에서는 과거 추세를 연장해 오차가 커질 수 있다.
- 합성 데이터의 MAE는 실제 환경의 예측 성능 근거가 아니다.
- Module 4와의 종단 연결은 구현했다. 정책별 성과가 수요 시나리오와 평가 목적에 따라
  달라지므로 하나의 정책을 모든 상황의 공식 최적 정책으로 고정하지 않는다.

## 확장 Predictor와 학습 모델

기존 `rolling-mean-12`와 `recent-trend`의 `module3-forecast-0.1` 출력과 기본값은
그대로 유지한다. 확장 Predictor는 같은 H1~H6 의미의 `module3-forecast-0.2`를 사용하며
다음 모델을 제공한다.

| 모델 | 구현과 학습 단위 |
|---|---|
| `damped-holt` | 연속된 직전 12개 수요에 감쇠 Holt level·trend를 적용하고 Validation에서 `alpha`, `beta`, `phi` 선택 |
| `poisson-regression` | 모든 구역이 공유하는 horizon별 `PoissonRegressor` 6개 |
| `hist-gradient-boosting-poisson` | 모든 구역이 공유하는 horizon별 `HistGradientBoostingRegressor(loss="poisson")` 6개 |

학습 모델은 lag와 rolling mean 및 `zone_id` one-hot만 피처로 사용한다.
`prediction_time_seconds`, `source_kind`, 시나리오 종류·ID와 seed는 피처에서 제외한다.
현재 Module 2 형식으로 Poisson과 Histogram Gradient Boosting을 학습할 수 있다.
Damped Holt는 `lag_1`~`lag_12`가 모두 있는 확장 행만 받으며 누락 lag를 rolling mean에서
추측하지 않는다.

### 학습과 artifact

다음 명령은 Train으로 후보를 적합하고 Validation 전체 MAE로 하이퍼파라미터를 선택한 뒤,
Train과 Validation을 합쳐 direct model을 다시 적합한다. Test는 이 명령에 입력하지 않는다.

```powershell
.\.venv\Scripts\python.exe -m module3_prediction train `
  --train data/generated/module2_training/dataset/train.csv `
  --validation data/generated/module2_training/dataset/validation.csv `
  --output data/generated/module3/poisson `
  --model poisson-regression
```

출력 디렉터리는 기존 경로를 덮어쓰지 않는다. `model.joblib`과 다음 정보를 담은
`manifest.json`을 함께 기록한다.

- 모델·출력 계약과 피처 이름
- 선택한 하이퍼파라미터와 Validation 지표
- Train·Validation 행 수와 튜닝·재적합 시간
- Python, scikit-learn과 joblib 버전

joblib 파일은 Python 객체 직렬화 형식이므로 신뢰할 수 있는 로컬 artifact만 로드한다.
로드 시 manifest와 모델 ID·lag 형상·런타임 버전이 일치해야 한다. 자동으로 최신 artifact를
검색하거나 선택하지 않는다.

### artifact 평가·예측·보고서

```powershell
.\.venv\Scripts\python.exe -m module3_prediction evaluate `
  --input data/generated/module2_training/dataset/test.csv `
  --artifact data/generated/module3/poisson `
  --output data/generated/module3/poisson_test.json

.\.venv\Scripts\python.exe -m module3_prediction predict `
  --input data/generated/module3_features.json `
  --artifact data/generated/module3/poisson `
  --output data/generated/module3/poisson_forecast.json

.\.venv\Scripts\python.exe -m module3_prediction report `
  --input data/generated/module2_training/dataset/test.csv `
  --artifact data/generated/module3/poisson `
  --output data/generated/module3/poisson_report.html
```

확장 평가는 전체·horizon별 MAE와 mean Poisson deviance, 예측 시간을 기록한다.
MAE가 모델 선택의 주 지표다. Poisson deviance는 양수 예측이 필요하므로 지표 계산에서만
0 예측을 `1e-9`로 제한하며 예측 JSON의 값은 변경하지 않는다.

### 전체 알고리즘 비교 보고서

`module3_prediction/comparison_report.py`는 기준 휴리스틱 두 개와 확장 모델 세 개를
한 HTML에서 비교한다. 확장 모델은 Train으로 학습하고 Validation으로 하이퍼파라미터를
선택한 뒤 Test에서만 최종 지표를 계산한다.

발표용 다중 시나리오 비교에서는 `configs/module3_scenario_comparison.toml`의 고정 seed
`42, 43, 44`를 사용한다. `42`는 단일 재현·스모크 테스트 기준이며, 다중 시나리오
보고서는 seed별 결과와 평균·표준편차를 함께 기록한다. seed는 학습 피처가 아니다.

이 발표 전용 생성기는 현재 실행 흐름에서 사용하지 않으므로
`module3_prediction/deprecated/scenario_comparison_report.py`에 보존한다. Module 2의 안정,
증가·감소 추세, 이동 핫스폿,
급증·급감, 불규칙 시나리오를 각 seed로 생성해 다섯 알고리즘을 총 21개 데이터셋에서
비교한다. 모든 상황과 seed에 같은 가중치를 주며 Validation MAE 평균이 가장 낮은
알고리즘을 선정한다. Test MAE는 선정 이후 확인 지표로만 표시한다.

```powershell
.\.venv\Scripts\python.exe -m module3_prediction.deprecated.scenario_comparison_report `
  --config configs/module3_scenario_comparison.toml `
  --output data/generated/module3_scenario_comparison.html
```

이 명령은 각 데이터셋에서 학습과 하이퍼파라미터 선택을 수행하므로 단일 데이터셋
보고서보다 오래 걸린다. 진행 중에는 현재 상황과 seed를 출력한다.

```powershell
.\.venv\Scripts\python.exe -m module3_prediction.comparison_report `
  --train data/generated/module2_training/dataset/train.csv `
  --validation data/generated/module2_training/dataset/validation.csv `
  --test data/generated/module2_training/dataset/test.csv `
  --output data/generated/module3_algorithm_comparison.html
```

입력에 연속된 `lag_1`~`lag_12`가 없으면 Damped Holt를 임의 보정하지 않는다. 이 경우에도
모델을 보고서에서 제외하지 않고 평가 불가 사유를 표시한다. 기존 출력 파일은 덮어쓰지 않고
파일명에 `_2`, `_3`처럼 다음 번호를 붙인다.

공개 확장 API는 다음과 같다.

```python
from module3_prediction import (
    evaluate_predictor,
    load_artifact,
    load_model_rows,
    save_artifact,
    train_model,
)
```
