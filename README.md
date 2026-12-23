# 택시 수요 예측 및 동적 배차

## 프로젝트 정보

| 항목 | 내용 |
|---|---|
| 교과목명 | 전공심화프로젝트 |
| 팀 구성 및 소속 학과 | 팀장: 건국대학교 컴퓨터공학부 최승균<br>팀원: 건국대학교 컴퓨터공학부 문서인<br>팀원: 건국대학교 스마트ICT융합공학과 강민희 |
| 해당 연도 및 학기 | 2026학년도 2학기 |
| GitHub 저장소 | [seuchoi0531/taxi-demand-dispatch](https://github.com/seuchoi0531/taxi-demand-dispatch) |


## 감사의 글

 

- 멘토링과 AI Agent 사용료를 지원해 주신 ANCHOR 사업단에 감사드립니다.

- Codyssey AI 올인원 대학연계 프로그램의 프로젝트 컨텐츠를 제공해 주신 이노베이션 아카데미에 감사드립니다.

---

3×3 가상 도시에서 택시 수요를 예측하고, 배차·재배치 정책을 동일한 합성 수요 조건에서
비교하는 Python 프로젝트입니다.

**현재 상태:** Module 1~4 구현, 종단 통합과 발표를 완료했습니다. 현재 추가 개발 일정은
없으며, 저장소는 최종 구현과 재현 가능한 검증 자료를 보존합니다.

> 이 저장소의 결과는 합성 데이터와 가상 도시를 사용한 실험 결과입니다.
> 실제 도시나 실제 택시 운영 환경의 성능을 입증하지 않습니다.

## 전체 흐름

```text
합성 호출 생성 → 시뮬레이션·수집 → 시공간 피처 → 수요 예측
              → 배차·재배치 계획 → 명령 실행 → 지표·보고서
```

| 모듈 | 역할 | 현재 구현 |
|---|---|---|
| Module 1 | 시뮬레이션 | 3×3 도시, 택시·승객 상태, 픽업·운행·하차, 배차·재배치 명령 실행 |
| Module 2 | 데이터 처리 | 합성 수요 시나리오, coverage 검증, 시공간 집계, 피처·타깃과 Train·Validation·Test 분할 |
| Module 3 | 수요 예측 | 기준선·추세·학습 모델을 포함한 예측 알고리즘 5종, 모델 artifact와 평가 보고서 |
| Module 4 | 배차·재배치 | 배차 2종×재배치 4종, 5분 반복 예측·재계획과 조합 비교 |

Module 3의 예측 알고리즘과 Module 4의 정책을 분리했기 때문에 예측 알고리즘을 고정한
정책 비교와 정책을 고정한 예측 알고리즘 비교를 각각 수행할 수 있습니다.

## 주요 기능

- 고정 tick 기반 시뮬레이션 시계와 결정적 상태 전이
- 택시 3대의 대기, 픽업 이동, 승객 탑승 운행, 재배치 상태 기록
- 안정·추세·이동 핫스폿·급증·급감·불규칙 합성 수요 생성
- 9개 구역의 H1~H6 수요 예측과 데이터 유출 방지 검증
- `nearest-idle`, `global-min-cost` 배차
- 재배치 없음, 탐욕, 최소비용 흐름, MPC-style 최소비용 흐름 정책
- Module 1→2→3→4→1 종단 실행과 HTML 비교 보고서
- 공차시간·거리, 승객 대기시간, 완료·미처리 호출 수와 실차율 기록

## 환경 설정

Python `>=3.13,<3.14`를 사용합니다. 의존성 범위는 `pyproject.toml`이 단일 원본이며
별도 잠금 파일은 사용하지 않습니다.

아래 명령은 `pyrepo` 함수를 현재 터미널 세션에 등록하므로 가상환경을 별도로 활성화하지
않아도 됩니다. 터미널을 다시 열었다면 해당 운영체제의 `pyrepo` 함수 정의를 다시 실행하세요.

<details open>
<summary><strong>Windows PowerShell</strong></summary>

```powershell
py -3.13 -m venv .venv
function pyrepo { & ".\.venv\Scripts\python.exe" @args }
pyrepo -m pip install -e ".[dev,simulation]"
```

</details>

<details>
<summary><strong>Windows Git Bash</strong></summary>

```bash
py -3.13 -m venv .venv
pyrepo() { "./.venv/Scripts/python.exe" "$@"; }
pyrepo -m pip install -e ".[dev,simulation]"
```

</details>

<details>
<summary><strong>macOS / Linux (bash 또는 zsh)</strong></summary>

```bash
python3.13 -m venv .venv
pyrepo() { "./.venv/bin/python" "$@"; }
pyrepo -m pip install -e ".[dev,simulation]"
```

</details>

정확한 기준 환경과 운영체제별 설정은
[개발 시작 가이드](docs/development_start_guide.md)를 참고하세요.

## 빠른 실행

모든 명령은 저장소 루트에서 실행합니다. 먼저 위 환경 설정에서 해당 운영체제의 `pyrepo`
함수를 정의하세요.

<details open>
<summary><strong>Windows PowerShell</strong></summary>

```powershell
# 화면 없이 Module 1 실행
pyrepo -m module1_simulation --headless --steps 1200 --events

# Panda3D 시각화
pyrepo -m module1_simulation

# Module 1~4 종단 시각화
pyrepo scripts/visualize_end_to_end.py

# 예측 사용 정책과 미사용 대조군의 종단 비교 보고서
pyrepo -m scripts.evaluate_end_to_end --output data/generated/end_to_end_report.html
```

</details>

<details>
<summary><strong>Windows Git Bash</strong></summary>

```bash
# 화면 없이 Module 1 실행
pyrepo -m module1_simulation --headless --steps 1200 --events

# Panda3D 시각화
pyrepo -m module1_simulation

# Module 1~4 종단 시각화
pyrepo scripts/visualize_end_to_end.py

# 예측 사용 정책과 미사용 대조군의 종단 비교 보고서
pyrepo -m scripts.evaluate_end_to_end --output data/generated/end_to_end_report.html
```

</details>

<details>
<summary><strong>macOS / Linux (bash 또는 zsh)</strong></summary>

```bash
# 화면 없이 Module 1 실행
pyrepo -m module1_simulation --headless --steps 1200 --events

# Panda3D 시각화
pyrepo -m module1_simulation

# Module 1~4 종단 시각화
pyrepo scripts/visualize_end_to_end.py

# 예측 사용 정책과 미사용 대조군의 종단 비교 보고서
pyrepo -m scripts.evaluate_end_to_end --output data/generated/end_to_end_report.html
```

</details>

Module 1 화면 조작, 수동 배차, 시나리오 설정과 교통 시연은
[Module 1 설명](docs/module1_simulation.md)을 참고하세요. 데이터 생성부터 모델 학습,
전체 알고리즘·정책 비교까지의 명령은
[실행·테스트 명령 모음](docs/run_and_test_commands.md)에 정리되어 있습니다.

## 테스트

<details open>
<summary><strong>Windows PowerShell</strong></summary>

```powershell
# 전체 테스트
pyrepo -m pytest

# 모듈별 단위 테스트
pyrepo -m pytest tests/module1
pyrepo -m pytest tests/module2
pyrepo -m pytest tests/module3
pyrepo -m pytest tests/module4

# 공용 계약과 종단 통합 테스트
pyrepo -m pytest tests/contracts
pyrepo -m pytest tests/integration
```

</details>

<details>
<summary><strong>Windows Git Bash</strong></summary>

```bash
# 전체 테스트
pyrepo -m pytest

# 모듈별 단위 테스트
pyrepo -m pytest tests/module1
pyrepo -m pytest tests/module2
pyrepo -m pytest tests/module3
pyrepo -m pytest tests/module4

# 공용 계약과 종단 통합 테스트
pyrepo -m pytest tests/contracts
pyrepo -m pytest tests/integration
```

</details>

<details>
<summary><strong>macOS / Linux (bash 또는 zsh)</strong></summary>

```bash
# 전체 테스트
pyrepo -m pytest

# 모듈별 단위 테스트
pyrepo -m pytest tests/module1
pyrepo -m pytest tests/module2
pyrepo -m pytest tests/module3
pyrepo -m pytest tests/module4

# 공용 계약과 종단 통합 테스트
pyrepo -m pytest tests/contracts
pyrepo -m pytest tests/integration
```

</details>

테스트 구조, 위험에 따른 검증 범위와 필수 불변 조건은
[테스트·평가 기준](docs/testing_and_evaluation.md)을 따릅니다.

## 대표 결과 예시

아래 HTML 파일은 프로젝트를 실행하면 생성되는 결과물의 형식과 비교 항목을 보여주기 위해
포함한 **예시 출력**입니다. 최신 실행 결과나 실제 환경에서 검증된 공식 성능 결과를 의미하지
않습니다. 예시 파일은 일반 실행으로 새로 생성되는 파일과 구분할 수 있도록 파일명에
`example_` 접두사를 사용합니다.

- [Module 3 다중 시나리오 알고리즘 비교](data/generated/example_module3_scenario_comparison.html)
- [Module 4 시나리오별 정책 비교](data/generated/example_module4_scenario_policy_comparison.html)
- **종단 비교 예시:** [안정](data/generated/example_end_to_end_hgb_trained_stable_seed44.html),
  [이동 핫스폿](data/generated/example_end_to_end_hgb_trained_moving_hotspot_seed44.html),
  [급감](data/generated/example_end_to_end_hgb_trained_shock_drop_seed44.html)
- [발표용 차트와 전체 예시 목록](data/README.md)

발표 조건에 고정된 시나리오 보고서와 차트 생성기는 각 담당 디렉터리의
`deprecated/`에 보존하며 현재 실행·평가 진입점으로 사용하지 않습니다. 일반 평가 보고서,
전체 알고리즘·정책 비교와 종단 평가기는 활성 경로에 유지합니다.

## 평가 원칙

프로젝트는 하나의 정책을 모든 상황의 공식 최적 정책으로 고정하지 않습니다. 수요 시나리오와
평가 목적에 따라 완료 호출, 대기시간, 공차시간·거리와 재배치 비용을 함께 확인하여 정책을
선택합니다.

공식 총 공차시간은 다음과 같습니다.

```text
총 공차시간 = 모든 택시의 (idle_seconds + pickup_seconds + reposition_seconds) 합계
```

`occupied_seconds`는 승객 탑승 운행 시간이므로 공차시간에 포함하지 않으며, 총 공차시간은
별도 분모로 나누지 않습니다. 자세한 비교 조건은
[프로젝트 공통 명세](docs/common_project_spec.md)를 따릅니다.

## 저장소 구조

| 경로 | 내용 |
|---|---|
| `module1_simulation/` | 도시·차량·승객 시뮬레이션과 시각화 |
| `module2_preprocessing/` | 합성 호출, 집계, 피처와 데이터셋 생성 |
| `module3_prediction/` | 예측 알고리즘, 학습, artifact와 평가 |
| `module4_dispatch/` | 배차·재배치 정책과 비교 실행 |
| `scripts/` | 종단 시각화·평가와 재계획 실행기 |
| `configs/` | 시뮬레이션과 합성 시나리오 설정 |
| `data/` | 추적하는 소규모 대표 결과와 데이터 안내 |
| `tests/` | 모듈·계약·통합 테스트 |
| `docs/` | 공용 명세, 계약, 실행·평가 문서 |
| `*/deprecated/` | 현재 실행 흐름에서 제외한 발표 전용 생성기 |
| `docs/archive/` | 완료된 계획과 과거 인계 문서 |

## 알려진 제한사항

- 실제 택시 데이터가 아닌 합성 호출을 사용합니다.
- 차량 충돌과 승객 보행·취소 생명주기는 모델링하지 않습니다.
- 기본 설정에는 교통 조건이 없으며 별도 시연 설정에서만 신호등 대기와
  어린이보호구역 제한속도를 제공합니다.
- Panda3D 화면은 기본 도형을 사용하며 제공된 Unity Asset을 적용하지 않았습니다.
- 기본 비용은 장애물 없는 3×3 도로의 Manhattan 거리입니다.
- 현재 저장소에는 GitHub Actions workflow와 자동 배포가 없습니다.

제외 기능과 deprecated·archive 분류는 이후 변경을 금지한다는 의미가 아닙니다. 프로젝트를
다시 확장할 경우 공용 계약, 관련 모듈과 테스트를 함께 갱신해야 합니다.

## 상세 문서

| 문서 | 내용 |
|---|---|
| [프로젝트 공통 명세](docs/common_project_spec.md) | 목표, 상태, 시간, 지표와 비교 원칙 |
| [공용 계약](docs/contracts/common_contracts.md) | 모듈 간 데이터·명령·상태 계약 |
| [Module 1](docs/module1_simulation.md) | 시뮬레이션 실행과 조작 |
| [Module 2](docs/module2_preprocessing.md) | 데이터 생성·전처리 |
| [Module 3](docs/module3_prediction.md) | 예측·학습·평가 |
| [Module 4](docs/module4_dispatch.md) | 배차·재배치 정책 |
| [실행·테스트 명령](docs/run_and_test_commands.md) | 운영체제별 전체 명령 |
| [테스트·평가 기준](docs/testing_and_evaluation.md) | 테스트 구조와 평가 불변 조건 |
| [결정 기록](docs/project_decisions.md) | 확정된 기술·제품 결정과 근거 |
| [프로젝트 일정](docs/project_schedule.md) | 초기 목표 일정과 현재 마무리 상태 |
| [문서 아카이브](docs/archive/README.md) | 완료된 계획·인계 문서와 보관 로그 |
