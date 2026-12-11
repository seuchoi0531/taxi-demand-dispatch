"""Tests for the multi-scenario and multi-seed Module 3 comparison report."""

import pytest

from module3_prediction.comparison_report import ALL_MODELS, MODEL_LABELS
from module3_prediction.deprecated.scenario_comparison_report import (
    SCENARIO_VARIANTS,
    build_scenario_comparison_html,
    evaluate_scenario_suite,
    load_scenario_comparison_config,
)


def _config(**overrides):
    return {
        "schema_version": "module3-scenario-comparison-0.1",
        "seeds": [42, 43, 44],
        "interval_count": 60,
        "base_calls_per_interval": 12,
        "start_seconds": 0,
        "tick_seconds": 0.05,
    } | overrides


def _fake_comparison(train_rows, validation_rows, test_rows):
    assert train_rows and validation_rows and test_rows
    models = []
    for index, model in enumerate(ALL_MODELS, start=1):
        models.append(
            {
                "model": model,
                "label": MODEL_LABELS[model],
                "status": "evaluated",
                "validation_mae": float(index),
                "overall_mae": float(index) + 0.25,
                "overall_mean_poisson_deviance": float(index) + 0.5,
                "prediction_seconds_per_row": index / 1000,
                "hyperparameters": None,
            }
        )
    return {"models": models}


def test_config_records_fixed_seeds_and_generation_settings():
    config = load_scenario_comparison_config(
        "configs/module3_scenario_comparison.toml"
    )
    assert config["seeds"] == [42, 43, 44]
    assert config["interval_count"] == 288


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema_version": "unknown"},
        {"seeds": []},
        {"seeds": [42, 42]},
        {"seeds": [True]},
        {"interval_count": 39},
        {"base_calls_per_interval": 0},
        {"start_seconds": 1},
        {"tick_seconds": 0},
    ],
)
def test_invalid_suite_config_is_rejected(monkeypatch, overrides):
    monkeypatch.setattr(
        "module3_prediction.deprecated.scenario_comparison_report.evaluate_algorithms",
        _fake_comparison,
    )
    with pytest.raises(ValueError):
        evaluate_scenario_suite(_config(**overrides))


def test_suite_compares_every_scenario_seed_and_model(monkeypatch):
    monkeypatch.setattr(
        "module3_prediction.deprecated.scenario_comparison_report.evaluate_algorithms",
        _fake_comparison,
    )
    result = evaluate_scenario_suite(_config())

    assert result["scenario_count"] == len(SCENARIO_VARIANTS) == 7
    assert result["seed_count"] == 3
    assert result["run_count"] == 21
    assert len(result["runs"]) == 21
    assert len(result["scenario_results"]) == 7 * len(ALL_MODELS)
    assert result["best_model"] == ALL_MODELS[0]
    assert all(item["runs"] == 21 for item in result["model_results"])
    assert {
        run["seed"] for run in result["runs"]
    } == {42, 43, 44}
    assert {
        run["scenario"] for run in result["runs"]
    } == {item[0] for item in SCENARIO_VARIANTS}

    document = build_scenario_comparison_html(result)
    assert document.startswith("<!doctype html>")
    assert "module3-scenario-comparison-data" in document
    assert "Validation MAE" in document
    assert all(model in document for model in ALL_MODELS)
