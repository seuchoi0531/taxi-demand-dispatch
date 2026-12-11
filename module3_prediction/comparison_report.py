"""Self-contained HTML comparison report for every Module 3 algorithm."""

import argparse
import html
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .baseline import (
    FEATURE_COLUMNS,
    HORIZONS,
    MODELS,
    ROLLING_MEAN_MODEL,
    TARGET_COLUMNS,
    predict,
)
from .predictors import (
    DAMPED_HOLT_MODEL,
    EXTENDED_MODELS,
    FULL_LAG_COLUMNS,
)
from .training import (
    evaluate_predictor,
    load_model_rows,
    train_model,
    validate_training_rows,
)

COMPARISON_SCHEMA_VERSION = "module3-comparison-report-0.2"
ALL_MODELS = (*MODELS, *EXTENDED_MODELS)
MODEL_LABELS = {
    "rolling-mean-12": "과거 60분 평균",
    "recent-trend": "최근 추세 보정",
    "damped-holt": "감쇠 Holt 추세",
    "poisson-regression": "Poisson 회귀",
    "hist-gradient-boosting-poisson": "Histogram Gradient Boosting Poisson",
}
MODEL_KINDS = {
    "rolling-mean-12": "휴리스틱 기준선",
    "recent-trend": "휴리스틱",
    "damped-holt": "시계열",
    "poisson-regression": "통계 학습",
    "hist-gradient-boosting-poisson": "트리 앙상블",
}


@dataclass(frozen=True)
class _LegacyPredictor:
    """Adapt a version 0.1 heuristic to the common evaluation boundary."""

    model_id: str
    lag_columns: tuple[str, ...]

    def predict(self, features):
        legacy_features = {name: features[name] for name in FEATURE_COLUMNS}
        return predict(legacy_features, model=self.model_id)


def _validate_splits(train_rows, validation_rows, test_rows):
    train_rows, train_lags = validate_training_rows(train_rows)
    validation_rows, validation_lags = validate_training_rows(validation_rows)
    test_rows, test_lags = validate_training_rows(test_rows)
    if not train_lags == validation_lags == test_lags:
        raise ValueError("train, validation, and test rows must use the same lag shape")
    if train_rows[-1]["prediction_time_seconds"] >= validation_rows[0]["prediction_time_seconds"]:
        raise ValueError("train rows must end before validation rows begin")
    if validation_rows[-1]["prediction_time_seconds"] >= test_rows[0]["prediction_time_seconds"]:
        raise ValueError("validation rows must end before test rows begin")
    return train_rows, validation_rows, test_rows, train_lags


def _evaluated_result(model_id, metrics, *, validation_mae=None, hyperparameters=None):
    return {
        "model": model_id,
        "label": MODEL_LABELS[model_id],
        "kind": MODEL_KINDS[model_id],
        "status": "evaluated",
        "reason": None,
        "overall_mae": metrics["overall_mae"],
        "overall_mean_poisson_deviance": metrics["overall_mean_poisson_deviance"],
        "prediction_seconds_per_row": metrics["prediction_seconds_per_row"],
        "zero_predictions": metrics["zero_predictions"],
        "by_horizon": metrics["by_horizon"],
        "validation_mae": validation_mae,
        "hyperparameters": hyperparameters,
    }


def evaluate_algorithms(train_rows, validation_rows, test_rows):
    """Train/select without Test, then compare every implemented model on Test."""
    train_rows, validation_rows, test_rows, lag_columns = _validate_splits(
        train_rows, validation_rows, test_rows
    )
    results = []
    for model_id in MODELS:
        predictor = _LegacyPredictor(model_id=model_id, lag_columns=lag_columns)
        validation_metrics = evaluate_predictor(validation_rows, predictor)
        metrics = evaluate_predictor(test_rows, predictor)
        results.append(
            _evaluated_result(
                model_id,
                metrics,
                validation_mae=validation_metrics["overall_mae"],
            )
        )

    for model_id in EXTENDED_MODELS:
        if model_id == DAMPED_HOLT_MODEL and lag_columns != FULL_LAG_COLUMNS:
            results.append(
                {
                    "model": model_id,
                    "label": MODEL_LABELS[model_id],
                    "kind": MODEL_KINDS[model_id],
                    "status": "unavailable",
                    "reason": (
                        "연속된 lag_1~lag_12가 필요합니다. 현재 입력에는 일부 lag만 있으며 "
                        "누락값을 추정하지 않았습니다."
                    ),
                    "overall_mae": None,
                    "overall_mean_poisson_deviance": None,
                    "prediction_seconds_per_row": None,
                    "zero_predictions": None,
                    "by_horizon": [],
                    "validation_mae": None,
                    "hyperparameters": None,
                }
            )
            continue
        outcome = train_model(train_rows, validation_rows, model_id=model_id)
        metrics = evaluate_predictor(test_rows, outcome.predictor)
        results.append(
            _evaluated_result(
                model_id,
                metrics,
                validation_mae=outcome.manifest["validation_metrics"]["overall_mae"],
                hyperparameters=outcome.manifest["hyperparameters"],
            )
        )

    evaluated = [item for item in results if item["status"] == "evaluated"]
    best = min(evaluated, key=lambda item: (item["validation_mae"], item["model"]))
    sources = sorted({row["source_kind"] for row in (*train_rows, *validation_rows, *test_rows)})
    warnings = []
    if "synthetic" in sources:
        warnings.append(
            "합성 데이터의 결과는 실제 환경에서의 예측 성능을 입증하지 않습니다."
        )
    unavailable = [item for item in results if item["status"] == "unavailable"]
    if unavailable:
        warnings.append(
            "평가 불가 모델도 비교표에 유지했으며, 필요한 입력 조건을 각 행에 표시했습니다."
        )
    return {
        "schema_version": COMPARISON_SCHEMA_VERSION,
        "selection_policy": (
            "all models are selected by validation MAE; test metrics are final confirmation only"
        ),
        "primary_metric": "mean_absolute_error",
        "secondary_metric": "mean_poisson_deviance",
        "lag_columns": list(lag_columns),
        "source_kinds": sources,
        "splits": {
            "train": {
                "rows": len(train_rows),
                "time_range_seconds": [
                    train_rows[0]["prediction_time_seconds"],
                    train_rows[-1]["prediction_time_seconds"],
                ],
            },
            "validation": {
                "rows": len(validation_rows),
                "time_range_seconds": [
                    validation_rows[0]["prediction_time_seconds"],
                    validation_rows[-1]["prediction_time_seconds"],
                ],
            },
            "test": {
                "rows": len(test_rows),
                "time_range_seconds": [
                    test_rows[0]["prediction_time_seconds"],
                    test_rows[-1]["prediction_time_seconds"],
                ],
            },
        },
        "best_model": best["model"],
        "best_validation_mae": best["validation_mae"],
        "best_overall_mae": best["overall_mae"],
        "models": results,
        "warnings": warnings,
    }


def _number(value, digits=3):
    if value is None:
        return "—"
    if not math.isfinite(value):
        raise ValueError("report metric must be finite")
    return f"{value:.{digits}f}"


def _parameters(value):
    if not value:
        return "—"
    return ", ".join(f"{key}={item}" for key, item in sorted(value.items()))


def build_comparison_html(result):
    """Build one browser-readable HTML document from comparison results."""
    if result.get("schema_version") != COMPARISON_SCHEMA_VERSION:
        raise ValueError("comparison result: unsupported schema version")
    models = result["models"]
    evaluated = [item for item in models if item["status"] == "evaluated"]
    baseline = next(item for item in models if item["model"] == ROLLING_MEAN_MODEL)
    best = next(item for item in models if item["model"] == result["best_model"])
    max_mae = max(item["validation_mae"] for item in evaluated) or 1.0

    model_rows = []
    bars = []
    for item in models:
        status = "평가 완료" if item["status"] == "evaluated" else "평가 불가"
        reason = item["reason"] or ""
        status_cell = status + (f"<small>{html.escape(reason)}</small>" if reason else "")
        model_rows.append(
            "<tr>"
            f"<td><strong>{html.escape(item['label'])}</strong><small>{html.escape(item['model'])}</small></td>"
            f"<td>{html.escape(item['kind'])}</td>"
            f"<td class=\"status {item['status']}\">{status_cell}</td>"
            f"<td>{_number(item['validation_mae'])}</td>"
            f"<td>{_number(item['overall_mae'])}</td>"
            f"<td>{_number(item['overall_mean_poisson_deviance'])}</td>"
            f"<td>{html.escape(_parameters(item['hyperparameters']))}</td>"
            "</tr>"
        )
        if item["status"] == "evaluated":
            width = item["validation_mae"] / max_mae * 100
            bars.append(
                "<div class=\"bar-row\">"
                f"<span>{html.escape(item['label'])}</span>"
                f"<div class=\"bar-track\"><i style=\"width:{width:.3f}%\"></i></div>"
                f"<strong>{_number(item['validation_mae'])}</strong>"
                "</div>"
            )

    horizon_head = "".join(
        f"<th>{html.escape(item['label'])}</th>" for item in models
    )
    horizon_rows = []
    for horizon in range(1, HORIZONS + 1):
        cells = []
        for item in models:
            metric = next(
                (value for value in item["by_horizon"] if value["horizon"] == horizon),
                None,
            )
            cells.append(f"<td>{_number(metric['mae']) if metric else '—'}</td>")
        horizon_rows.append(f"<tr><th>H{horizon}</th>{''.join(cells)}</tr>")

    warning_items = "".join(
        f"<li>{html.escape(warning)}</li>" for warning in result["warnings"]
    )
    report_data = json.dumps(
        result, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("</", "<\\/")
    improvement = (
        (baseline["validation_mae"] - best["validation_mae"])
        / baseline["validation_mae"]
        * 100
        if baseline["validation_mae"]
        else 0.0
    )
    test_split = result["splits"]["test"]
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Module 3 알고리즘 비교 보고서</title>
<style>
:root {{ color-scheme:light dark; --bg:#f5f7fb; --panel:#fff; --text:#172033; --muted:#667085; --border:#dfe4ec; --accent:#2563eb; --ok:#047857; --warn:#b45309; }}
@media (prefers-color-scheme:dark) {{ :root {{ --bg:#10141c; --panel:#19202b; --text:#edf2f7; --muted:#aab4c3; --border:#344052; --accent:#60a5fa; --ok:#34d399; --warn:#fbbf24; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font-family:system-ui,-apple-system,"Segoe UI",sans-serif; line-height:1.5; }}
main {{ width:min(1240px,calc(100% - 32px)); margin:32px auto 64px; }}
h1,h2,p {{ margin-top:0; }} .subtitle,small {{ color:var(--muted); }}
.summary {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin:24px 0; }}
.card,.panel {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; }}
.card {{ padding:16px; }} .card span,.card small {{ display:block; color:var(--muted); }} .card strong {{ display:block; margin-top:4px; font-size:1.55rem; }}
.panel {{ padding:20px; margin-top:16px; overflow:hidden; }} .table-wrap {{ overflow-x:auto; }}
table {{ width:100%; border-collapse:collapse; min-width:900px; }} th,td {{ border-bottom:1px solid var(--border); padding:10px; text-align:right; vertical-align:top; }} th:first-child,td:first-child,td:nth-child(2),td:nth-child(3),td:last-child {{ text-align:left; }}
td small {{ display:block; margin-top:3px; }} .status.evaluated {{ color:var(--ok); }} .status.unavailable {{ color:var(--warn); max-width:260px; }}
.bar-row {{ display:grid; grid-template-columns:minmax(190px,1.2fr) minmax(220px,4fr) 70px; gap:12px; align-items:center; margin:12px 0; }}
.bar-track {{ height:20px; background:color-mix(in srgb,var(--border) 65%,transparent); border-radius:5px; overflow:hidden; }} .bar-track i {{ display:block; height:100%; background:var(--accent); }}
.method {{ display:grid; grid-template-columns:repeat(3,1fr); gap:12px; }} .method div {{ border-left:3px solid var(--accent); padding-left:12px; }}
.warning {{ border-left:4px solid var(--warn); }} .warning ul {{ margin-bottom:0; }}
@media (max-width:800px) {{ .summary,.method {{ grid-template-columns:1fr; }} .bar-row {{ grid-template-columns:1fr 60px; }} .bar-track {{ grid-column:1/-1; grid-row:2; }} }}
</style>
</head>
<body>
<main>
  <header>
    <h1>Module 3 알고리즘 비교 보고서</h1>
    <p class="subtitle">동일한 Validation으로 알고리즘을 선정하고 Test는 최종 확인에만 사용합니다.</p>
  </header>
  <section class="summary" aria-label="비교 요약">
    <div class="card"><span>선정 Validation MAE</span><strong>{_number(best['validation_mae'])}</strong><small>{html.escape(best['label'])}</small></div>
    <div class="card"><span>기준선 대비 개선</span><strong>{_number(improvement)}%</strong><small>{html.escape(baseline['label'])} 기준</small></div>
    <div class="card"><span>Test 행</span><strong>{test_split['rows']}</strong><small>{test_split['time_range_seconds'][0]}~{test_split['time_range_seconds'][1]}초</small></div>
    <div class="card"><span>평가 완료</span><strong>{len(evaluated)}/{len(models)}</strong><small>전체 구현 알고리즘</small></div>
  </section>
  <section class="panel">
    <h2>전체 Validation MAE</h2>
    {''.join(bars)}
    <p class="subtitle">낮을수록 좋습니다. 평가 불가 모델은 아래 비교표에 사유와 함께 표시됩니다.</p>
  </section>
  <section class="panel">
    <h2>알고리즘별 결과</h2>
    <div class="table-wrap"><table>
      <thead><tr><th>알고리즘</th><th>분류</th><th>상태</th><th>Validation MAE</th><th>Test MAE</th><th>Test Poisson deviance</th><th>선택된 설정</th></tr></thead>
      <tbody>{''.join(model_rows)}</tbody>
    </table></div>
  </section>
  <section class="panel">
    <h2>예측 구간별 Test MAE</h2>
    <div class="table-wrap"><table>
      <thead><tr><th>구간</th>{horizon_head}</tr></thead>
      <tbody>{''.join(horizon_rows)}</tbody>
    </table></div>
  </section>
  <section class="panel">
    <h2>평가 방식</h2>
    <div class="method">
      <div><strong>Train</strong><p>학습 모델의 파라미터 추정에 사용합니다.</p></div>
      <div><strong>Validation</strong><p>하이퍼파라미터와 최종 알고리즘 선정에 사용합니다.</p></div>
      <div><strong>Test</strong><p>선정 완료 이후 최종 성능을 확인하는 데만 사용합니다.</p></div>
    </div>
  </section>
  <section class="panel warning">
    <h2>해석 시 주의사항</h2>
    <ul>{warning_items}</ul>
  </section>
</main>
<script type="application/json" id="module3-comparison-data">{report_data}</script>
</body>
</html>
"""


def write_comparison_report(train_rows, validation_rows, test_rows, path):
    """Evaluate all models and write a new report without replacing an old one."""
    result = evaluate_algorithms(train_rows, validation_rows, test_rows)
    document = build_comparison_html(result)
    requested = Path(path)
    requested.parent.mkdir(parents=True, exist_ok=True)
    match = re.fullmatch(r"(.*?)(?:_(\d+))?", requested.stem)
    base = match.group(1)
    number = int(match.group(2)) + 1 if match.group(2) else 2
    output = requested
    while True:
        try:
            with output.open("x", encoding="utf-8") as stream:
                stream.write(document)
            return output
        except FileExistsError:
            output = requested.with_name(f"{base}_{number}{requested.suffix}")
            number += 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare every implemented Module 3 prediction algorithm"
    )
    parser.add_argument("--train", required=True)
    parser.add_argument("--validation", required=True)
    parser.add_argument("--test", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    output = write_comparison_report(
        load_model_rows(args.train),
        load_model_rows(args.validation),
        load_model_rows(args.test),
        args.output,
    )
    print(f"Generated Module 3 comparison report: {output}")


if __name__ == "__main__":
    main()
