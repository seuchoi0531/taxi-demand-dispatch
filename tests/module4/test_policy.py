from copy import deepcopy
from itertools import permutations

import pytest

from module4_dispatch import build_plan
from module4_dispatch.policy import _minimum_assignment


BLOCK_SIZE_M = 20.0


def taxi(taxi_id, node, *, state="idle", call_id=None):
    x, y = node
    return {
        "taxi_id": taxi_id,
        "x_m": x * BLOCK_SIZE_M,
        "y_m": y * BLOCK_SIZE_M,
        "heading_degrees": 0.0,
        "distance_m": 0.0,
        "state": state,
        "call_id": call_id,
        "zone_id": f"zone-{min(x, 2)}-{min(y, 2)}",
    }


def passenger(call_id, origin, requested_at, *, state="waiting", taxi_id=None):
    return {
        "call_id": call_id,
        "origin": list(origin),
        "destination": [3, 3],
        "requested_at_seconds": requested_at,
        "state": state,
        "taxi_id": taxi_id,
        "assigned_at_seconds": None,
        "picked_up_at_seconds": None,
        "completed_at_seconds": None,
        "x_m": origin[0] * BLOCK_SIZE_M,
        "y_m": origin[1] * BLOCK_SIZE_M,
        "wait_seconds": 300 - requested_at,
    }


def observation(*, taxis, passengers=(), time_seconds=300):
    return {
        "schema_version": "0.1",
        "tick": 300,
        "time_seconds": time_seconds,
        "taxis": list(taxis),
        "passengers": list(passengers),
        "metrics": {},
    }


def forecasts(
    demands=None,
    *,
    prediction_time=300,
    model="recent-trend",
    schema_version="module3-forecast-0.1",
):
    demands = demands or {}
    result = []
    for x in range(3):
        for y in range(3):
            zone_id = f"zone-{x}-{y}"
            demand = demands.get(zone_id, 0.0)
            horizon_values = (
                list(demand)
                if isinstance(demand, (list, tuple))
                else [demand] * 6
            )
            if len(horizon_values) != 6:
                raise ValueError("test forecast requires six horizon values")
            result.append({
                "schema_version": schema_version,
                "model": model,
                "prediction_time_seconds": prediction_time,
                "zone_id": zone_id,
                "interval_seconds": 300,
                "predictions": [
                    {
                        "horizon": horizon,
                        "interval_start_seconds": prediction_time + (horizon - 1) * 300,
                        "predicted_demand": horizon_values[horizon - 1],
                    }
                    for horizon in range(1, 7)
                ],
            })
    return result


def test_dispatches_oldest_call_to_nearest_idle_taxi_with_stable_ties():
    state = observation(
        taxis=[taxi("taxi-b", (0, 0)), taxi("taxi-a", (2, 0)), taxi("taxi-busy", (1, 1), state="occupied", call_id="call-x")],
        passengers=[passenger("call-new", (0, 0), 200), passenger("call-old", (1, 0), 100)],
    )

    plan = build_plan(state, block_size_m=BLOCK_SIZE_M)

    assert plan["policy"] == "nearest-idle"
    assert plan["commands"] == [
        {"type": "dispatch", "taxi_id": "taxi-a", "call_id": "call-old"},
        {"type": "dispatch", "taxi_id": "taxi-b", "call_id": "call-new"},
    ]
    assert plan["decisions"][0]["pickup_distance_m"] == 20.0
    assert plan["decisions"][0]["wait_seconds"] == 200


def test_global_min_cost_dispatch_preserves_fifo_and_reduces_total_pickup_cost():
    state = observation(
        taxis=[taxi("taxi-a", (0, 0)), taxi("taxi-b", (3, 0))],
        passengers=[
            passenger("call-old", (1, 0), 100),
            passenger("call-new", (0, 0), 200),
        ],
    )

    nearest = build_plan(state, block_size_m=BLOCK_SIZE_M)
    optimized = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        dispatch_strategy="global-min-cost",
    )

    assert optimized["schema_version"] == "module4-plan-0.2"
    assert optimized["policy"] == "global-min-cost"
    assert optimized["commands"] == [
        {"type": "dispatch", "taxi_id": "taxi-b", "call_id": "call-old"},
        {"type": "dispatch", "taxi_id": "taxi-a", "call_id": "call-new"},
    ]
    assert sum(item["pickup_distance_m"] for item in optimized["decisions"]) == 40
    assert sum(item["pickup_distance_m"] for item in nearest["decisions"]) == 80


def test_global_min_cost_dispatch_never_skips_an_older_call():
    state = observation(
        taxis=[taxi("taxi-a", (0, 0))],
        passengers=[
            passenger("call-new", (0, 0), 200),
            passenger("call-old", (3, 3), 100),
        ],
    )

    plan = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        dispatch_strategy="global-min-cost",
    )

    assert plan["commands"] == [
        {"type": "dispatch", "taxi_id": "taxi-a", "call_id": "call-old"}
    ]


@pytest.mark.parametrize(
    "costs",
    [
        [[4, 1], [2, 3]],
        [[9, 2, 7], [6, 4, 3]],
        [[10, 3, 8], [2, 7, 5], [6, 4, 1]],
        [[1, 1, 1], [1, 1, 1]],
    ],
)
def test_hungarian_assignment_matches_brute_force_optimum(costs):
    assignment = _minimum_assignment(costs)
    actual = sum(costs[row][column] for row, column in enumerate(assignment))
    expected = min(
        sum(costs[row][column] for row, column in enumerate(columns))
        for columns in permutations(range(len(costs[0])), len(costs))
    )
    assert actual == expected


def test_hungarian_assignment_breaks_full_ties_by_sorted_column_order():
    assert _minimum_assignment([[1, 1], [1, 1]]) == [0, 1]


def test_global_dispatch_uses_only_reachable_assignment_edges():
    state = observation(
        taxis=[taxi("taxi-a", (0, 0)), taxi("taxi-b", (2, 0))],
        passengers=[
            passenger("call-1", (0, 0), 100),
            passenger("call-2", (1, 0), 200),
        ],
    )

    def cost_provider(taxi_value, destination, block_size):
        reachable = {
            ("taxi-a", (1, 0)): 10,
            ("taxi-b", (0, 0)): 20,
        }
        return reachable.get((taxi_value["taxi_id"], tuple(destination)))

    plan = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        dispatch_strategy="global-min-cost",
        cost_provider=cost_provider,
    )
    assert plan["commands"] == [
        {"type": "dispatch", "taxi_id": "taxi-b", "call_id": "call-1"},
        {"type": "dispatch", "taxi_id": "taxi-a", "call_id": "call-2"},
    ]


def test_forecast_repositions_only_idle_taxis_left_after_dispatch():
    state = observation(
        taxis=[taxi("taxi-a", (0, 0)), taxi("taxi-b", (0, 0)), taxi("taxi-c", (0, 0))],
        passengers=[passenger("call-1", (0, 0), 100)],
    )

    plan = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts({"zone-2-2": 2.0}),
    )

    assert plan["policy"] == "nearest-idle+forecast-surplus-reposition"
    assert plan["commands"] == [
        {"type": "dispatch", "taxi_id": "taxi-a", "call_id": "call-1"},
        {"type": "reposition", "taxi_id": "taxi-b", "destination": [2, 2]},
        {"type": "reposition", "taxi_id": "taxi-c", "destination": [2, 2]},
    ]
    assert all(item["taxi_id"] != "taxi-a" for item in plan["commands"][1:])
    assert plan["decisions"][1]["target_zone_id"] == "zone-2-2"


def test_forecast_keeps_supply_required_in_its_current_zone():
    state = observation(taxis=[taxi("taxi-a", (0, 0)), taxi("taxi-b", (2, 2))])
    plan = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts({"zone-0-0": 1.0, "zone-2-2": 1.0}),
    )
    assert plan["commands"] == []
    assert plan["decisions"] == []


def test_min_cost_flow_reposition_reduces_total_distance_against_greedy():
    state = observation(
        taxis=[taxi("taxi-a", (0, 0)), taxi("taxi-b", (2, 0))]
    )
    demand = {"zone-1-0": 1.0, "zone-0-2": 0.5}

    greedy = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts(demand),
        reposition_strategy="forecast-surplus-greedy",
    )
    optimized = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts(demand),
        reposition_strategy="forecast-surplus-min-cost-flow",
    )

    assert optimized["schema_version"] == "module4-plan-0.2"
    assert optimized["policy"] == "nearest-idle+forecast-min-cost-flow-reposition"
    assert optimized["commands"] == [
        {"type": "reposition", "taxi_id": "taxi-a", "destination": [0, 2]},
        {"type": "reposition", "taxi_id": "taxi-b", "destination": [1, 0]},
    ]
    assert sum(
        item["reposition_distance_m"] for item in optimized["decisions"]
    ) == 60
    assert sum(
        item["reposition_distance_m"] for item in greedy["decisions"]
    ) == 100


def test_mpc_repositions_for_later_demand_that_h1_only_policy_does_not_see():
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    demand = {"zone-2-2": [0, 0, 0, 0, 0, 6]}

    h1_only = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts(demand),
        reposition_strategy="forecast-surplus-min-cost-flow",
    )
    mpc = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts(demand),
        reposition_strategy="forecast-mpc-weighted-min-cost-flow",
    )

    assert h1_only["commands"] == []
    assert mpc["schema_version"] == "module4-plan-0.2"
    assert mpc["policy"] == (
        "nearest-idle+forecast-mpc-weighted-min-cost-flow-reposition"
    )
    assert mpc["commands"] == [
        {"type": "reposition", "taxi_id": "taxi-a", "destination": [2, 2]}
    ]
    assert mpc["decisions"][0]["forecast_demand"] == pytest.approx(6 / 21)


def test_mpc_matches_h1_min_cost_flow_when_all_horizons_are_equal():
    state = observation(
        taxis=[taxi("taxi-a", (0, 0)), taxi("taxi-b", (2, 0))]
    )
    demand = {"zone-1-0": 1.0, "zone-0-2": 0.5}
    forecasts_value = forecasts(demand)

    h1_only = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts_value,
        reposition_strategy="forecast-surplus-min-cost-flow",
    )
    mpc = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts_value,
        reposition_strategy="forecast-mpc-weighted-min-cost-flow",
    )

    assert mpc["commands"] == h1_only["commands"]
    assert [item["reposition_distance_m"] for item in mpc["decisions"]] == [
        item["reposition_distance_m"] for item in h1_only["decisions"]
    ]


def test_explicit_no_reposition_accepts_forecasts_without_moving_taxis():
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    plan = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts({"zone-2-2": 1.0}),
        reposition_strategy="none",
    )
    assert plan["policy"] == "nearest-idle"
    assert plan["commands"] == []


def test_min_cost_flow_excludes_unreachable_reposition_edges():
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    plan = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts({"zone-2-2": 1.0}),
        reposition_strategy="forecast-surplus-min-cost-flow",
        cost_provider=lambda taxi_value, destination, block_size: None,
    )
    assert plan["commands"] == []
    assert plan["decisions"] == []


def test_rejects_forecast_reposition_without_forecasts_and_invalid_costs():
    state = observation(
        taxis=[taxi("taxi-a", (0, 0))],
        passengers=[passenger("call-1", (1, 0), 100)],
    )
    with pytest.raises(ValueError, match="required"):
        build_plan(
            state,
            block_size_m=BLOCK_SIZE_M,
            reposition_strategy="forecast-surplus-min-cost-flow",
        )
    with pytest.raises(ValueError, match="finite non-negative"):
        build_plan(
            state,
            block_size_m=BLOCK_SIZE_M,
            cost_provider=lambda taxi_value, destination, block_size: -1,
        )


@pytest.mark.parametrize(
    ("keyword", "message"),
    [("dispatch_strategy", "dispatch_strategy"), ("reposition_strategy", "reposition_strategy")],
)
def test_rejects_empty_strategy_identifiers(keyword, message):
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    with pytest.raises(ValueError, match=message):
        build_plan(state, block_size_m=BLOCK_SIZE_M, **{keyword: ""})


def test_rejects_incomplete_or_misaligned_forecasts():
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    with pytest.raises(ValueError, match="exactly one forecast"):
        build_plan(state, block_size_m=BLOCK_SIZE_M, forecasts=forecasts()[:-1])
    with pytest.raises(ValueError, match="prediction time"):
        build_plan(state, block_size_m=BLOCK_SIZE_M, forecasts=forecasts(prediction_time=600))


@pytest.mark.parametrize(
    "model",
    ["damped-holt", "poisson-regression", "hist-gradient-boosting-poisson"],
)
def test_accepts_extended_forecast_models(model):
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    plan = build_plan(
        state,
        block_size_m=BLOCK_SIZE_M,
        forecasts=forecasts(model=model, schema_version="module3-forecast-0.2"),
    )
    assert plan["policy"] == "nearest-idle+forecast-surplus-reposition"


def test_rejects_mixed_forecast_contract_versions():
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    mixed = forecasts(schema_version="module3-forecast-0.2")
    mixed[-1]["schema_version"] = "module3-forecast-0.1"
    with pytest.raises(ValueError, match="same schema version"):
        build_plan(state, block_size_m=BLOCK_SIZE_M, forecasts=mixed)


def test_rejects_extended_model_labeled_as_legacy_contract():
    state = observation(taxis=[taxi("taxi-a", (0, 0))])
    mislabeled = forecasts(model="damped-holt", schema_version="module3-forecast-0.1")
    with pytest.raises(ValueError, match="unsupported forecast model"):
        build_plan(state, block_size_m=BLOCK_SIZE_M, forecasts=mislabeled)


def test_rejects_future_calls_and_inconsistent_zones_without_mutating_input():
    state = observation(taxis=[taxi("taxi-a", (0, 0))], passengers=[passenger("call-1", (0, 0), 100)])
    original = deepcopy(state)
    build_plan(state, block_size_m=BLOCK_SIZE_M)
    assert state == original

    future = deepcopy(state)
    future["passengers"][0]["requested_at_seconds"] = 301
    with pytest.raises(ValueError, match="future calls"):
        build_plan(future, block_size_m=BLOCK_SIZE_M)

    wrong_zone = deepcopy(state)
    wrong_zone["taxis"][0]["zone_id"] = "zone-2-2"
    with pytest.raises(ValueError, match="zone_id"):
        build_plan(wrong_zone, block_size_m=BLOCK_SIZE_M)
