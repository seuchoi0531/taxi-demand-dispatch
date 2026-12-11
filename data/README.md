# 데이터와 버전 관리 예시

`data/generated/`는 실행 중 만들어지는 데이터셋, 모델 artifact, 보고서와 차트의 로컬 출력
위치이며 기본적으로 Git에서 제외한다. 저장소에는 결과 형식과 대표 실험을 확인할 수 있도록
선별한 소규모 예시만 `example_` 접두사를 붙여 버전 관리한다.

## 추적하는 예시

### 종단·비교 보고서

- `generated/example_end_to_end_hgb_trained_moving_hotspot_seed44.html`
- `generated/example_end_to_end_hgb_trained_shock_drop_seed44.html`
- `generated/example_end_to_end_hgb_trained_stable_seed44.html`
- `generated/example_module3_scenario_comparison.html`
- `generated/example_module4_scenario_policy_comparison.html`

### 발표용 차트

- `generated/presentation_charts/example_end_to_end_scenario_comparison.png`
- `generated/presentation_charts/example_module3_algorithm_selection.png`
- `generated/presentation_charts/example_module4_scenario_policy_selection.png`

실행 명령의 기본 출력에는 `example_`을 붙이지 않는다. 따라서 새 로컬 실행 결과와 저장소에
선별한 예시를 이름으로 구분할 수 있다. 예시를 갱신할 때는 같은 설정으로 결과를 다시 생성하고,
내용과 재현 조건을 확인한 뒤 해당 `example_` 파일만 명시적으로 교체한다.

이 예시는 합성 데이터 결과이며 실제 도시의 성능을 입증하지 않는다. 각 보고서의 시나리오,
seed, 평가 창과 제한사항을 함께 확인한다.
