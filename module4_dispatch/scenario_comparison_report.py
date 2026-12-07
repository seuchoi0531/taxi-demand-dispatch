"""Compare all eight Module 4 policies on seven seed-44 demand scenarios."""

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import replace
import html
import json
import math
from pathlib import Path
import statistics
import tomllib

from module1_simulation import Simulation, load_config
from module2_preprocessing import build_dataset, build_simulation_features, generate_scenario_bundle
from module3_prediction import train_model
from module3_prediction.predictors import FULL_LAG_COLUMNS
from scripts.evaluate_end_to_end import _advance_history, _policy_result, _zone_for_origin
from scripts.receding_horizon import run_receding_horizon
from scripts.visualize_end_to_end import LIVE_START_SECONDS

from . import DISPATCH_STRATEGIES, REPOSITION_STRATEGIES


CONFIG_SCHEMA_VERSION = "module4-scenario-policy-comparison-0.1"
REPORT_SCHEMA_VERSION = "module4-scenario-policy-comparison-report-0.1"
MODEL_ID = "hist-gradient-boosting-poisson"
EVALUATION_DURATION_SECONDS = 1800
SCENARIOS = (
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
POLICIES = tuple(
    (dispatch, reposition)
    for dispatch in DISPATCH_STRATEGIES
    for reposition in REPOSITION_STRATEGIES
)
CONFIG_FIELDS = {
    "schema_version",
    "seed",
    "model",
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
    if config["seed"] != 44:
        raise ValueError("seed: this presentation comparison is fixed to 44")
    if config["model"] != MODEL_ID:
        raise ValueError(f"model: this comparison is fixed to {MODEL_ID}")
    if type(config["interval_count"]) is not int or config["interval_count"] < 120:
        raise ValueError("interval_count: expected at least 120 intervals")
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


def load_config_file(path):
    """Load and strictly validate the fixed presentation experiment config."""
    with Path(path).open("rb") as stream:
        return _validate_config(tomllib.load(stream))


def _source_live_start(config, scenario_id):
    """Choose a Test window without consulting any policy outcome."""
    start = config["start_seconds"]
    count = config["interval_count"]
    if scenario_id.startswith("shock-"):
        interval = max(0, min(count - 1, round(count * 0.925)) - 1)
    else:
        interval = count * 85 // 100
    live_start = start + interval * 300
    end = start + count * 300
    if live_start - 3600 < start or live_start + EVALUATION_DURATION_SECONDS > end:
        raise ValueError(f"{scenario_id}: selected evaluation window is outside the scenario")
    return live_start


def _comparison_calls(bundle, source_live_start):
    """Crop and rebase 60 minutes of history plus 30 minutes of hidden future."""
    source_start = source_live_start - LIVE_START_SECONDS
    source_end = source_live_start + EVALUATION_DURATION_SECONDS
    calls = []
    history_index = 0
    live_index = 0
    for call in bundle["scenario"]["calls"]:
        requested_at = call["requested_at_seconds"]
        if not source_start <= requested_at < source_end:
            continue
        is_live = requested_at >= source_live_start
        if is_live:
            live_index += 1
            call_id = f"live-{live_index:04d}"
        else:
            history_index += 1
            call_id = f"history-{history_index:04d}"
        calls.append(
            {
                "call_id": call_id,
                "requested_at_seconds": requested_at - source_start,
                "origin": list(call["origin"]),
                "destination": list(call["destination"]),
            }
        )
    if not history_index or not live_index:
        raise ValueError("evaluation window: expected both history and live calls")
    return calls


def _forecast_provider(predictor):
    def provide(observation):
        features = build_simulation_features(
            observation,
            complete_since_seconds=0,
            coverage_evidence="Complete cropped seed-44 synthetic scenario history",
            full_lags=tuple(predictor.lag_columns) == FULL_LAG_COLUMNS,
        )
        return [predictor.predict(row) for row in features]

    return provide


def _performance_key(item):
    metrics = item["metrics"]
    return (
        -metrics["completed_live_calls"],
        metrics["pending_live_calls"],
        metrics["total_live_wait_seconds"],
        metrics["empty_distance_m"],
        metrics["rejected_commands"],
    )


def _assign_scenario_ranks(results):
    previous = None
    rank = 0
    ordered = sorted(
        results,
        key=lambda item: (
            _performance_key(item),
            item["dispatch_strategy"],
            item["reposition_strategy"],
        ),
    )
    for position, item in enumerate(ordered, start=1):
        current = _performance_key(item)
        if current != previous:
            rank = position
            previous = current
        item["scenario_rank"] = rank


def evaluate_policy_set(predictor, calls, *, tick_seconds):
    """Run one trained HGB predictor with every Module 4 policy."""
    simulation_config = replace(
        load_config("configs/module1_demo.toml"), tick_seconds=tick_seconds
    )
    base_simulation = Simulation(simulation_config, calls)
    _advance_history(base_simulation)
    observation = base_simulation.observe()
    before_metrics = observation["metrics"]
    provider = _forecast_provider(predictor)
    initial_forecasts = provider(observation)
    forecast_h1 = {
        forecast["zone_id"]: forecast["predictions"][0]["predicted_demand"]
        for forecast in initial_forecasts
    }
    actual_counts = Counter(
        _zone_for_origin(call["origin"])
        for call in calls
        if call["call_id"].startswith("live-")
        and LIVE_START_SECONDS
        <= call["requested_at_seconds"]
        < LIVE_START_SECONDS + 300
    )
    actual_h1 = {zone: actual_counts.get(zone, 0) for zone in sorted(forecast_h1)}
    forecast_h1_mae = statistics.fmean(
        abs(forecast_h1[zone] - actual_h1[zone]) for zone in forecast_h1
    )

    results = []
    for dispatch_strategy, reposition_strategy in POLICIES:
        simulation = deepcopy(base_simulation)
        run = run_receding_horizon(
            simulation,
            end_time_seconds=LIVE_START_SECONDS + EVALUATION_DURATION_SECONDS,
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
        total_seconds = metrics["total_empty_seconds"] + metrics["occupied_seconds"]
        metrics["occupancy_rate_percent"] = (
            metrics["occupied_seconds"] / total_seconds * 100 if total_seconds else 0.0
        )
        reposition_decisions = [
            decision
            for replan in run["replans"]
            for decision in replan["plan"]["decisions"]
            if decision["type"] == "reposition"
        ]
        metrics["reposition_distance_m"] = sum(
            decision["reposition_distance_m"] for decision in reposition_decisions
        )
        results.append(
            {
                "dispatch_strategy": dispatch_strategy,
                "reposition_strategy": reposition_strategy,
                "policy": first_plan["policy"],
                "replan_count": len(run["replans"]),
                "reposition_commands": len(reposition_decisions),
                "metrics": metrics,
            }
        )

    for item in results:
        baseline = next(
            candidate
            for candidate in results
            if candidate["dispatch_strategy"] == item["dispatch_strategy"]
            and candidate["reposition_strategy"] == "none"
        )
        wait_saved = (
            baseline["metrics"]["total_live_wait_seconds"]
            - item["metrics"]["total_live_wait_seconds"]
        )
        reposition_km = item["metrics"]["reposition_distance_m"] / 1000
        item["metrics"]["wait_seconds_saved_vs_none"] = wait_saved
        item["metrics"]["wait_saved_per_reposition_km"] = (
            wait_saved / reposition_km if reposition_km else None
        )
    _assign_scenario_ranks(results)
    return {
        "forecast_h1": dict(sorted(forecast_h1.items())),
        "actual_h1": actual_h1,
        "forecast_h1_mae": forecast_h1_mae,
        "policy_results": results,
    }


def _aggregate(scenario_results):
    rows = []
    for dispatch_strategy, reposition_strategy in POLICIES:
        matches = [
            item
            for scenario in scenario_results
            for item in scenario["policy_results"]
            if item["dispatch_strategy"] == dispatch_strategy
            and item["reposition_strategy"] == reposition_strategy
        ]
        rows.append(
            {
                "dispatch_strategy": dispatch_strategy,
                "reposition_strategy": reposition_strategy,
                "scenario_wins": sum(item["scenario_rank"] == 1 for item in matches),
                "mean_scenario_rank": statistics.fmean(
                    item["scenario_rank"] for item in matches
                ),
                "completed_live_calls": sum(
                    item["metrics"]["completed_live_calls"] for item in matches
                ),
                "pending_live_calls": sum(
                    item["metrics"]["pending_live_calls"] for item in matches
                ),
                "mean_live_wait_seconds": statistics.fmean(
                    item["metrics"]["mean_live_wait_seconds"] for item in matches
                ),
                "total_live_wait_seconds": sum(
                    item["metrics"]["total_live_wait_seconds"] for item in matches
                ),
                "reposition_distance_m": sum(
                    item["metrics"]["reposition_distance_m"] for item in matches
                ),
                "empty_distance_m": sum(
                    item["metrics"]["empty_distance_m"] for item in matches
                ),
                "occupancy_rate_percent": statistics.fmean(
                    item["metrics"]["occupancy_rate_percent"] for item in matches
                ),
            }
        )
    return sorted(
        rows,
        key=lambda item: (
            item["mean_scenario_rank"],
            -item["scenario_wins"],
            -item["completed_live_calls"],
            item["total_live_wait_seconds"],
            item["empty_distance_m"],
            item["dispatch_strategy"],
            item["reposition_strategy"],
        ),
    )


def evaluate_scenario_suite(config, *, progress=None):
    """Train HGB and compare eight policies in all seven fixed-seed scenarios."""
    config = _validate_config(config)
    scenario_results = []
    for index, (scenario_id, label, settings) in enumerate(SCENARIOS, start=1):
        if progress is not None:
            progress(index, len(SCENARIOS), scenario_id)
        bundle = generate_scenario_bundle(
            seed=config["seed"],
            interval_count=config["interval_count"],
            base_calls_per_interval=config["base_calls_per_interval"],
            start_seconds=config["start_seconds"],
            tick_seconds=config["tick_seconds"],
            **settings,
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
        outcome = train_model(
            dataset["splits"]["train"],
            dataset["splits"]["validation"],
            model_id=MODEL_ID,
        )
        source_live_start = _source_live_start(config, scenario_id)
        calls = _comparison_calls(bundle, source_live_start)
        evaluation = evaluate_policy_set(
            outcome.predictor, calls, tick_seconds=config["tick_seconds"]
        )
        scenario_results.append(
            {
                "scenario": scenario_id,
                "scenario_label": label,
                "scenario_manifest_id": bundle["manifest"]["scenario_id"],
                "source_live_start_seconds": source_live_start,
                "history_call_count": sum(
                    call["call_id"].startswith("history-") for call in calls
                ),
                "live_call_count": sum(
                    call["call_id"].startswith("live-") for call in calls
                ),
                "validation_mae": outcome.manifest["validation_metrics"]["overall_mae"],
                "hyperparameters": outcome.manifest["hyperparameters"],
                **evaluation,
            }
        )
    aggregate = _aggregate(scenario_results)
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "scope": "HGB Poisson, seed 44, seven scenarios, all eight Module 4 policies",
        "config": config,
        "scenario_count": len(SCENARIOS),
        "policy_count": len(POLICIES),
        "combination_count": len(SCENARIOS) * len(POLICIES),
        "ranking_rule": (
            "Within each scenario: completed calls descending, pending calls ascending, "
            "total wait ascending, empty distance ascending, rejected commands ascending. "
            "The overall aid is the equal-weight mean of the seven scenario ranks."
        ),
        "aggregate_results": aggregate,
        "scenario_results": scenario_results,
        "presentation_leader": {
            "dispatch_strategy": aggregate[0]["dispatch_strategy"],
            "reposition_strategy": aggregate[0]["reposition_strategy"],
        },
        "warnings": [
            "seed 44의 대표 예시이므로 여러 seed에 대한 통계적 최적 정책을 확정하지 않습니다.",
            "합성 시나리오 결과는 실제 도시에서의 성능을 입증하지 않습니다.",
            "shock 시나리오는 Test 구간의 충격 창, 나머지는 Test 시작 창을 사용합니다.",
        ],
    }


def _number(value, digits=2):
    if value is None:
        return "—"
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def _policy_name(item):
    return f"{item['dispatch_strategy']} + {item['reposition_strategy']}"


def build_html_report(result):
    """Build a standalone Korean presentation report."""
    if result.get("schema_version") != REPORT_SCHEMA_VERSION:
        raise ValueError("result: unsupported schema_version")
    leader = result["aggregate_results"][0]
    aggregate_rows = "".join(
        "<tr>"
        f"<td>{rank}</td><td><code>{html.escape(_policy_name(item))}</code></td>"
        f"<td>{item['scenario_wins']}</td><td>{_number(item['mean_scenario_rank'])}</td>"
        f"<td>{item['completed_live_calls']}</td><td>{item['pending_live_calls']}</td>"
        f"<td>{_number(item['mean_live_wait_seconds'])}</td>"
        f"<td>{_number(item['total_live_wait_seconds'])}</td>"
        f"<td>{_number(item['reposition_distance_m'])}</td>"
        f"<td>{_number(item['empty_distance_m'])}</td>"
        f"<td>{_number(item['occupancy_rate_percent'])}</td>"
        "</tr>"
        for rank, item in enumerate(result["aggregate_results"], start=1)
    )
    scenario_sections = []
    for scenario in result["scenario_results"]:
        rows = "".join(
            "<tr>"
            f"<td>{item['scenario_rank']}</td>"
            f"<td><code>{html.escape(_policy_name(item))}</code></td>"
            f"<td>{item['metrics']['completed_live_calls']}</td>"
            f"<td>{item['metrics']['pending_live_calls']}</td>"
            f"<td>{_number(item['metrics']['mean_live_wait_seconds'])}</td>"
            f"<td>{_number(item['metrics']['total_live_wait_seconds'])}</td>"
            f"<td>{_number(item['metrics']['pickup_distance_m'])}</td>"
            f"<td>{_number(item['metrics']['reposition_distance_m'])}</td>"
            f"<td>{_number(item['metrics']['empty_distance_m'])}</td>"
            f"<td>{_number(item['metrics']['occupancy_rate_percent'])}</td>"
            f"<td>{_number(item['metrics']['wait_saved_per_reposition_km'])}</td>"
            "</tr>"
            for item in sorted(scenario["policy_results"], key=lambda value: value["scenario_rank"])
        )
        scenario_sections.append(
            f"<section class=\"panel\"><h2>{html.escape(scenario['scenario_label'])}"
            f" <small>{html.escape(scenario['scenario'])}</small></h2>"
            f"<p class=\"muted\">HGB Validation MAE {_number(scenario['validation_mae'], 4)} · "
            f"초기 H1 MAE {_number(scenario['forecast_h1_mae'], 4)} · "
            f"이력 {scenario['history_call_count']}건 · 평가 호출 {scenario['live_call_count']}건 · "
            f"원본 평가 시작 {scenario['source_live_start_seconds']}초</p>"
            "<div class=\"table-wrap\"><table><thead><tr><th>순위</th><th>정책</th>"
            "<th>완료</th><th>미완료</th><th>평균 대기(s)</th><th>총 대기(s)</th>"
            "<th>픽업 거리(m)</th><th>재배치 거리(m)</th><th>공차 거리(m)</th>"
            "<th>실차율(%)</th><th>대기 절감/재배치 km</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div></section>"
        )
    warnings = "".join(f"<li>{html.escape(item)}</li>" for item in result["warnings"])
    raw = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace(
        "</", "<\\/"
    )
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Module 4 시나리오별 정책 비교</title>
<style>
:root{{--bg:#f4f7fb;--panel:#fff;--text:#172033;--muted:#667085;--line:#dfe4ec;--accent:#2563eb;--good:#e8f7ee}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,"Segoe UI",sans-serif;line-height:1.5}}
main{{width:min(1500px,calc(100% - 28px));margin:28px auto 60px}}h1,h2,p{{margin-top:0}}small,.muted{{color:var(--muted)}}
.hero,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:20px;margin-bottom:16px}}.hero{{border-left:6px solid var(--accent)}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}.card{{padding:14px;background:var(--bg);border-radius:10px}}.card span{{display:block;color:var(--muted)}}.card strong{{font-size:1.25rem}}
.table-wrap{{overflow:auto}}table{{width:100%;border-collapse:collapse;white-space:nowrap}}th,td{{padding:9px 10px;border-bottom:1px solid var(--line);text-align:right}}th:nth-child(2),td:nth-child(2){{text-align:left}}tbody tr:first-child{{background:var(--good)}}
code{{font-family:ui-monospace,Consolas,monospace}}.warning{{border-left:4px solid #b45309}}@media(max-width:800px){{.cards{{grid-template-columns:1fr}}main{{width:calc(100% - 18px);margin-top:10px}}}}
</style></head><body><main>
<section class="hero"><h1>Module 4 시나리오별 정책 비교</h1>
<p class="muted">HGB Poisson 예측 모델을 고정하고 seed 44의 7개 수요 시나리오에서 배차 2종 × 재배치 4종, 총 8개 정책을 비교했습니다. 각 정책은 5분마다 현재 관측으로 다시 예측하고 재계획합니다.</p>
<div class="cards"><div class="card"><span>예측 모델</span><strong>HGB Poisson</strong></div><div class="card"><span>시나리오</span><strong>7개</strong></div><div class="card"><span>정책</span><strong>8개</strong></div><div class="card"><span>비교 실행</span><strong>{result['combination_count']}개</strong></div></div>
<p><strong>발표용 종합 선두:</strong> <code>{html.escape(_policy_name(leader))}</code> · 평균 시나리오 순위 {_number(leader['mean_scenario_rank'])}. seed 44의 대표 비교 결과이며 최종 통계적 최적 정책이라는 뜻은 아닙니다.</p></section>
<section class="panel"><h2>7개 시나리오 종합</h2><p class="muted">각 시나리오를 같은 가중치로 두고 서비스 완료, 미완료, 총 대기시간, 공차거리 순으로 순위를 계산했습니다.</p><div class="table-wrap"><table><thead><tr><th>종합 순위</th><th>정책</th><th>1위 횟수</th><th>평균 순위</th><th>완료 합계</th><th>미완료 합계</th><th>평균 대기(s)</th><th>총 대기(s)</th><th>재배치 거리(m)</th><th>공차 거리(m)</th><th>평균 실차율(%)</th></tr></thead><tbody>{aggregate_rows}</tbody></table></div></section>
{''.join(scenario_sections)}
<section class="panel warning"><h2>해석 주의사항</h2><ul>{warnings}</ul></section>
</main><script type="application/json" id="module4-scenario-comparison-data">{raw}</script></body></html>"""


def write_report(config, path, *, progress=None):
    """Evaluate the suite and preserve any existing report with a numbered suffix."""
    result = evaluate_scenario_suite(config, progress=progress)
    requested = Path(path)
    requested.parent.mkdir(parents=True, exist_ok=True)
    output = requested
    suffix = 2
    while output.exists():
        output = requested.with_name(f"{requested.stem}_{suffix}{requested.suffix}")
        suffix += 1
    output.write_text(build_html_report(result), encoding="utf-8")
    return output, result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare eight Module 4 policies on seven seed-44 scenarios"
    )
    parser.add_argument(
        "--config",
        default="configs/module4_scenario_policy_comparison.toml",
    )
    parser.add_argument(
        "--output",
        default="data/generated/module4_scenario_policy_comparison.html",
    )
    args = parser.parse_args(argv)
    try:
        config = load_config_file(args.config)
        output, result = write_report(
            config,
            args.output,
            progress=lambda index, total, scenario: print(
                f"[{index}/{total}] {scenario}", flush=True
            ),
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Generated Module 4 scenario policy report: {output}")
    print(json.dumps(result["presentation_leader"], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
