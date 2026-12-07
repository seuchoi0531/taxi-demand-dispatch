"""Generate a finite call scenario from explicit, reproducible settings."""

import argparse
import json
from pathlib import Path
import tomllib
import sys

from . import generate_scenario, generate_scenario_bundle, write_scenario_bundle


def _pattern_main(arguments) -> None:
    parser = argparse.ArgumentParser(description="Module 2 patterned demand scenario")
    parser.add_argument("--config", required=True)
    parser.add_argument("--simulation-config", type=Path,
                        help="Read tick_seconds from the target Module 1 TOML")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(arguments)
    try:
        with Path(args.config).open("rb") as source:
            settings = tomllib.load(source)
        required = {
            "seed", "scenario_type", "interval_count",
            "base_calls_per_interval", "start_seconds",
        }
        if args.simulation_config is None:
            required.add("tick_seconds")
        optional = {"tick_seconds", "trend_direction", "shock_direction"}
        if not required <= settings.keys() <= required | optional:
            raise ValueError(
                f"configuration: expected {sorted(required)} and supported direction fields"
            )
        if args.simulation_config is not None:
            from module1_simulation import load_config

            tick_seconds = load_config(args.simulation_config).tick_seconds
            if "tick_seconds" in settings and (
                type(settings["tick_seconds"]) not in (int, float)
                or settings["tick_seconds"] != tick_seconds
            ):
                raise ValueError("tick_seconds: scenario and Module 1 configuration must match")
            settings["tick_seconds"] = tick_seconds
        bundle = generate_scenario_bundle(**settings)
        output = write_scenario_bundle(bundle, args.output)
        print(
            f"Generated {bundle['manifest']['scenario_type']} scenario with "
            f"{bundle['manifest']['call_count']} calls: {output}"
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "dataset":
        from .dataset import dataset_main
        dataset_main(sys.argv[2:])
        return
    if len(sys.argv) > 1 and sys.argv[1] == "pattern":
        _pattern_main(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description="Module 2 synthetic call scenario")
    parser.add_argument("--config", required=True)
    parser.add_argument("--simulation-config", type=Path,
                        help="Read tick_seconds from the target Module 1 TOML")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        with Path(args.config).open("rb") as source:
            settings = tomllib.load(source)
        required = {"seed", "call_count", "start_seconds", "interval_seconds"}
        if args.simulation_config is None:
            required.add("tick_seconds")
        if not required <= settings.keys() <= required | {"tick_seconds"}:
            raise ValueError(f"configuration: expected {sorted(required)} with no unknown fields")
        if args.simulation_config is not None:
            from module1_simulation import load_config

            tick_seconds = load_config(args.simulation_config).tick_seconds
            if "tick_seconds" in settings and (
                type(settings["tick_seconds"]) not in (int, float)
                or settings["tick_seconds"] != tick_seconds
            ):
                raise ValueError("tick_seconds: scenario and Module 1 configuration must match")
            settings["tick_seconds"] = tick_seconds
        scenario = generate_scenario(**settings)
        serialized = json.dumps(scenario, indent=2, allow_nan=False) + "\n"
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as target:
            target.write(serialized)
        print(f"Generated {len(scenario['calls'])} calls: {output}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
