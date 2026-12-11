"""Public entry points for reproducible preprocessing."""

from .scenario import generate_scenario, generate_scenario_bundle, write_scenario_bundle
from .inference import build_inference_features, build_simulation_features
from .dataset import aggregate_calls, build_dataset, write_dataset, write_coverage_template

__all__ = ["generate_scenario", "generate_scenario_bundle", "write_scenario_bundle", "aggregate_calls", "build_dataset", "write_dataset", "write_coverage_template", "build_inference_features", "build_simulation_features"]
