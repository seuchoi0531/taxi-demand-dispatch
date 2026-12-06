"""Reusable five-minute forecast/replan loop for Module 1-4 experiments."""

import math

from module4_dispatch import build_plan


REPLANNING_INTERVAL_SECONDS = 300
DECISION_INTERVAL_SECONDS = 1


def _positive_interval(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name}: expected a finite positive number")
    return value


def run_receding_horizon(
    simulation,
    *,
    end_time_seconds,
    forecast_provider,
    dispatch_strategy,
    reposition_strategy,
    replanning_interval_seconds=REPLANNING_INTERVAL_SECONDS,
    decision_interval_seconds=DECISION_INTERVAL_SECONDS,
):
    """Reforecast/reposition on boundaries and dispatch between boundaries.

    The provider receives only the current public observation. The experiment
    runner executes the first plan, advances one decision interval, and repeats.
    """
    if not callable(forecast_provider):
        raise ValueError("forecast_provider: expected a callable")
    replan_interval = _positive_interval(
        replanning_interval_seconds, "replanning_interval_seconds"
    )
    decision_interval = _positive_interval(
        decision_interval_seconds, "decision_interval_seconds"
    )
    start_time = simulation.time_seconds
    if (
        type(end_time_seconds) not in (int, float)
        or not math.isfinite(end_time_seconds)
        or end_time_seconds <= start_time
    ):
        raise ValueError("end_time_seconds: expected a finite time after the current time")
    if not math.isclose(start_time % replan_interval, 0, rel_tol=0, abs_tol=1e-9):
        raise ValueError("simulation time: expected a replanning boundary")

    tick_seconds = simulation.config.tick_seconds
    ticks_per_decision = round(decision_interval / tick_seconds)
    if ticks_per_decision <= 0 or not math.isclose(
        ticks_per_decision * tick_seconds,
        decision_interval,
        rel_tol=0,
        abs_tol=1e-9,
    ):
        raise ValueError(
            "decision_interval_seconds: expected an exact multiple of simulation tick"
        )
    duration = end_time_seconds - start_time
    decision_count = round(duration / decision_interval)
    if not math.isclose(
        decision_count * decision_interval, duration, rel_tol=0, abs_tol=1e-9
    ):
        raise ValueError(
            "end_time_seconds: expected an exact number of decision intervals"
        )
    decisions_per_replan = round(replan_interval / decision_interval)
    if not math.isclose(
        decisions_per_replan * decision_interval,
        replan_interval,
        rel_tol=0,
        abs_tol=1e-9,
    ):
        raise ValueError(
            "replanning_interval_seconds: expected an exact number of decision intervals"
        )

    replans = []
    dispatch_decisions = []
    for _ in range(decision_count):
        observation = simulation.observe()
        now = observation["time_seconds"]
        is_replanning_boundary = math.isclose(
            now % replan_interval, 0, rel_tol=0, abs_tol=1e-9
        )
        if is_replanning_boundary:
            forecasts = forecast_provider(observation)
            plan = build_plan(
                observation,
                block_size_m=simulation.config.block_size_m,
                forecasts=forecasts,
                dispatch_strategy=dispatch_strategy,
                reposition_strategy=reposition_strategy,
            )
            replans.append(
                {
                    "time_seconds": now,
                    "model": forecasts[0]["model"],
                    "forecast_h1": {
                        forecast["zone_id"]: forecast["predictions"][0][
                            "predicted_demand"
                        ]
                        for forecast in forecasts
                    },
                    "forecast_horizons": {
                        forecast["zone_id"]: [
                            prediction["predicted_demand"]
                            for prediction in forecast["predictions"]
                        ]
                        for forecast in forecasts
                    },
                    "plan": plan,
                }
            )
        else:
            plan = build_plan(
                observation,
                block_size_m=simulation.config.block_size_m,
                dispatch_strategy=dispatch_strategy,
                reposition_strategy="none",
            )
        for command in plan["commands"]:
            simulation.apply_command(command)
        dispatch_decisions.extend(
            decision for decision in plan["decisions"] if decision["type"] == "dispatch"
        )
        simulation.advance(ticks_per_decision)

    return {
        "start_time_seconds": start_time,
        "end_time_seconds": simulation.time_seconds,
        "replanning_interval_seconds": replan_interval,
        "decision_interval_seconds": decision_interval,
        "replans": replans,
        "dispatch_decisions": dispatch_decisions,
    }
