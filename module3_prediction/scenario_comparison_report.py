"""Compare every Module 3 algorithm across patterned scenarios and fixed seeds."""

import argparse
import html
import json
import math
import re
import statistics
import tomllib
from pathlib import Path

from module2_preprocessing import build_dataset, generate_scenario_bundle

from .comparison_report import ALL_MODELS, MODEL_LABELS, evaluate_algorithms


SCENARIO_COMPARISON_SCHEMA_VERSION = "module3-scenario-comparison-report-0.1"
CONFIG_SCHEMA_VERSION = "module3-scenario-comparison-0.1"
SCENARIO_VARIANTS = (
    ("stable", "안정", {"scenario_type": "stable"}),
    (
        "trend-increase",
        "증가 추세",
        {"scenario_type": "trend", "trend_direction": "increase"},
    ),
    (
        "trend-decrease",
        "감소 추세",
        {"scenario_type": "trend", "trend_direction": "decrease"},
    ),
    ("moving-hotspot", "이동 핫스폿", {"scenario_type": "moving_hotspot"}),
    (
        "shock-spike",
        "급증",
        {"scenario_type": "shock", "shock_direction": "spike"},
    ),
    (
        "shock-drop",
        "급감",
        {"scenario_type": "shock", "shock_direction": "drop"},
    ),
    ("random", "불규칙", {"scenario_type": "random"}),
)
CONFIG_FIELDS = {
    "schema_version",
    "seeds",
    "interval_count",
    "base_calls_per_interval",
    "start_seconds",
    "tick_seconds",
}


def _validate_config(config):
    if not isinstance(config, dict) or set(config) != CONFIG_FIELDS:
        raise ValueError(f"config: expected exactly {sorted(CONFIG_FIELDS)}")
    if config["schema_version"] != CONFIG_SCHEMA_VERSION:
        raise ValueError("config: unsupported schema_version")
    seeds = config["seeds"]
    if (
        not isinstance(seeds, list)
        or not seeds
        or any(type(seed) is not int or seed < 0 for seed in seeds)
        or len(set(seeds)) != len(seeds)
    ):
        raise ValueError("seeds: expected unique non-negative integers")
    if type(config["interval_count"]) is not int or config["interval_count"] < 40:
        raise ValueError("interval_count: expected at least 40 intervals")
    if (
        type(config["base_calls_per_interval"]) is not int
        or config["base_calls_per_interval"] <= 0
    ):
        raise ValueError("base_calls_per_interval: expected a positive integer")
    if (
        type(config["start_seconds"]) is not int
        or config["start_seconds"] < 0
        or config["start_seconds"] % 300
    ):
        raise ValueError("start_seconds: expected a non-negative 300-second boundary")
    tick = config["tick_seconds"]
    if type(tick) not in (int, float) or not math.isfinite(tick) or tick <= 0:
        raise ValueError("tick_seconds: expected a finite positive number")
    return dict(config)


def load_scenario_comparison_config(path):
    """Load and strictly validate one scenario comparison TOML."""
    with Path(path).open("rb") as stream:
        return _validate_config(tomllib.load(stream))


def _summary(values):
    if not values or any(not math.isfinite(value) for value in values):
        raise ValueError("metrics: expected finite values")
    return {
        "mean": statistics.fmean(values),
        "std": statistics.pstdev(values),
    }


def evaluate_scenario_suite(config, *, progress=None):
    """Evaluate all algorithms on seven scenario variants and every fixed seed."""
    config = _validate_config(config)
    run_results = []
    total_runs = len(SCENARIO_VARIANTS) * len(config["seeds"])
    run_index = 0
    for scenario_id, scenario_label, scenario_settings in SCENARIO_VARIANTS:
        for seed in config["seeds"]:
            run_index += 1
            if progress is not None:
                progress(run_index, total_runs, scenario_id, seed)
            bundle = generate_scenario_bundle(
                seed=seed,
                interval_count=config["interval_count"],
                base_calls_per_interval=config["base_calls_per_interval"],
                start_seconds=config["start_seconds"],
                tick_seconds=config["tick_seconds"],
                **scenario_settings,
            )
            dataset = build_dataset(
                bundle["scenario"],
                bundle["coverage"],
                start_seconds=bundle["manifest"]["start_seconds"],
                end_seconds=bundle["manifest"]["end_seconds"],
                tick_seconds=config["tick_seconds"],
                source_kind="synthetic",
                coverage_evidence=bundle["manifest"]["scenario_id"],
                full_lags=True,
            )
            splits = dataset["splits"]
            if any(not splits[name] for name in ("train", "validation", "test")):
                raise ValueError(
                    f"{scenario_id} seed {seed}: dataset has an empty split"
                )
            comparison = evaluate_algorithms(
                splits["train"], splits["validation"], splits["test"]
            )
            models = []
            for item in comparison["models"]:
                if item["status"] != "evaluated" or item["validation_mae"] is None:
                    raise ValueError(
                        f"{scenario_id} seed {seed}: {item['model']} was not evaluated"
                    )
                models.append(
                    {
                        "model": item["model"],
                        "validation_mae": item["validation_mae"],
                        "test_mae": item["overall_mae"],
                        "test_mean_poisson_deviance": item[
                            "overall_mean_poisson_deviance"
                        ],
                        "prediction_seconds_per_row": item[
                            "prediction_seconds_per_row"
                        ],
                        "hyperparameters": item["hyperparameters"],
                    }
                )
            run_results.append(
                {
                    "scenario": scenario_id,
                    "scenario_label": scenario_label,
                    "seed": seed,
                    "scenario_manifest_id": bundle["manifest"]["scenario_id"],
                    "call_count": bundle["manifest"]["call_count"],
                    "split_rows": {
                        name: len(splits[name])
                        for name in ("train", "validation", "test")
                    },
                    "models": models,
                }
            )

    scenario_results = []
    for scenario_id, scenario_label, _ in SCENARIO_VARIANTS:
        scenario_runs = [
            run for run in run_results if run["scenario"] == scenario_id
        ]
        for model_id in ALL_MODELS:
            seed_results = []
            for run in scenario_runs:
                item = next(
                    model for model in run["models"] if model["model"] == model_id
                )
                seed_results.append(
                    {
                        "seed": run["seed"],
                        "validation_mae": item["validation_mae"],
                        "test_mae": item["test_mae"],
                        "test_mean_poisson_deviance": item[
                            "test_mean_poisson_deviance"
                        ],
                        "prediction_seconds_per_row": item[
                            "prediction_seconds_per_row"
                        ],
                        "hyperparameters": item["hyperparameters"],
                    }
                )
            scenario_results.append(
                {
                    "scenario": scenario_id,
                    "scenario_label": scenario_label,
                    "model": model_id,
                    "model_label": MODEL_LABELS[model_id],
                    "validation_mae": _summary(
                        [item["validation_mae"] for item in seed_results]
                    ),
                    "test_mae": _summary(
                        [item["test_mae"] for item in seed_results]
                    ),
                    "seed_results": seed_results,
                }
            )

    model_results = []
    for model_id in ALL_MODELS:
        items = [
            item for item in scenario_results if item["model"] == model_id
        ]
        validation_values = [
            seed_result["validation_mae"]
            for item in items
            for seed_result in item["seed_results"]
        ]
        test_values = [
            seed_result["test_mae"]
            for item in items
            for seed_result in item["seed_results"]
        ]
        prediction_values = [
            seed_result["prediction_seconds_per_row"]
            for item in items
            for seed_result in item["seed_results"]
        ]
        model_results.append(
            {
                "model": model_id,
                "model_label": MODEL_LABELS[model_id],
                "runs": len(validation_values),
                "validation_mae": _summary(validation_values),
                "test_mae": _summary(test_values),
                "prediction_seconds_per_row": _summary(prediction_values),
            }
        )
    best = min(
        model_results,
        key=lambda item: (item["validation_mae"]["mean"], item["model"]),
    )
    scenario_winners = []
    for scenario_id, scenario_label, _ in SCENARIO_VARIANTS:
        candidates = [
            item for item in scenario_results if item["scenario"] == scenario_id
        ]
        winner = min(
            candidates,
            key=lambda item: (item["validation_mae"]["mean"], item["model"]),
        )
        scenario_winners.append(
            {
                "scenario": scenario_id,
                "scenario_label": scenario_label,
                "model": winner["model"],
                "validation_mae_mean": winner["validation_mae"]["mean"],
            }
        )
    return {
        "schema_version": SCENARIO_COMPARISON_SCHEMA_VERSION,
        "selection_policy": (
            "equal-weight mean validation MAE across every scenario and seed; "
            "test metrics are final confirmation only"
        ),
        "config": config,
        "scenario_count": len(SCENARIO_VARIANTS),
        "seed_count": len(config["seeds"]),
        "run_count": len(run_results),
        "best_model": best["model"],
        "best_validation_mae_mean": best["validation_mae"]["mean"],
        "model_results": model_results,
        "scenario_results": scenario_results,
        "scenario_winners": scenario_winners,
        "runs": run_results,
        "warnings": [
            "합성 시나리오 결과는 실제 환경의 예측 성능을 입증하지 않습니다.",
            "대표 시각화 seed는 이 알고리즘 선정 결과와 분리해서 정해야 합니다.",
        ],
    }


def _number(value, digits=4):
    if not math.isfinite(value):
        raise ValueError("report metric must be finite")
    return f"{value:.{digits}f}"


def _mean_std(summary):
    return f"{_number(summary['mean'])} ± {_number(summary['std'])}"


def build_scenario_comparison_html(result):
    """Build one self-contained browser-readable multi-scenario report."""
    if result.get("schema_version") != SCENARIO_COMPARISON_SCHEMA_VERSION:
        raise ValueError("scenario comparison result: unsupported schema version")
    best = next(
        item for item in result["model_results"] if item["model"] == result["best_model"]
    )
    maximum = max(
        item["validation_mae"]["mean"] for item in result["model_results"]
    ) or 1.0
    model_rows = []
    bars = []
    for item in sorted(
        result["model_results"],
        key=lambda value: (value["validation_mae"]["mean"], value["model"]),
    ):
        selected = "선정" if item["model"] == result["best_model"] else ""
        model_rows.append(
            "<tr>"
            f"<td><strong>{html.escape(item['model_label'])}</strong><small>{html.escape(item['model'])}</small></td>"
            f"<td>{selected}</td>"
            f"<td>{_mean_std(item['validation_mae'])}</td>"
            f"<td>{_mean_std(item['test_mae'])}</td>"
            f"<td>{_mean_std(item['prediction_seconds_per_row'])}</td>"
            f"<td>{item['runs']}</td>"
            "</tr>"
        )
        width = item["validation_mae"]["mean"] / maximum * 100
        bars.append(
            "<div class=\"bar-row\">"
            f"<span>{html.escape(item['model_label'])}</span>"
            f"<div class=\"bar-track\"><i style=\"width:{width:.3f}%\"></i></div>"
            f"<strong>{_number(item['validation_mae']['mean'])}</strong>"
            "</div>"
        )

    matrix_head = "".join(
        f"<th>{html.escape(MODEL_LABELS[model])}</th>" for model in ALL_MODELS
    )
    matrix_rows = []
    for scenario_id, scenario_label, _ in SCENARIO_VARIANTS:
        cells = []
        for model_id in ALL_MODELS:
            item = next(
                value
                for value in result["scenario_results"]
                if value["scenario"] == scenario_id and value["model"] == model_id
            )
            cells.append(f"<td>{_mean_std(item['validation_mae'])}</td>")
        winner = next(
            value
            for value in result["scenario_winners"]
            if value["scenario"] == scenario_id
        )
        matrix_rows.append(
            "<tr>"
            f"<th>{html.escape(scenario_label)}<small>{html.escape(scenario_id)}</small></th>"
            f"{''.join(cells)}"
            f"<td>{html.escape(MODEL_LABELS[winner['model']])}</td>"
            "</tr>"
        )

    seed_rows = []
    for item in result["scenario_results"]:
        for seed_result in item["seed_results"]:
            seed_rows.append(
                "<tr>"
                f"<td>{html.escape(item['scenario_label'])}</td>"
                f"<td>{seed_result['seed']}</td>"
                f"<td>{html.escape(item['model_label'])}</td>"
                f"<td>{_number(seed_result['validation_mae'])}</td>"
                f"<td>{_number(seed_result['test_mae'])}</td>"
                "</tr>"
            )
    warning_items = "".join(
        f"<li>{html.escape(item)}</li>" for item in result["warnings"]
    )
    report_data = json.dumps(
        result, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("</", "<\\/")
    seeds = ", ".join(str(seed) for seed in result["config"]["seeds"])
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Module 3 다중 시나리오 알고리즘 비교</title>
<style>
:root {{ color-scheme:light dark; --bg:#f5f7fb; --panel:#fff; --text:#172033; --muted:#667085; --border:#dfe4ec; --accent:#2563eb; --warn:#b45309; }}
@media (prefers-color-scheme:dark) {{ :root {{ --bg:#10141c; --panel:#19202b; --text:#edf2f7; --muted:#aab4c3; --border:#344052; --accent:#60a5fa; --warn:#fbbf24; }} }}
* {{ box-sizing:border-box; }} body {{ margin:0; background:var(--bg); color:var(--text); font-family:system-ui,-apple-system,"Segoe UI",sans-serif; line-height:1.5; }}
main {{ width:min(1440px,calc(100% - 32px)); margin:32px auto 64px; }} h1,h2,p {{ margin-top:0; }} small,.muted {{ color:var(--muted); }} small {{ display:block; }}
.summary {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin:24px 0; }} .card,.panel {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; }}
.card {{ padding:16px; }} .card span {{ color:var(--muted); }} .card strong {{ display:block; margin-top:4px; font-size:1.45rem; }} .panel {{ padding:20px; margin-top:16px; overflow:hidden; }}
.table-wrap {{ overflow:auto; max-height:720px; }} table {{ width:100%; border-collapse:collapse; min-width:980px; }} th,td {{ border-bottom:1px solid var(--border); padding:9px; text-align:right; vertical-align:top; }} th:first-child,td:first-child {{ text-align:left; }}
.bar-row {{ display:grid; grid-template-columns:minmax(190px,1.2fr) minmax(220px,4fr) 80px; gap:12px; align-items:center; margin:12px 0; }} .bar-track {{ height:20px; background:var(--border); border-radius:5px; overflow:hidden; }} .bar-track i {{ display:block; height:100%; background:var(--accent); }}
.warning {{ border-left:4px solid var(--warn); }} @media (max-width:800px) {{ .summary {{ grid-template-columns:1fr; }} .bar-row {{ grid-template-columns:1fr 70px; }} .bar-track {{ grid-column:1/-1; grid-row:2; }} }}
</style>
</head>
<body><main>
<header><h1>Module 3 다중 시나리오 알고리즘 비교</h1><p class="muted">7개 수요 상황과 고정 seed 전체의 Validation MAE 평균으로 하나의 알고리즘을 선정합니다.</p></header>
<section class="summary">
  <div class="card"><span>선정 알고리즘</span><strong>{html.escape(best['model_label'])}</strong><small>{html.escape(best['model'])}</small></div>
  <div class="card"><span>Validation MAE 평균</span><strong>{_number(best['validation_mae']['mean'])}</strong><small>표준편차 {_number(best['validation_mae']['std'])}</small></div>
  <div class="card"><span>시나리오 × seed</span><strong>{result['scenario_count']} × {result['seed_count']}</strong><small>총 {result['run_count']}회 · seed {seeds}</small></div>
  <div class="card"><span>알고리즘</span><strong>{len(result['model_results'])}</strong><small>모든 구현 모델</small></div>
</section>
<section class="panel"><h2>전체 Validation MAE 평균</h2>{''.join(bars)}<p class="muted">낮을수록 좋으며 각 시나리오와 seed에 같은 가중치를 적용합니다.</p></section>
<section class="panel"><h2>전체 집계</h2><div class="table-wrap"><table><thead><tr><th>알고리즘</th><th>결과</th><th>Validation MAE 평균 ± 표준편차</th><th>Test MAE 평균 ± 표준편차</th><th>행당 예측 시간 평균 ± 표준편차</th><th>실행 수</th></tr></thead><tbody>{''.join(model_rows)}</tbody></table></div></section>
<section class="panel"><h2>상황별 Validation MAE</h2><div class="table-wrap"><table><thead><tr><th>상황</th>{matrix_head}<th>상황별 1위</th></tr></thead><tbody>{''.join(matrix_rows)}</tbody></table></div></section>
<section class="panel"><h2>seed별 상세 결과</h2><div class="table-wrap"><table><thead><tr><th>상황</th><th>seed</th><th>알고리즘</th><th>Validation MAE</th><th>Test MAE</th></tr></thead><tbody>{''.join(seed_rows)}</tbody></table></div></section>
<section class="panel warning"><h2>해석 시 주의사항</h2><ul>{warning_items}</ul></section>
</main><script type="application/json" id="module3-scenario-comparison-data">{report_data}</script></body>
</html>"""


def write_scenario_comparison_report(config, path, *, progress=None):
    """Evaluate the suite and write a new report without replacing old output."""
    result = evaluate_scenario_suite(config, progress=progress)
    document = build_scenario_comparison_html(result)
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
        description="Compare all Module 3 algorithms across scenarios and seeds"
    )
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        config = load_scenario_comparison_config(args.config)
        output = write_scenario_comparison_report(
            config,
            args.output,
            progress=lambda index, total, scenario, seed: print(
                f"[{index}/{total}] {scenario}, seed={seed}", flush=True
            ),
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Generated Module 3 scenario comparison report: {output}")


if __name__ == "__main__":
    main()
