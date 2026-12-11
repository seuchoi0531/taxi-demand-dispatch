# 문서 아카이브

이 디렉터리는 개발 과정에서 사용했지만 현재 구현 상태를 설명하는 기준 문서로는 더 이상
사용하지 않는 계획서와 인계 문서를 보존한다. 당시의 설계 근거와 작업 맥락을 추적하기 위한
기록이며, 현재 동작과 계약은 저장소 루트 `README.md`와 `docs/`의 현행 문서를 따른다.

아카이브는 이후의 정책·기능 변경을 금지하지 않는다. 과거 계획을 다시 활용할 때는 현재 구현,
공용 계약, 테스트와 평가 절차에 맞는지 재검토하고 새로운 결정으로 기록한다.

## 관리 원칙

- 원문의 당시 상태와 판단 근거는 가능한 한 유지한다.
- 현재 기준과 달라진 내용은 문서를 다시 현재형으로 고치지 않고 아카이브 안내로 구분한다.
- 이동·추가·대체가 발생하면 아래 로그의 가장 위에 날짜, 이유와 현재 기준 문서를 기록한다.
- 현행 문서에서 아카이브를 참조할 때는 역사 기록임을 함께 밝힌다.

## 아카이브 로그

### 2026-12-11 — 완료된 확장 계획과 통합 인계 문서 보관

| 이전 경로 | 보관 문서 | 보관 이유 | 현재 기준 |
|---|---|---|---|
| `docs/module2_pr_module34_integration_handoff.md` | [Module 2 PR 평가와 Module 3·4 통합 인계 계획](module2_pr_module34_integration_handoff.md) | 특정 브랜치와 PR 통합 절차가 완료됨 | [Module 2](../module2_preprocessing.md), [공용 계약](../contracts/common_contracts.md) |
| `docs/module3_prediction_extension_plan.md` | [Module 3 수요 예측 알고리즘 확장 계획](module3_prediction_extension_plan.md) | 계획한 확장 알고리즘과 종단 연결이 구현됨 | [Module 3](../module3_prediction.md), [결정 기록](../project_decisions.md) |
| `docs/module4_dispatch_extension_plan.md` | [Module 4 배차·재배치 알고리즘 확장 계획](module4_dispatch_extension_plan.md) | 단계별 구현 계획이 현재 상태와 달라짐 | [Module 4](../module4_dispatch.md), [시나리오 비교](../module4_scenario_policy_comparison.md) |
| `docs/module4_integration_handoff.md` | [Module 4 검증·시각화 및 Module 1·2 인계 가이드](module4_integration_handoff.md) | 통합 전 인계 항목이 구현되어 역사 기록이 됨 | [Module 4](../module4_dispatch.md), [통합 검증](../integration_validation_checklist.md) |
