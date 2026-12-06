"""Compare every Module 3 predictor and Module 4 policy combination."""

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from html import escape
import json
from itertools import product
import math
from pathlib import Path

from module1_simulation import Simulation, load_config
from module2_preprocessing import build_simulation_features
from module3_prediction import (
    evaluate_predictor,
    load_model_rows,
    predict,
    train_model,
)
from module3_prediction.baseline import FEATURE_COLUMNS, MODELS
from module3_prediction.predictors import EXTENDED_MODELS, FULL_LAG_COLUMNS
from module3_prediction.training import validate_training_rows
from module4_dispatch import DISPATCH_STRATEGIES, REPOSITION_STRATEGIES
from scripts.evaluate_end_to_end import (
    _advance_history,
    _policy_result,
    _zone_for_origin,
)
from scripts.receding_horizon import run_receding_horizon
from scripts.visualize_end_to_end import (
    HISTORY_INTERVALS,
    HISTORY_INTERVAL_SECONDS,
    LIVE_START_SECONDS,
    VISUAL_CALLS,
    build_history_calls,
)


ALL_MODELS = (*MODELS, *EXTENDED_MODELS)
MODEL_LABELS = {
    "rolling-mean-12": "과거 60분 평균",
    "recent-trend": "최근 추세 보정",
    "damped-holt": "감쇠 Holt 추세",
    "poisson-regression": "Poisson 회귀",
    "hist-gradient-boosting-poisson": "Histogram Gradient Boosting Poisson",
}
EVALUATION_DURATION_SECONDS = 1800
EVALUATION_END_SECONDS = LIVE_START_SECONDS + EVALUATION_DURATION_SECONDS
POLICY_CONFIGURATIONS = tuple(product(DISPATCH_STRATEGIES, REPOSITION_STRATEGIES))
METRICS = (
    ("완료 호출", "completed_live_calls", "max"),
    ("미처리 호출", "pending_live_calls", "min"),
    ("평균 대기시간 (s)", "mean_live_wait_seconds", "min"),
    ("최대 대기시간 (s)", "max_live_wait_seconds", "min"),
    ("전체 대기시간 (s)", "total_live_wait_seconds", "min"),
    ("픽업 거리 (m)", "pickup_distance_m", "min"),
    ("재배치 거리 (m)", "reposition_distance_m", "min"),
    ("공차 거리 (m)", "empty_distance_m", "min"),
    ("전체 운행 거리 (m)", "fleet_distance_m", "min"),
    ("대기 절감/재배치 km (s/km)", "wait_saved_per_reposition_km", "max"),
    ("총 공차시간 (s)", "total_empty_seconds", "min"),
    ("실차율 (%)", "occupancy_rate_percent", "max"),
    ("대기 시간 (s)", "idle_seconds", "min"),
    ("픽업 이동시간 (s)", "pickup_seconds", "min"),
    ("재배치 시간 (s)", "reposition_seconds", "min"),
    ("거부 명령", "rejected_commands", "min"),
)


@dataclass(frozen=True)
class _LegacyPredictor:
    model_id: str
    lag_columns: tuple[str, ...] = FULL_LAG_COLUMNS

    def predict(self, features):
        return predict(
            {name: features[name] for name in FEATURE_COLUMNS},
            model=self.model_id,
        )


def prepare_predictors(train_rows, validation_rows):
    """Tune all Module 3 models without using Test and return reusable predictors."""
    train_rows, train_lags = validate_training_rows(train_rows)
    validation_rows, validation_lags = validate_training_rows(validation_rows)
    if train_lags != validation_lags:
        raise ValueError("train and validation rows must use the same lag feature shape")
    if train_lags != FULL_LAG_COLUMNS:
        raise ValueError(
            "Module 4 all-model report requires complete lag_1 through lag_12 inputs"
        )
    if (
        train_rows[-1]["prediction_time_seconds"]
        >= validation_rows[0]["prediction_time_seconds"]
    ):
        raise ValueError("train rows must end before validation rows begin")

    predictors = {}
    metadata = {}
    for model_id in MODELS:
        predictor = _LegacyPredictor(model_id)
        metrics = evaluate_predictor(validation_rows, predictor)
        predictors[model_id] = predictor
        metadata[model_id] = {
            "validation_mae": metrics["overall_mae"],
            "hyperparameters": None,
        }
    for model_id in EXTENDED_MODELS:
        outcome = train_model(train_rows, validation_rows, model_id=model_id)
        predictors[model_id] = outcome.predictor
        metadata[model_id] = {
            "validation_mae": outcome.manifest["validation_metrics"]["overall_mae"],
            "hyperparameters": outcome.manifest["hyperparameters"],
        }
    return predictors, metadata


def _metric_extrema(results):
    extrema = {}
    for _, field, direction in METRICS:
        values = [
            item["metrics"][field]
            for item in results
            if item["metrics"].get(field) is not None
        ]
        extrema[field] = (
            max(values) if direction == "max" else min(values)
        ) if values else None
    return extrema


def build_comparison_calls():
    """Return calls spanning all six future five-minute intervals."""
    calls = [dict(call) for call in VISUAL_CALLS]
    later_hotspots = ((0, 2), (0, 0), (2, 0), (1, 2), (2, 2))
    offsets = (20, 20, 23, 120)
    for interval, hotspot in enumerate(later_hotspots, start=1):
        interval_start = LIVE_START_SECONDS + interval * 300
        for sequence, offset in enumerate(offsets, start=1):
            calls.append(
                {
                    "call_id": f"live-{interval + 1:02d}-{sequence:02d}",
                    "requested_at_seconds": interval_start + offset,
                    "origin": list(hotspot),
                    "destination": [2 - hotspot[0], 2 - hotspot[1]],
                }
            )
    return calls


def _forecast_provider(predictor):
    def provide(observation):
        features = build_simulation_features(
            observation,
            complete_since_seconds=0,
            coverage_evidence="Complete deterministic synthetic simulation history",
            full_lags=tuple(predictor.lag_columns) == FULL_LAG_COLUMNS,
        )
        return [predictor.predict(row) for row in features]

    return provide


def evaluate_policies(predictors, model_metadata=None):
    """Run every Module 3 model and Module 4 policy with rolling replanning."""
    if set(predictors) != set(ALL_MODELS):
        raise ValueError("predictors: expected every implemented Module 3 model exactly once")
    model_metadata = model_metadata or {
        model: {"validation_mae": None, "hyperparameters": None}
        for model in ALL_MODELS
    }
    if set(model_metadata) != set(ALL_MODELS):
        raise ValueError("model_metadata: expected every implemented Module 3 model")

    future_calls = build_comparison_calls()
    base_simulation = Simulation(
        load_config("configs/module1_demo.toml"),
        [*build_history_calls(), *future_calls],
    )
    _advance_history(base_simulation)
    observation = base_simulation.observe()
    before_metrics = observation["metrics"]
    actual_h1_counts = Counter(
        _zone_for_origin(call["origin"])
        for call in future_calls
        if LIVE_START_SECONDS
        <= call["requested_at_seconds"]
        < LIVE_START_SECONDS + 300
    )

    forecast_summaries = {}
    policy_results = []
    for model_id in ALL_MODELS:
        provider = _forecast_provider(predictors[model_id])
        initial_forecasts = provider(observation)
        forecast_h1 = {
            forecast["zone_id"]: forecast["predictions"][0]["predicted_demand"]
            for forecast in initial_forecasts
        }
        actual_h1 = {
            zone: actual_h1_counts.get(zone, 0) for zone in sorted(forecast_h1)
        }
        forecast_h1_mae = sum(
            abs(forecast_h1[zone] - actual_h1[zone]) for zone in forecast_h1
        ) / len(forecast_h1)
        forecast_summaries[model_id] = {
            **model_metadata[model_id],
            "forecast_h1": dict(sorted(forecast_h1.items())),
            "actual_h1": actual_h1,
            "forecast_h1_mae": forecast_h1_mae,
        }

        for dispatch_strategy, reposition_strategy in POLICY_CONFIGURATIONS:
            simulation = deepcopy(base_simulation)
            run = run_receding_horizon(
                simulation,
                end_time_seconds=EVALUATION_END_SECONDS,
                forecast_provider=provider,
                dispatch_strategy=dispatch_strategy,
                reposition_strategy=reposition_strategy,
            )
            first_plan = run["replans"][0]["plan"]
            metrics = _policy_result(
                simulation,
                before_metrics,
                run["dispatch_decisions"],
                policy=first_plan["policy"],
            )
            metrics["total_empty_seconds"] = sum(
                metrics[field]
                for field in ("idle_seconds", "pickup_seconds", "reposition_seconds")
            )
            total_available_seconds = (
                metrics["total_empty_seconds"] + metrics["occupied_seconds"]
            )
            metrics["occupancy_rate_percent"] = (
                metrics["occupied_seconds"] / total_available_seconds * 100
                if total_available_seconds
                else 0.0
            )
            reposition_decisions = [
                decision
                for replan in run["replans"]
                for decision in replan["plan"]["decisions"]
                if decision["type"] == "reposition"
            ]
            metrics["reposition_distance_m"] = sum(
                decision["reposition_distance_m"]
                for decision in reposition_decisions
            )
            policy_results.append(
                {
                    "model": model_id,
                    "dispatch_strategy": dispatch_strategy,
                    "reposition_strategy": reposition_strategy,
                    "plan_schema_version": first_plan["schema_version"],
                    "policy": first_plan["policy"],
                    "replan_count": len(run["replans"]),
                    "reposition_commands": len(reposition_decisions),
                    "reposition_decisions": reposition_decisions,
                    "replans": run["replans"],
                    "metrics": metrics,
                }
            )

    for item in policy_results:
        baseline = next(
            candidate
            for candidate in policy_results
            if candidate["model"] == item["model"]
            and candidate["dispatch_strategy"] == item["dispatch_strategy"]
            and candidate["reposition_strategy"] == "none"
        )
        wait_saved = (
            baseline["metrics"]["total_live_wait_seconds"]
            - item["metrics"]["total_live_wait_seconds"]
        )
        item["metrics"]["wait_seconds_saved_vs_none"] = wait_saved
        item["metrics"]["empty_distance_delta_vs_none_m"] = (
            item["metrics"]["empty_distance_m"]
            - baseline["metrics"]["empty_distance_m"]
        )
        reposition_km = item["metrics"]["reposition_distance_m"] / 1000
        item["metrics"]["wait_saved_per_reposition_km"] = (
            wait_saved / reposition_km if reposition_km else None
        )

    history_counts = Counter(
        _zone_for_origin(call["origin"]) for call in build_history_calls()
    )
    return {
        "schema_version": "module4-model-policy-comparison-0.4",
        "scope": (
            "Every implemented Module 3 model and Module 4 policy with "
            "five-minute replanning over one deterministic 30-minute scenario"
        ),
        "models": list(ALL_MODELS),
        "prediction_time_seconds": LIVE_START_SECONDS,
        "evaluation_end_seconds": EVALUATION_END_SECONDS,
        "evaluation_duration_seconds": EVALUATION_DURATION_SECONDS,
        "replanning_interval_seconds": 300,
        "history": {
            "interval_seconds": HISTORY_INTERVAL_SECONDS,
            "interval_count": HISTORY_INTERVALS,
            "call_count": len(build_history_calls()),
            "calls_by_zone": dict(sorted(history_counts.items())),
        },
        "forecast_summaries": forecast_summaries,
        "policy_results": policy_results,
        "comparison_note": (
            "This report compares all combinations and does not select an overall "
            "winner. Final selection requires separately agreed multi-scenario and "
            "multi-seed evaluation criteria."
        ),
    }


def _number(value):
    if value is None:
        return "—"
    return f"{value:.2f}" if isinstance(value, float) else str(value)


def _policy_table(results):
    extrema = _metric_extrema(results)
    header = "".join(
        f"<th><code>{escape(item['dispatch_strategy'])}</code><br>"
        f"<code>{escape(item['reposition_strategy'])}</code></th>"
        for item in results
    )
    rows = []
    for label, field, _ in METRICS:
        cells = []
        for item in results:
            value = item["metrics"].get(field)
            is_best = (
                value is not None
                and extrema[field] is not None
                and math.isclose(value, extrema[field], rel_tol=0, abs_tol=1e-9)
            )
            class_name = "best" if is_best else ""
            cells.append(f'<td class="{class_name}">{_number(value)}</td>')
        rows.append(f"<tr><th>{escape(label)}</th>{''.join(cells)}</tr>")
    return (
        "<div class=\"table-wrap\"><table><thead><tr><th>지표</th>"
        f"{header}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def build_html_report(result):
    """Build one standalone Korean report for all model-policy combinations."""
    policy_results = result["policy_results"]
    model_rows = "".join(
        "<tr>"
        f"<th>{escape(MODEL_LABELS[model])}<br><code>{escape(model)}</code></th>"
        f"<td>{_number(result['forecast_summaries'][model]['validation_mae'])}</td>"
        f"<td>{_number(result['forecast_summaries'][model]['forecast_h1_mae'])}</td>"
        f"<td>{escape(json.dumps(result['forecast_summaries'][model]['hyperparameters'], ensure_ascii=False))}</td>"
        "</tr>"
        for model in result["models"]
    )
    model_sections = "".join(
        f"<section class=\"panel\"><h2>{escape(MODEL_LABELS[model])}</h2>"
        f"<p class=\"legend\"><code>{escape(model)}</code>의 Module 4 정책 8개 비교</p>"
        f"{_policy_table([item for item in policy_results if item['model'] == model])}"
        "</section>"
        for model in result["models"]
    )
    policy_details = "".join(
        f"<details><summary><code>{escape(item['model'])}</code> + "
        f"<code>{escape(item['dispatch_strategy'])}</code> + "
        f"<code>{escape(item['reposition_strategy'])}</code> — "
        f"재계획 {item['replan_count']}회, 재배치 {item['reposition_commands']}대</summary>"
        f"<pre>{escape(json.dumps(item, indent=2, ensure_ascii=False, allow_nan=False))}</pre>"
        "</details>"
        for item in policy_results
    )
    raw = escape(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Module 3 × Module 4 전체 조합 비교</title>
<style>
:root{{--bg:#f3f5f8;--panel:#fff;--text:#17202a;--muted:#66717f;--line:#dce2e8;--accent:#155eef;--best:#e6f6ec}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,"Segoe UI",sans-serif;line-height:1.5}}
main{{width:min(1500px,calc(100% - 28px));margin:28px auto 60px}} h1,h2,p{{margin-top:0}}
.hero,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:20px;margin-bottom:16px}}
.hero{{border-left:6px solid var(--accent)}} .scope,.legend{{color:var(--muted)}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}} .card{{padding:14px;background:var(--bg);border-radius:10px}}
.card span{{display:block;color:var(--muted)}} .card strong{{font-size:1.2rem}}
.table-wrap{{overflow:auto}} table{{width:100%;border-collapse:collapse;white-space:nowrap}}
th,td{{padding:9px 10px;border-bottom:1px solid var(--line);text-align:right}} th:first-child{{text-align:left;position:sticky;left:0;background:var(--panel)}}
thead th{{vertical-align:bottom}} td.best{{background:var(--best);font-weight:700}} code,pre{{font-family:ui-monospace,Consolas,monospace}}
pre{{overflow:auto;background:#111827;color:#e5e7eb;padding:14px;border-radius:9px;font-size:.8rem}} details{{border-top:1px solid var(--line);padding:10px 0}}
summary{{cursor:pointer}} @media(max-width:800px){{.cards{{grid-template-columns:1fr}} main{{width:calc(100% - 18px);margin-top:10px}}}}
</style></head><body><main>
<section class="hero"><h1>Module 3 × Module 4 전체 조합 비교</h1>
<p class="scope">예측 모델 {len(result['models'])}종 × 배차 {len(DISPATCH_STRATEGIES)}종 × 재배치 {len(REPOSITION_STRATEGIES)}종, 총 {len(policy_results)}개 조합을 동일한 30분 합성 시나리오에서 비교합니다. 모든 조합은 5분마다 현재 관측으로 다시 예측하고 재계획합니다.</p>
<div class="cards"><div class="card"><span>비교 조합</span><strong>{len(policy_results)}개</strong></div>
<div class="card"><span>예측 모델</span><strong>{len(result['models'])}종</strong></div>
<div class="card"><span>배차 정책</span><strong>{len(DISPATCH_STRATEGIES)}종</strong></div>
<div class="card"><span>재배치 정책</span><strong>{len(REPOSITION_STRATEGIES)}종</strong></div></div>
<p class="legend">이 보고서는 전체 우승 조합을 선정하지 않습니다. 각 모델 표의 초록색은 해당 모델의 8개 정책 중 지표별 최솟값 또는 최댓값만 표시하며, 최종 최적 조합을 의미하지 않습니다.</p></section>
<section class="panel"><h2>예측 모델 입력과 초기 H1</h2><div class="table-wrap"><table><thead><tr><th>모델</th><th>Validation MAE</th><th>초기 H1 MAE</th><th>학습 설정</th></tr></thead><tbody>{model_rows}</tbody></table></div></section>
{model_sections}
<section class="panel"><h2>조합별 재계획 기록과 원시 지표</h2>{policy_details}</section>
<section class="panel"><details><summary>전체 원본 JSON</summary><pre>{raw}</pre></details></section>
</main></body></html>"""


def write_html_report(result, requested_path):
    requested = Path(requested_path)
    requested.parent.mkdir(parents=True, exist_ok=True)
    output = requested
    suffix = 2
    while output.exists():
        output = requested.with_name(f"{requested.stem}_{suffix}{requested.suffix}")
        suffix += 1
    output.write_text(build_html_report(result), encoding="utf-8")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare every Module 3 model and Module 4 policy combination"
    )
    parser.add_argument("--train", required=True)
    parser.add_argument("--validation", required=True)
    parser.add_argument(
        "--output",
        default="data/generated/module4_policy_comparison.html",
        help="HTML output path; an existing report is preserved with a numbered suffix",
    )
    args = parser.parse_args(argv)
    predictors, metadata = prepare_predictors(
        load_model_rows(args.train),
        load_model_rows(args.validation),
    )
    result = evaluate_policies(predictors, metadata)
    output = write_html_report(result, args.output)
    print(f"Generated report: {output}")
    print(
        json.dumps(
            {
                "model_count": len(result["models"]),
                "combination_count": len(result["policy_results"]),
            },
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
