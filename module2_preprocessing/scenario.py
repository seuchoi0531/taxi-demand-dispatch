"""Finite synthetic inputs conforming to the existing Module 1 call contract."""

import csv
import json
import math
from pathlib import Path
import random

from .dataset import COVERAGE_COLUMNS, ZONES


SCENARIO_TYPES = ("stable", "trend", "moving_hotspot", "shock", "random")
TREND_DIRECTIONS = ("increase", "decrease")
SHOCK_DIRECTIONS = ("spike", "drop")
DEMAND_INTERVAL_SECONDS = 300
_NODES = tuple((x, y) for x in range(4) for y in range(4))
_ZONE_NODES = {
    zone: tuple(
        node for node in _NODES
        if zone == f"zone-{min(node[0], 2)}-{min(node[1], 2)}"
    )
    for zone in ZONES
}


def _tick(value: object, tick_seconds: float, name: str, *, positive: bool = False) -> int:
    if (type(value) not in (int, float) or not math.isfinite(value)
            or (value <= 0 if positive else value < 0)):
        raise ValueError(f"{name}: expected a finite {'positive' if positive else 'non-negative'} number")
    ratio = value / tick_seconds
    if not math.isfinite(ratio):
        raise ValueError(f"{name}: tick count is not finite")
    result = round(ratio)
    if not math.isclose(result * tick_seconds, value, rel_tol=0, abs_tol=1e-9):
        raise ValueError(f"{name}: must be aligned with tick_seconds")
    if positive and result == 0:
        raise ValueError(f"{name}: must span at least one tick")
    return result


def generate_scenario(*, seed: int, call_count: int, start_seconds: float,
                      interval_seconds: float, tick_seconds: float) -> dict:
    """Generate deterministic calls; never use the global random stream."""
    if type(seed) is not int:
        raise ValueError("seed: expected an integer")
    if type(call_count) is not int or call_count < 0:
        raise ValueError("call_count: expected a non-negative integer")
    if (type(tick_seconds) not in (int, float) or not math.isfinite(tick_seconds)
            or tick_seconds <= 0):
        raise ValueError("tick_seconds: expected a finite positive number")
    start = _tick(start_seconds, tick_seconds, "start_seconds")
    interval = _tick(interval_seconds, tick_seconds, "interval_seconds", positive=True)
    rng = random.Random(seed)
    nodes = [[x, y] for x in range(4) for y in range(4)]
    calls = []
    for index in range(call_count):
        at_seconds = (start + index * interval) * tick_seconds
        if not math.isfinite(at_seconds):
            raise ValueError(f"call-{index + 1}: generated time is not finite")
        origin, destination = rng.sample(nodes, 2)
        calls.append({
            "call_id": f"call-{index + 1}",
            "requested_at_seconds": at_seconds,
            "origin": origin.copy(),
            "destination": destination.copy(),
        })
    return {"schema_version": "0.1", "calls": calls}


def _positive_integer(value, name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name}: expected a positive integer")
    return value


def _allocate(total, weights, rng):
    weight_sum = sum(weights)
    quotas = [total * weight / weight_sum for weight in weights]
    counts = [math.floor(quota) for quota in quotas]
    remaining = total - sum(counts)
    order = sorted(
        range(len(weights)),
        key=lambda index: (quotas[index] - counts[index], rng.random()),
        reverse=True,
    )
    for index in order[:remaining]:
        counts[index] += 1
    return counts


def _interval_profile(
    scenario_type, interval_index, interval_count, base_calls, rng,
    trend_direction, shock_direction, hotspot_offset,
):
    stable_weights = [1.0] * len(ZONES)
    stable_weights[4] = 2.0
    if scenario_type == "stable":
        return base_calls, stable_weights
    if scenario_type == "trend":
        progress = interval_index / max(1, interval_count - 1)
        if trend_direction == "decrease":
            progress = 1.0 - progress
        total = math.floor(base_calls * (0.5 + progress) + 0.5)
        return max(1, total), stable_weights
    if scenario_type == "moving_hotspot":
        weights = [1.0] * len(ZONES)
        hotspot = (hotspot_offset + interval_index // 6) % len(ZONES)
        weights[hotspot] = 12.0
        return base_calls, weights
    if scenario_type == "shock":
        # Put one short shock in each chronological 70/15/15 split so that
        # validation and test rows exercise the scenario as well as training rows.
        shock_starts = {
            max(0, min(interval_count - 1, round(interval_count * fraction)) - 1)
            for fraction in (0.35, 0.775, 0.925)
        }
        in_shock = any(
            shock_start <= interval_index < min(interval_count, shock_start + 3)
            for shock_start in shock_starts
        )
        if not in_shock:
            return base_calls, stable_weights
        multiplier = 3.0 if shock_direction == "spike" else 0.2
        total = max(1, math.floor(base_calls * multiplier + 0.5))
        weights = stable_weights.copy()
        if shock_direction == "spike":
            weights[hotspot_offset] = 12.0
        return total, weights
    total = rng.randint(max(1, base_calls // 4), max(2, base_calls * 2))
    return total, [0.1 + rng.random() for _ in ZONES]


def generate_scenario_bundle(
    *, seed: int, scenario_type: str, interval_count: int,
    base_calls_per_interval: int, start_seconds: int, tick_seconds: float,
    trend_direction: str | None = None,
    shock_direction: str | None = None,
) -> dict:
    """Generate one reproducible patterned scenario, complete coverage and manifest."""
    if type(seed) is not int:
        raise ValueError("seed: expected an integer")
    if scenario_type not in SCENARIO_TYPES:
        raise ValueError(f"scenario_type: expected one of {', '.join(SCENARIO_TYPES)}")
    _positive_integer(interval_count, "interval_count")
    _positive_integer(base_calls_per_interval, "base_calls_per_interval")
    if type(start_seconds) is not int or start_seconds < 0 or start_seconds % 300:
        raise ValueError("start_seconds: expected a non-negative 300-second boundary")
    if (
        type(tick_seconds) not in (int, float)
        or not math.isfinite(tick_seconds)
        or tick_seconds <= 0
    ):
        raise ValueError("tick_seconds: expected a finite positive number")
    interval_ticks = _tick(
        DEMAND_INTERVAL_SECONDS, tick_seconds, "demand_interval_seconds", positive=True
    )
    start_tick = _tick(start_seconds, tick_seconds, "start_seconds")
    if scenario_type == "trend":
        if trend_direction not in TREND_DIRECTIONS:
            raise ValueError(
                f"trend_direction: expected one of {', '.join(TREND_DIRECTIONS)}"
            )
    elif trend_direction is not None:
        raise ValueError("trend_direction: only valid for scenario_type trend")
    if scenario_type == "shock":
        if shock_direction not in SHOCK_DIRECTIONS:
            raise ValueError(
                f"shock_direction: expected one of {', '.join(SHOCK_DIRECTIONS)}"
            )
    elif shock_direction is not None:
        raise ValueError("shock_direction: only valid for scenario_type shock")

    rng = random.Random(seed)
    hotspot_offset = rng.randrange(len(ZONES))
    pending = []
    sequence = 0
    for interval_index in range(interval_count):
        total, weights = _interval_profile(
            scenario_type,
            interval_index,
            interval_count,
            base_calls_per_interval,
            rng,
            trend_direction,
            shock_direction,
            hotspot_offset,
        )
        zone_counts = _allocate(total, weights, rng)
        for zone, count in zip(ZONES, zone_counts, strict=True):
            for _ in range(count):
                origin = rng.choice(_ZONE_NODES[zone])
                destination = rng.choice(tuple(node for node in _NODES if node != origin))
                offset = rng.randrange(interval_ticks)
                requested_at = (
                    start_tick + interval_index * interval_ticks + offset
                ) * tick_seconds
                pending.append((requested_at, sequence, origin, destination))
                sequence += 1
    pending.sort(key=lambda item: (item[0], item[1]))
    calls = [
        {
            "call_id": f"call-{index}",
            "requested_at_seconds": requested_at,
            "origin": list(origin),
            "destination": list(destination),
        }
        for index, (requested_at, _, origin, destination) in enumerate(pending, start=1)
    ]
    end_seconds = start_seconds + interval_count * DEMAND_INTERVAL_SECONDS
    coverage = [
        {
            "interval_start_seconds": interval_start,
            "zone_id": zone,
            "is_complete": "true",
        }
        for interval_start in range(start_seconds, end_seconds, DEMAND_INTERVAL_SECONDS)
        for zone in ZONES
    ]
    qualifier = trend_direction or shock_direction
    scenario_id = "-".join(
        part
        for part in (
            scenario_type,
            qualifier,
            f"{interval_count}x{base_calls_per_interval}",
            f"seed-{seed}",
        )
        if part is not None
    )
    manifest = {
        "schema_version": "module2-scenario-manifest-0.1",
        "scenario_type": scenario_type,
        "scenario_id": scenario_id,
        "seed": seed,
        "start_seconds": start_seconds,
        "end_seconds": end_seconds,
        "tick_seconds": tick_seconds,
        "interval_seconds": DEMAND_INTERVAL_SECONDS,
        "interval_count": interval_count,
        "base_calls_per_interval": base_calls_per_interval,
        "trend_direction": trend_direction,
        "shock_direction": shock_direction,
        "call_count": len(calls),
    }
    return {
        "scenario": {"schema_version": "0.1", "calls": calls},
        "coverage": coverage,
        "manifest": manifest,
    }


def write_scenario_bundle(bundle, output_dir):
    """Write calls, complete coverage and metadata without replacing an output."""
    if not isinstance(bundle, dict) or set(bundle) != {"scenario", "coverage", "manifest"}:
        raise ValueError("bundle: expected scenario, coverage, and manifest")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    with (output / "calls.json").open("x", encoding="utf-8") as stream:
        json.dump(bundle["scenario"], stream, indent=2, allow_nan=False)
        stream.write("\n")
    with (output / "coverage.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=COVERAGE_COLUMNS)
        writer.writeheader()
        writer.writerows(bundle["coverage"])
    with (output / "manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(bundle["manifest"], stream, indent=2, allow_nan=False)
        stream.write("\n")
    return output
