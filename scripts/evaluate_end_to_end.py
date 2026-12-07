"""Evaluate the public Module 1-4 flow and write a self-contained HTML report."""

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from html import escape
import json
from pathlib import Path

from module1_simulation import Simulation, load_config
from module2_preprocessing import (
    build_dataset,
    build_simulation_features,
    generate_scenario_bundle,
)
from module3_prediction import (
    HIST_GRADIENT_BOOSTING_MODEL,
    load_artifact,
    predict,
    train_model,
)
from module4_dispatch import (
    DISPATCH_STRATEGIES,
    REPOSITION_STRATEGIES,
    build_plan,
)
from scripts.visualize_end_to_end import (
    HISTORY_INTERVALS,
    HISTORY_INTERVAL_SECONDS,
    LIVE_START_SECONDS,
    MODELS,
    VISUAL_CALLS,
    build_history_calls,
)
from scripts.receding_horizon import run_receding_horizon


EVALUATION_END_SECONDS = LIVE_START_SECONDS + 200
PATTERN_EVALUATION_SECONDS = 1800
PATTERN_INTERVAL_COUNT = 288
PATTERN_BASE_CALLS_PER_INTERVAL = 12
PATTERN_TICK_SECONDS = 0.05
PATTERN_SCENARIOS = {
    "stable": {"scenario_type": "stable"},
    "trend-increase": {
        "scenario_type": "trend",
        "trend_direction": "increase",
    },
    "trend-decrease": {
        "scenario_type": "trend",
        "trend_direction": "decrease",
    },
    "moving-hotspot": {"scenario_type": "moving_hotspot"},
    "shock-spike": {
        "scenario_type": "shock",
        "shock_direction": "spike",
    },
    "shock-drop": {
        "scenario_type": "shock",
        "shock_direction": "drop",
    },
    "random": {"scenario_type": "random"},
}


def _apply_plan(
    simulation,
    *,
    forecasts=None,
    dispatch_strategy=None,
    reposition_strategy=None,
):
    plan = build_plan(
        simulation.observe(),
        block_size_m=simulation.config.block_size_m,
        forecasts=forecasts,
        dispatch_strategy=dispatch_strategy,
        reposition_strategy=reposition_strategy,
    )
    for command in plan["commands"]:
        simulation.apply_command(command)
    return plan


def _new_simulation():
    calls = [*build_history_calls(), *(dict(call) for call in VISUAL_CALLS)]
    return Simulation(load_config("configs/module1_demo.toml"), calls)


def _pattern_live_start(scenario):
    if scenario.startswith("shock-"):
        interval = max(
            0,
            min(PATTERN_INTERVAL_COUNT - 1, round(PATTERN_INTERVAL_COUNT * 0.925))
            - 1,
        )
    else:
        interval = PATTERN_INTERVAL_COUNT * 85 // 100
    return interval * 300


def _pattern_calls(scenario, seed):
    bundle = generate_scenario_bundle(
        seed=seed,
        interval_count=PATTERN_INTERVAL_COUNT,
        base_calls_per_interval=PATTERN_BASE_CALLS_PER_INTERVAL,
        start_seconds=0,
        tick_seconds=PATTERN_TICK_SECONDS,
        **PATTERN_SCENARIOS[scenario],
    )
    source_live_start = _pattern_live_start(scenario)
    source_start = source_live_start - LIVE_START_SECONDS
    source_end = source_live_start + PATTERN_EVALUATION_SECONDS
    calls = []
    history_index = 0
    live_index = 0
    for call in bundle["scenario"]["calls"]:
        requested_at = call["requested_at_seconds"]
        if not source_start <= requested_at < source_end:
            continue
        if requested_at >= source_live_start:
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
        raise ValueError("scenario: expected both history and evaluation calls")
    return bundle, source_live_start, calls


def _advance_history(simulation):
    ticks_per_second = round(1 / simulation.config.tick_seconds)
    for _ in range(LIVE_START_SECONDS):
        _apply_plan(simulation)
        simulation.advance(ticks_per_second)


def _forecast_provider(*, model, artifact_outcome):
    def provide(observation):
        features = build_simulation_features(
            observation,
            complete_since_seconds=0,
            coverage_evidence="Complete deterministic synthetic simulation history",
            full_lags=(
                artifact_outcome is not None
                and len(artifact_outcome.predictor.lag_columns) == 12
            ),
        )
        return [
            artifact_outcome.predictor.predict(row)
            if artifact_outcome is not None
            else predict(row, model=model)
            for row in features
        ]

    return provide


def _run_live(simulation, *, dispatch_strategy="nearest-idle"):
    decisions = []
    ticks = round(
        (EVALUATION_END_SECONDS - LIVE_START_SECONDS)
        / simulation.config.tick_seconds
    )
    for _ in range(ticks):
        plan = _apply_plan(
            simulation,
            dispatch_strategy=dispatch_strategy,
            reposition_strategy="none",
        )
        decisions.extend(plan["decisions"])
        simulation.advance(1)
    return decisions


def _zone_for_origin(origin):
    return f"zone-{min(origin[0], 2)}-{min(origin[1], 2)}"


def _fleet_metric(metrics, field):
    return sum(taxi[field] for taxi in metrics["by_taxi"].values())


def _policy_result(simulation, before_metrics, decisions, *, policy):
    observation = simulation.observe()
    metrics = observation["metrics"]
    live = [
        passenger for passenger in observation["passengers"]
        if passenger["call_id"].startswith("live-")
    ]
    pickup_distance = sum(
        decision["pickup_distance_m"] for decision in decisions
        if decision["type"] == "dispatch"
        and decision["call_id"].startswith("live-")
    )
    return {
        "policy": policy,
        "completed_live_calls": sum(passenger["state"] == "completed" for passenger in live),
        "pending_live_calls": sum(passenger["state"] != "completed" for passenger in live),
        "mean_live_wait_seconds": sum(passenger["wait_seconds"] for passenger in live) / len(live),
        "max_live_wait_seconds": max(passenger["wait_seconds"] for passenger in live),
        "total_live_wait_seconds": sum(passenger["wait_seconds"] for passenger in live),
        "pickup_distance_m": pickup_distance,
        "fleet_distance_m": _fleet_metric(metrics, "distance_m")
        - _fleet_metric(before_metrics, "distance_m"),
        "empty_distance_m": _fleet_metric(metrics, "empty_distance_m")
        - _fleet_metric(before_metrics, "empty_distance_m"),
        "idle_seconds": _fleet_metric(metrics, "idle_seconds")
        - _fleet_metric(before_metrics, "idle_seconds"),
        "pickup_seconds": _fleet_metric(metrics, "pickup_seconds")
        - _fleet_metric(before_metrics, "pickup_seconds"),
        "occupied_seconds": _fleet_metric(metrics, "occupied_seconds")
        - _fleet_metric(before_metrics, "occupied_seconds"),
        "reposition_seconds": _fleet_metric(metrics, "reposition_seconds")
        - _fleet_metric(before_metrics, "reposition_seconds"),
        "rejected_commands": metrics["rejected_commands"]
        - before_metrics["rejected_commands"],
    }


def _reposition_decisions(run):
    return [
        decision
        for replan in run["replans"]
        for decision in replan["plan"]["decisions"]
        if decision["type"] == "reposition"
    ]


def _add_reposition_metrics(result, decisions):
    result["reposition_commands"] = len(decisions)
    result["reposition_distance_m"] = sum(
        decision["reposition_distance_m"] for decision in decisions
    )


def _resolve_prediction_source(model, artifact):
    if model is not None and artifact is not None:
        raise ValueError("model and artifact are mutually exclusive")
    if model is None:
        model = "rolling-mean-12"
    if model not in MODELS:
        raise ValueError(f"model: expected one of {', '.join(MODELS)}")
    artifact_outcome = load_artifact(artifact) if artifact is not None else None
    selected_model = (
        artifact_outcome.predictor.model_id if artifact_outcome is not None else model
    )
    return model, artifact_outcome, selected_model


def _evaluate_pattern_scenario(
    model,
    *,
    artifact,
    scenario,
    seed,
    train_scenario_hgb,
    dispatch_strategy,
    reposition_strategy,
):
    if scenario not in PATTERN_SCENARIOS:
        raise ValueError(
            "scenario: expected one of " + ", ".join(PATTERN_SCENARIOS)
        )
    if type(seed) is not int:
        raise ValueError("seed: expected an integer")
    bundle, source_live_start, calls = _pattern_calls(scenario, seed)
    training_validation_mae = None
    training_hyperparameters = None
    if train_scenario_hgb:
        if model is not None or artifact is not None:
            raise ValueError(
                "train_scenario_hgb cannot be combined with model or artifact"
            )
        dataset = build_dataset(
            bundle["scenario"],
            bundle["coverage"],
            start_seconds=bundle["manifest"]["start_seconds"],
            end_seconds=bundle["manifest"]["end_seconds"],
            tick_seconds=PATTERN_TICK_SECONDS,
            source_kind="synthetic",
            coverage_evidence=bundle["manifest"]["scenario_id"],
            full_lags=True,
        )
        artifact_outcome = train_model(
            dataset["splits"]["train"],
            dataset["splits"]["validation"],
            model_id=HIST_GRADIENT_BOOSTING_MODEL,
        )
        model = None
        selected_model = artifact_outcome.predictor.model_id
        training_validation_mae = artifact_outcome.manifest["validation_metrics"][
            "overall_mae"
        ]
        training_hyperparameters = artifact_outcome.manifest["hyperparameters"]
    else:
        model, artifact_outcome, selected_model = _resolve_prediction_source(
            model, artifact
        )
    simulation_config = replace(
        load_config("configs/module1_demo.toml"), tick_seconds=PATTERN_TICK_SECONDS
    )
    base_simulation = Simulation(simulation_config, calls)
    _advance_history(base_simulation)
    observation = base_simulation.observe()
    before_metrics = observation["metrics"]
    provider = _forecast_provider(model=model, artifact_outcome=artifact_outcome)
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
    forecast_mae = sum(
        abs(forecast_h1[zone] - actual_h1[zone]) for zone in forecast_h1
    ) / len(forecast_h1)

    forecast_simulation = deepcopy(base_simulation)
    control_simulation = deepcopy(base_simulation)
    evaluation_end = LIVE_START_SECONDS + PATTERN_EVALUATION_SECONDS
    forecast_run = run_receding_horizon(
        forecast_simulation,
        end_time_seconds=evaluation_end,
        forecast_provider=provider,
        dispatch_strategy=dispatch_strategy,
        reposition_strategy=reposition_strategy,
    )
    control_run = run_receding_horizon(
        control_simulation,
        end_time_seconds=evaluation_end,
        forecast_provider=provider,
        dispatch_strategy=dispatch_strategy,
        reposition_strategy="none",
    )
    forecast_plan = forecast_run["replans"][0]["plan"]
    control_plan = control_run["replans"][0]["plan"]
    forecast_result = _policy_result(
        forecast_simulation,
        before_metrics,
        forecast_run["dispatch_decisions"],
        policy=forecast_plan["policy"],
    )
    control_result = _policy_result(
        control_simulation,
        before_metrics,
        control_run["dispatch_decisions"],
        policy=control_plan["policy"],
    )
    reposition_decisions = _reposition_decisions(forecast_run)
    _add_reposition_metrics(forecast_result, reposition_decisions)
    _add_reposition_metrics(control_result, _reposition_decisions(control_run))
    forecast_result["wait_seconds_saved_vs_control"] = (
        control_result["total_live_wait_seconds"]
        - forecast_result["total_live_wait_seconds"]
    )
    control_result["wait_seconds_saved_vs_control"] = 0.0

    history_calls = [
        call for call in calls if call["call_id"].startswith("history-")
    ]
    history_counts = Counter(_zone_for_origin(call["origin"]) for call in history_calls)
    return {
        "schema_version": "end-to-end-evaluation-0.2",
        "scope": "Patterned synthetic scenario policy comparison",
        "model": selected_model,
        "artifact": str(artifact) if artifact is not None else None,
        "scenario": scenario,
        "seed": seed,
        "scenario_manifest_id": bundle["manifest"]["scenario_id"],
        "source_live_start_seconds": source_live_start,
        "dispatch_strategy": dispatch_strategy,
        "reposition_strategy": reposition_strategy,
        "prediction_time_seconds": LIVE_START_SECONDS,
        "evaluation_end_seconds": evaluation_end,
        "history": {
            "interval_seconds": HISTORY_INTERVAL_SECONDS,
            "interval_count": HISTORY_INTERVALS,
            "call_count": len(history_calls),
            "calls_by_zone": dict(sorted(history_counts.items())),
        },
        "evaluation_call_count": sum(
            call["call_id"].startswith("live-") for call in calls
        ),
        "forecast_h1": dict(sorted(forecast_h1.items())),
        "actual_h1": actual_h1,
        "forecast_h1_mae": forecast_mae,
        "training_validation_mae": training_validation_mae,
        "training_hyperparameters": training_hyperparameters,
        "replan_count": len(forecast_run["replans"]),
        "reposition_plan": forecast_plan,
        "reposition_decisions": reposition_decisions,
        "forecast_policy": forecast_result,
        "control_policy": control_result,
    }


def evaluate_scenario(
    model=None,
    *,
    artifact=None,
    scenario=None,
    seed=44,
    train_scenario_hgb=False,
    dispatch_strategy="nearest-idle",
    reposition_strategy="forecast-surplus-greedy",
):
    """Run forecast and control policies over the same hidden future scenario."""
    if dispatch_strategy not in DISPATCH_STRATEGIES:
        raise ValueError(
            "dispatch_strategy: expected one of " + ", ".join(DISPATCH_STRATEGIES)
        )
    if reposition_strategy not in REPOSITION_STRATEGIES:
        raise ValueError(
            "reposition_strategy: expected one of "
            + ", ".join(REPOSITION_STRATEGIES)
        )
    if train_scenario_hgb and scenario is None:
        raise ValueError("train_scenario_hgb requires scenario")
    if scenario is not None:
        return _evaluate_pattern_scenario(
            model,
            artifact=artifact,
            scenario=scenario,
            seed=seed,
            train_scenario_hgb=train_scenario_hgb,
            dispatch_strategy=dispatch_strategy,
            reposition_strategy=reposition_strategy,
        )
    model, artifact_outcome, selected_model = _resolve_prediction_source(model, artifact)
    forecast_simulation = _new_simulation()
    control_simulation = _new_simulation()
    _advance_history(forecast_simulation)
    _advance_history(control_simulation)

    forecast_observation = forecast_simulation.observe()
    control_observation = control_simulation.observe()
    before_forecast_metrics = forecast_observation["metrics"]
    before_control_metrics = control_observation["metrics"]

    features = build_simulation_features(
        forecast_observation,
        complete_since_seconds=0,
        coverage_evidence="Complete deterministic synthetic simulation history",
        full_lags=(
            artifact_outcome is not None
            and len(artifact_outcome.predictor.lag_columns) == 12
        ),
    )
    forecasts = [
        artifact_outcome.predictor.predict(row)
        if artifact_outcome is not None
        else predict(row, model=model)
        for row in features
    ]
    forecast_h1 = {
        forecast["zone_id"]: forecast["predictions"][0]["predicted_demand"]
        for forecast in forecasts
    }
    actual_h1 = Counter(
        _zone_for_origin(call["origin"])
        for call in VISUAL_CALLS
        if LIVE_START_SECONDS <= call["requested_at_seconds"] < LIVE_START_SECONDS + 300
    )
    forecast_mae = sum(
        abs(forecast_h1[zone] - actual_h1.get(zone, 0))
        for zone in sorted(forecast_h1)
    ) / len(forecast_h1)

    reposition_plan = _apply_plan(
        forecast_simulation,
        forecasts=forecasts,
        dispatch_strategy=dispatch_strategy,
        reposition_strategy=reposition_strategy,
    )
    forecast_decisions = _run_live(
        forecast_simulation, dispatch_strategy=dispatch_strategy
    )
    control_decisions = _run_live(
        control_simulation, dispatch_strategy=dispatch_strategy
    )
    forecast_result = _policy_result(
        forecast_simulation,
        before_forecast_metrics,
        forecast_decisions,
        policy=reposition_plan["policy"],
    )
    control_result = _policy_result(
        control_simulation,
        before_control_metrics,
        control_decisions,
        policy=dispatch_strategy,
    )
    reposition_decisions = [
        decision
        for decision in reposition_plan["decisions"]
        if decision["type"] == "reposition"
    ]
    _add_reposition_metrics(forecast_result, reposition_decisions)
    _add_reposition_metrics(control_result, [])
    forecast_result["wait_seconds_saved_vs_control"] = (
        control_result["total_live_wait_seconds"]
        - forecast_result["total_live_wait_seconds"]
    )
    control_result["wait_seconds_saved_vs_control"] = 0.0

    history_counts = Counter(
        _zone_for_origin(call["origin"]) for call in build_history_calls()
    )
    return {
        "schema_version": "end-to-end-evaluation-0.1",
        "scope": "Single synthetic scenario policy comparison",
        "model": selected_model,
        "artifact": str(artifact) if artifact is not None else None,
        "dispatch_strategy": dispatch_strategy,
        "reposition_strategy": reposition_strategy,
        "prediction_time_seconds": LIVE_START_SECONDS,
        "evaluation_end_seconds": EVALUATION_END_SECONDS,
        "history": {
            "interval_seconds": HISTORY_INTERVAL_SECONDS,
            "interval_count": HISTORY_INTERVALS,
            "call_count": len(build_history_calls()),
            "calls_by_zone": dict(sorted(history_counts.items())),
        },
        "forecast_h1": forecast_h1,
        "actual_h1": {
            zone: actual_h1.get(zone, 0) for zone in sorted(forecast_h1)
        },
        "forecast_h1_mae": forecast_mae,
        "reposition_plan": reposition_plan,
        "reposition_decisions": reposition_decisions,
        "forecast_policy": forecast_result,
        "control_policy": control_result,
    }


def _number(value):
    return f"{value:.2f}" if isinstance(value, float) else str(value)


def build_html_report(result):
    """Build a standalone report of one policy-comparison experiment."""
    forecast = result["forecast_policy"]
    control = result["control_policy"]
    zone_cells = "".join(
        f'<article class="zone"><h3>{escape(zone)}</h3>'
        f'<p>history <strong>{result["history"]["calls_by_zone"][zone]}</strong></p>'
        f'<p>forecast <strong>{result["forecast_h1"][zone]:.2f}</strong></p>'
        f'<p>actual <strong>{result["actual_h1"][zone]}</strong></p></article>'
        for zone in result["forecast_h1"]
    )
    comparison_fields = (
        ("Completed live calls", "completed_live_calls"),
        ("Mean live wait (s)", "mean_live_wait_seconds"),
        ("Total live wait (s)", "total_live_wait_seconds"),
        ("Pickup distance (m)", "pickup_distance_m"),
        ("Empty distance (m)", "empty_distance_m"),
        ("Idle time (s)", "idle_seconds"),
        ("Pickup travel time (s)", "pickup_seconds"),
        ("Occupied time (s)", "occupied_seconds"),
        ("Reposition commands", "reposition_commands"),
        ("Reposition distance (m)", "reposition_distance_m"),
        ("Reposition time (s)", "reposition_seconds"),
        ("Wait saved vs control (s)", "wait_seconds_saved_vs_control"),
        ("Rejected commands", "rejected_commands"),
    )
    comparison_rows = "".join(
        f"<tr><td>{escape(label)}</td><td>{_number(control[field])}</td>"
        f"<td>{_number(forecast[field])}</td></tr>"
        for label, field in comparison_fields
    )
    decisions = "".join(
        f'<li><strong>{escape(item["taxi_id"])}</strong>: '
        f'{escape(item["source_zone_id"])} → {escape(item["target_zone_id"])}; '
        f'forecast {item["forecast_demand"]:.2f}, distance '
        f'{item["reposition_distance_m"]:.1f} m</li>'
        for item in result["reposition_decisions"]
    )
    scenario_card = (
        f'<div class="card"><span>시나리오</span><strong>{escape(result["scenario"])}'
        f' · seed {result["seed"]}</strong></div>'
        if result.get("scenario") is not None
        else ""
    )
    validation_card = (
        '<div class="card"><span>Validation MAE</span>'
        f'<strong>{result["training_validation_mae"]:.3f}</strong></div>'
        if result.get("training_validation_mae") is not None
        else ""
    )
    raw = escape(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Module 1-4 통합 평가</title>
<style>
:root{{--bg:#f4f6f8;--panel:#fff;--text:#17202a;--muted:#66717f;--line:#dce2e8;--accent:#2563eb}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,"Segoe UI",sans-serif;line-height:1.5}}
main{{width:min(1080px,calc(100% - 32px));margin:32px auto 64px}} h1,h2,h3,p{{margin-top:0}}
.hero,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:22px;margin-bottom:16px}}
.hero{{border-left:6px solid var(--accent)}} .scope{{color:var(--muted)}}
.cards{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:18px}} .card{{background:var(--bg);border-radius:10px;padding:14px;min-width:0}}
.card-wide{{grid-column:1/-1}} .card span{{display:block;color:var(--muted)}} .card strong{{display:block;font-size:1.45rem;overflow-wrap:anywhere}}
.zones{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}} .zone{{padding:13px;border:1px solid var(--line);border-radius:10px}}
.zone h3{{margin-bottom:8px}} .zone p{{display:flex;justify-content:space-between;margin:3px 0;color:var(--muted)}}
table{{width:100%;border-collapse:collapse}} th,td{{padding:9px 10px;border-bottom:1px solid var(--line);text-align:right}} th:first-child,td:first-child{{text-align:left}}
code,pre{{font-family:ui-monospace,Consolas,monospace}}
pre{{overflow:auto;background:#111827;color:#e5e7eb;padding:16px;border-radius:10px;font-size:.8rem}} li{{margin:7px 0}}
@media(max-width:700px){{.cards,.zones{{grid-template-columns:1fr}} .card-wide{{grid-column:auto}} main{{width:calc(100% - 20px);margin-top:12px}}}}
</style></head><body><main>
<section class="hero"><h1>Module 1–4 정책 비교 실험</h1>
<p class="scope">단일 합성 시나리오에서 예측 사용 정책과 미사용 대조군의 실행 결과를 비교합니다. 통합 완료 판정이나 실제 데이터에서의 성능을 의미하지 않습니다.</p>
<div class="cards"><div class="card card-wide"><span>알고리즘</span><strong>{escape(result["model"])}</strong></div>
<div class="card card-wide"><span>Policy</span><strong>{escape(forecast["policy"])}</strong></div>
{scenario_card}<div class="card"><span>H1 forecast MAE</span><strong>{result["forecast_h1_mae"]:.3f}</strong></div>{validation_card}</div></section>
<section class="panel"><h2>정책 비교</h2><table><thead><tr><th>Metric</th><th>{escape(control["policy"])}</th><th>{escape(forecast["policy"])}</th></tr></thead><tbody>{comparison_rows}</tbody></table></section>
<section class="panel"><h2>구역별 과거·예측·실제 H1 수요</h2><p class="scope">H1은 t=3600부터 5분 구간입니다.</p><div class="zones">{zone_cells}</div></section>
<section class="panel"><h2>재배치 결정</h2><ul>{decisions or '<li>재배치 없음</li>'}</ul></section>
<section class="panel"><details><summary>원본 평가 JSON</summary><pre>{raw}</pre></details></section>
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


def main():
    parser = argparse.ArgumentParser(description="Evaluate and report the Module 1-4 flow")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--model", choices=MODELS)
    source.add_argument(
        "--artifact",
        help="trusted local Module 3 artifact directory",
    )
    source.add_argument(
        "--train-scenario-hgb",
        action="store_true",
        help="train HGB from the selected scenario train/validation splits before evaluation",
    )
    parser.add_argument(
        "--dispatch-strategy",
        choices=DISPATCH_STRATEGIES,
        default="nearest-idle",
    )
    parser.add_argument(
        "--reposition-strategy",
        choices=REPOSITION_STRATEGIES,
        default="forecast-surplus-greedy",
    )
    parser.add_argument(
        "--scenario",
        choices=PATTERN_SCENARIOS,
        help="optional Module 2 patterned scenario; evaluates 60 minutes of history and 30 minutes of future",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=44,
        help="Module 2 scenario seed (default: 44)",
    )
    parser.add_argument(
        "--output",
        default="data/generated/end_to_end_report.html",
        help="HTML output path; an existing report is preserved with a numbered suffix",
    )
    args = parser.parse_args()
    result = evaluate_scenario(
        args.model,
        artifact=args.artifact,
        scenario=args.scenario,
        seed=args.seed,
        train_scenario_hgb=args.train_scenario_hgb,
        dispatch_strategy=args.dispatch_strategy,
        reposition_strategy=args.reposition_strategy,
    )
    output = write_html_report(result, args.output)
    print(f"Generated report: {output}")
    print(json.dumps({
        "forecast_pickup_distance_m": result["forecast_policy"]["pickup_distance_m"],
        "control_pickup_distance_m": result["control_policy"]["pickup_distance_m"],
        "forecast_mean_wait_seconds": result["forecast_policy"]["mean_live_wait_seconds"],
        "control_mean_wait_seconds": result["control_policy"]["mean_live_wait_seconds"],
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
