# 택시 수요 예측 및 동적 배차

가상 도시에서 수요 예측과 동적 배차를 비교하는 Python 프로젝트입니다.
현재 구현은 Module 1의 차량·승객 운행과 명령 실행 환경,
Module 2의 합성 호출 생성 및 coverage 기반 학습 데이터 전처리,
Module 3의 예측 알고리즘 5종과 Module 4의 배차 2종·재배치 4종을 제공합니다.

- 3×3 블록 도시와 도로
- 택시 3대의 대기·픽업·탑승 운행·하차
- 호출 시각에 따른 승객 생성과 위치·상태 추적
- 고정 tick simulation clock, 이벤트와 운행 시간 구성요소 기록
- Panda3D 화면의 일시정지·초기화·배속·카메라 조작

## 설치 및 실행

Python 3.13을 사용합니다. 자세한 환경 설정은
[개발 시작 가이드](docs/development_start_guide.md)를 참고하세요.
PowerShell, Windows Git Bash와 macOS bash/zsh별 전체 실행 명령은
[실행·테스트 명령 모음](docs/run_and_test_commands.md)을 참고하세요.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,simulation]"
python -m module1_simulation
```

Windows에서는 `.venv\Scripts\python.exe`로 같은 명령을 실행할 수 있습니다.
저장소 루트에서 실행하세요. 설정은 `configs/module1_demo.toml`에서 관리합니다.

```bash
python -m module1_simulation --headless --steps 1200 --events
python -m module1_simulation --manual
python scripts/visualize_end_to_end.py
python -m scripts.evaluate_end_to_end --output data/generated/end_to_end_report.html
python -m module3_prediction evaluate --input <validation.csv> --output <evaluation.json> --model recent-trend
python -m module3_prediction report --input <validation.csv> --output <evaluation.html> --model recent-trend
```

Space로 일시정지/재개, R로 초기화합니다. 1/2/3은 0.5/1/2배속,
방향키는 카메라 조절, 마우스 휠은 확대/축소, Esc는 종료입니다.
기본 실행은 **시작할 때 손님 한 명, 이후 10초마다 한 명씩** 계속 등장시킵니다.
출발·도착은 매번 16개 교차로에서 서로 다르게 무작위로 선택합니다.
호출 간격과 시드는 `configs/module1_calls.toml`에서 설정합니다.
`--call-interval 3`으로 간격을, `--seed 7`로 위치 패턴을 바꿀 수 있습니다.
호출은 묶음으로 반복하지 않으며 시계와 차량 위치는 계속 이어집니다.
호출 순서대로 현재 가장 가까운 빈 택시를 연결합니다. 빈 택시가 없으면 기다렸다가
다음 택시가 비는 시점에 다시 선택합니다. 사전 지정 택시·호출 연결은 사용하지 않습니다.
이 기준은 Module 1 운행 확인용이며 Module 4의 정식 배차 정책은 아닙니다.
수동 모드에서는 T로 택시, C로 호출을 선택하고 Enter로 배차합니다.
명령이 없으면 택시는 대기합니다.
헤드리스 실행에는 `simulation` 선택 의존성과 화면이 필요하지 않습니다.

`scripts/visualize_end_to_end.py`는 수동 모드가 아니라 Module 4 자동 배차를 사용합니다.
과거 60분 동안 9개 구역 모두에서 불규칙하게 발생한 50개 호출을 미리 처리하고,
`t=3600`의 예측과 재배치부터 화면에 보여줍니다. `t=3620`에는 세 호출이 동시에,
`t=3623`에는 두 호출이 추가로 발생합니다. 이 화면에서는 `Enter` 배차를 사용하지 않으며
`R`은 과거 이력을 다시 계산한 뒤 `t=3600`부터 같은 장면을 재생합니다.

`scripts.evaluate_end_to_end`는 같은 합성 시나리오를 예측 사용 정책과 미사용 대조군에
각각 실행하고 예측값·실제값·재배치 결정과 운행 지표를 HTML로 비교합니다. 이 보고서는
통합 완료 판정표가 아닙니다. MVP 또는 기능 확장 단계의 최종 통합 검사는
[통합 검증 체크리스트](docs/integration_validation_checklist.md)를 기준으로 별도로 수행합니다.

## 테스트

활성화한 가상환경에서 저장소 루트를 기준으로 실행합니다. 전체 테스트에는 모듈 단위 테스트,
공용 계약 테스트와 Module 1~4 통합 테스트가 모두 포함됩니다.

```bash
# 전체 테스트
python -m pytest

# 모듈별 단위 테스트
python -m pytest tests/module1
python -m pytest tests/module2
python -m pytest tests/module3
python -m pytest tests/module4

# 공용 계약 및 종단 통합 테스트
python -m pytest tests/contracts
python -m pytest tests/integration
```

가상환경을 활성화하지 않은 Windows PowerShell에서는 `python` 대신
`.\.venv\Scripts\python.exe`를 사용합니다. 운영체제별 상세 명령과 개별 검증 명령은
[실행·테스트 명령 모음](docs/run_and_test_commands.md)을 참고하세요.

## 구조와 현재 제한

`module1_simulation/`은 시뮬레이션, `module2_preprocessing/`은 데이터 처리,
`module3_prediction/`은 예측, `module4_dispatch/`는 배차 담당 영역입니다.
Module 2는 유한 호출 생성, 수집 누락을 구분하는 집계와 피처·타깃 생성,
시간순 분할 및 Module 3용 CSV 출력을 제공합니다.
[Module 2 사용법](docs/module2_preprocessing.md)을 참고하세요.
Module 3는 Module 2 CSV를 검증하여 읽고 60분 평균 baseline과 최근 추세 보정 예측,
MAE 비교 및 브라우저용 HTML 평가 보고서를 제공합니다.
[Module 3 사용법](docs/module3_prediction.md)을 참고하세요. Module 4는 현재 관측으로
FIFO·최근접 또는 전역 최소비용 배차를 계획하고 9개 구역 예측으로 탐욕 또는 최소비용 흐름
재배치 명령을 만듭니다.
[Module 4 사용법](docs/module4_dispatch.md)을 참고하세요.
[Module 4 통합 인계 가이드](docs/archive/module4_integration_handoff.md)는 통합 과정의 역사 기록이며,
당시 검증 범위와 Module 1·2 담당자의 인계 항목을 정리합니다.
[Module 3 수요 예측 알고리즘 확장 계획](docs/archive/module3_prediction_extension_plan.md)과
[Module 4 배차·재배치 알고리즘 확장 계획](docs/archive/module4_dispatch_extension_plan.md)은
초기 MVP 이후 알고리즘과 비교 실험을 확장한 과정의 역사 기록입니다.
설정은 `configs/`, 테스트는 `tests/`, 반복 가능한 개발용 실행은 `scripts/`,
공용 명세와 계약은 `docs/`에서 관리합니다.
`data/generated/`에서 버전 관리하는 대표 결과는 `example_` 접두사로 실제 실행 출력을
구분하며, 목록과 갱신 원칙은 [데이터와 버전 관리 예시](data/README.md)를 따릅니다.
발표 조건에 고정된 시나리오 보고서와 차트 생성기는 각 담당 디렉터리의 `deprecated/`로
옮겼으며, 현재 실행·평가 진입점으로 사용하지 않습니다.

Module 3 학습 artifact와 Module 4 신규 전략의 종단 연결은 구현했습니다.
Module 3 예측 알고리즘 5종×Module 4 정책 8종의 40개 조합을 5분마다 다시 예측하며 비교하는
Module 4 보고서도 제공합니다. 발표용으로 HGB Poisson과 seed 44를 고정한 7개 시나리오·8개
정책 비교 결과는 선별 예시로 보존합니다. 이 발표용 비교의 Test 순위는 고정된 정책의 설명용 결과이며,
프로젝트는 하나의 정책을 모든 상황의 공식 최적 정책으로 고정하지 않습니다. 수요 시나리오와
평가 목적에 따라 서비스 성과, 대기시간, 공차시간·거리와 재배치 비용을 함께 보고 정책을 선택합니다.
Module 1은 `reposition` 명령의 실제 이동·상태·이벤트·시간·공차 거리 기록을 지원합니다.
차량 충돌은 모델링하지 않습니다. 기본 설정에는 교통 조건이 없지만 별도 시연 설정에서는
신호등 대기와 어린이보호구역 제한속도를 지원합니다. 제공된 Unity Asset 대신 기본 도형을
사용하며 승객 보행·취소는 최종 구현 범위에서 제외했습니다.
사용법은 [Module 1 설명](docs/module1_simulation.md), 시간·구역·명령·상태의
임시 `0.1` 계약은 [공용 계약](docs/contracts/common_contracts.md)을 따릅니다.
공식 총 공차시간은 모든 택시의 공차 대기시간·픽업 이동시간·재배치 이동시간을
합산하며, 세 구성요소도 각각 분리해 기록합니다.
