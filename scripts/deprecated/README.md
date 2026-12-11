# Scripts deprecated

이 디렉터리는 프로젝트의 현재 실행 흐름에는 필요하지 않지만 결과 생성 과정을 추적할 수
있도록 보존하는 일회성 스크립트를 관리한다.

| 파일 | 보관 이유 |
|---|---|
| `generate_presentation_charts.py` | 최종 발표용 HTML 결과에서 PNG 차트를 생성한 일회성 스크립트 |

생성된 대표 차트는 `data/generated/presentation_charts/`의 `example_` 파일로 보존한다.
현재 종단 실행에는 `scripts/visualize_end_to_end.py`와 `scripts/evaluate_end_to_end.py`를 사용한다.
이 스크립트가 사용한 `matplotlib`은 현재 프로젝트 의존성에 포함하지 않으므로 기본 개발
환경에서는 실행되지 않는다. 과거 차트를 다시 생성해야 할 때만 별도 환경에서 의존성과
현재 입력 형식의 호환성을 확인한다.
