"""Reproducibility, input rejection and generator boundaries."""

import random
from collections import Counter

import pytest

from module2_preprocessing import (
    build_dataset,
    generate_scenario,
    generate_scenario_bundle,
    write_scenario_bundle,
)


def settings(**overrides):
    return dict(seed=42, call_count=8, start_seconds=0.0,
                interval_seconds=10.0, tick_seconds=0.05) | overrides


def test_reproducibility_and_private_random_stream():
    before = random.getstate()
    first = generate_scenario(**settings())
    assert random.getstate() == before
    assert first == generate_scenario(**settings())
    assert first != generate_scenario(**settings(seed=7))


def test_call_times_and_distinct_valid_nodes():
    scenario = generate_scenario(**settings(start_seconds=0.1, interval_seconds=0.15))
    assert len(scenario["calls"]) == 8
    assert len({call["call_id"] for call in scenario["calls"]}) == 8
    for index, call in enumerate(scenario["calls"]):
        assert call["requested_at_seconds"] == pytest.approx(0.1 + index * 0.15)
        assert call["origin"] != call["destination"]
        assert all(type(axis) is int and 0 <= axis <= 3
                   for point in (call["origin"], call["destination"]) for axis in point)


def test_empty_scenario_is_valid():
    assert generate_scenario(**settings(call_count=0)) == {"schema_version": "0.1", "calls": []}


@pytest.mark.parametrize("overrides", [
    {"seed": True}, {"seed": 1.5}, {"call_count": -1}, {"call_count": True},
    {"call_count": 1.5}, {"start_seconds": -1}, {"start_seconds": 0.01},
    {"start_seconds": float("nan")}, {"interval_seconds": 0},
    {"interval_seconds": 0.03}, {"interval_seconds": float("inf")},
    {"tick_seconds": 0}, {"tick_seconds": True}, {"tick_seconds": float("nan")},
])
def test_invalid_settings_are_rejected(overrides):
    with pytest.raises(ValueError):
        generate_scenario(**settings(**overrides))


def pattern_settings(**overrides):
    return dict(
        seed=42,
        scenario_type="stable",
        interval_count=24,
        base_calls_per_interval=18,
        start_seconds=0,
        tick_seconds=0.05,
    ) | overrides


def interval_totals(bundle):
    totals = Counter(
        int(call["requested_at_seconds"] // 300)
        for call in bundle["scenario"]["calls"]
    )
    return [totals[index] for index in range(bundle["manifest"]["interval_count"])]


def test_pattern_bundle_is_reproducible_complete_and_contract_compatible():
    before = random.getstate()
    first = generate_scenario_bundle(**pattern_settings())
    assert random.getstate() == before
    assert first == generate_scenario_bundle(**pattern_settings())
    assert first != generate_scenario_bundle(**pattern_settings(seed=7))
    assert set(first) == {"scenario", "coverage", "manifest"}
    assert first["scenario"]["schema_version"] == "0.1"
    assert len(first["coverage"]) == 24 * 9
    assert {row["is_complete"] for row in first["coverage"]} == {"true"}
    assert first["manifest"]["call_count"] == len(first["scenario"]["calls"])
    assert first["manifest"]["tick_seconds"] == 0.05
    assert interval_totals(first) == [18] * 24


def test_pattern_types_have_distinct_learnable_shapes():
    increasing = generate_scenario_bundle(
        **pattern_settings(scenario_type="trend", trend_direction="increase")
    )
    decreasing = generate_scenario_bundle(
        **pattern_settings(scenario_type="trend", trend_direction="decrease")
    )
    assert interval_totals(increasing) == sorted(interval_totals(increasing))
    assert interval_totals(increasing)[0] < interval_totals(increasing)[-1]
    assert interval_totals(decreasing) == sorted(interval_totals(decreasing), reverse=True)

    spike = generate_scenario_bundle(
        **pattern_settings(scenario_type="shock", shock_direction="spike")
    )
    drop = generate_scenario_bundle(
        **pattern_settings(scenario_type="shock", shock_direction="drop")
    )
    assert max(interval_totals(spike)) == 54
    assert min(interval_totals(drop)) == 4
    assert sum(total != 18 for total in interval_totals(spike)) >= 3
    assert sum(total != 18 for total in interval_totals(drop)) >= 3

    random_bundle = generate_scenario_bundle(
        **pattern_settings(scenario_type="random")
    )
    assert len(set(interval_totals(random_bundle))) > 1


def test_moving_hotspot_changes_the_dominant_zone():
    bundle = generate_scenario_bundle(
        **pattern_settings(
            scenario_type="moving_hotspot",
            interval_count=18,
            base_calls_per_interval=90,
        )
    )
    by_interval = {}
    for call in bundle["scenario"]["calls"]:
        interval = int(call["requested_at_seconds"] // 300)
        zone = f"zone-{min(call['origin'][0], 2)}-{min(call['origin'][1], 2)}"
        by_interval.setdefault(interval, Counter())[zone] += 1
    dominant = [by_interval[index].most_common(1)[0][0] for index in (0, 6, 12)]
    assert len(set(dominant)) == 3


def test_pattern_bundle_builds_full_lag_dataset():
    bundle = generate_scenario_bundle(
        **pattern_settings(
            scenario_type="trend",
            trend_direction="increase",
            interval_count=120,
        )
    )
    result = build_dataset(
        bundle["scenario"],
        bundle["coverage"],
        start_seconds=0,
        end_seconds=120 * 300,
        tick_seconds=0.05,
        source_kind="synthetic",
        coverage_evidence=bundle["manifest"]["scenario_id"],
        full_lags=True,
    )
    assert all(result["splits"][name] for name in ("train", "validation", "test"))
    assert result["report"]["incomplete_cells"] == 0


def test_pattern_bundle_writer_preserves_outputs(tmp_path):
    bundle = generate_scenario_bundle(**pattern_settings())
    output = tmp_path / "bundle"
    write_scenario_bundle(bundle, output)
    assert {path.name for path in output.iterdir()} == {
        "calls.json", "coverage.csv", "manifest.json"
    }
    with pytest.raises(FileExistsError):
        write_scenario_bundle(bundle, output)


@pytest.mark.parametrize("overrides", [
    {"scenario_type": "unknown"},
    {"interval_count": 0},
    {"base_calls_per_interval": True},
    {"start_seconds": 1},
    {"tick_seconds": 0},
    {"scenario_type": "trend"},
    {"scenario_type": "stable", "trend_direction": "increase"},
    {"scenario_type": "shock"},
    {"scenario_type": "random", "shock_direction": "spike"},
])
def test_invalid_pattern_settings_are_rejected(overrides):
    with pytest.raises(ValueError):
        generate_scenario_bundle(**pattern_settings(**overrides))
