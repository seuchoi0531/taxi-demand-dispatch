"""Tests for the Module 4 scenario comparison report."""

from types import SimpleNamespace

import pytest

from module4_dispatch.deprecated import scenario_comparison_report as report


def _config():
    return {
        "schema_version": report.CONFIG_SCHEMA_VERSION,
        "seed": 44,
        "model": report.MODEL_ID,
        "interval_count": 288,
        "base_calls_per_interval": 12,
        "start_seconds": 0,
        "tick_seconds": 0.05,
    }


def test_config_is_fixed_to_seed_44_and_hgb():
    assert report._validate_config(_config())["seed"] == 44

    wrong_seed = {**_config(), "seed": 43}
    with pytest.raises(ValueError, match="fixed to 44"):
        report._validate_config(wrong_seed)

    wrong_model = {**_config(), "model": "rolling-mean-12"}
    with pytest.raises(ValueError, match="fixed to hist-gradient"):
        report._validate_config(wrong_model)


def test_default_config_declares_the_presentation_scope():
    config = report.load_config_file(
        "configs/module4_scenario_policy_comparison.toml"
    )

    assert config["seed"] == 44
    assert config["model"] == report.MODEL_ID


def test_test_windows_include_the_defined_shock():
    config = _config()

    assert report._source_live_start(config, "stable") == 73_200
    assert report._source_live_start(config, "shock-spike") == 79_500


def test_comparison_calls_crop_rebase_and_label_live_calls():
    bundle = {
        "scenario": {
            "calls": [
                {
                    "call_id": "source-1",
                    "requested_at_seconds": 69_600,
                    "origin": [0, 0],
                    "destination": [1, 1],
                },
                {
                    "call_id": "source-2",
                    "requested_at_seconds": 73_200,
                    "origin": [1, 1],
                    "destination": [2, 2],
                },
            ]
        }
    }

    calls = report._comparison_calls(bundle, 73_200)

    assert [item["call_id"] for item in calls] == ["history-0001", "live-0001"]
    assert [item["requested_at_seconds"] for item in calls] == [0, 3600]


def test_identical_policy_results_receive_a_tied_rank():
    def item(dispatch, reposition, wait):
        return {
            "dispatch_strategy": dispatch,
            "reposition_strategy": reposition,
            "metrics": {
                "completed_live_calls": 5,
                "pending_live_calls": 1,
                "total_live_wait_seconds": wait,
                "empty_distance_m": 10.0,
                "rejected_commands": 0,
            },
        }

    results = [
        item("nearest-idle", "none", 20.0),
        item("global-min-cost", "none", 20.0),
        item("nearest-idle", "forecast-surplus-greedy", 30.0),
    ]

    report._assign_scenario_ranks(results)

    assert [value["scenario_rank"] for value in results] == [1, 1, 3]


def test_suite_compares_all_seven_scenarios_and_eight_policies(monkeypatch):
    monkeypatch.setattr(
        report,
        "generate_scenario_bundle",
        lambda **kwargs: {
            "scenario": {"calls": []},
            "coverage": [],
            "manifest": {
                "scenario_id": kwargs["scenario_type"],
                "start_seconds": 0,
                "end_seconds": 86_400,
            },
        },
    )
    rows = [{"prediction_time_seconds": 0}]
    monkeypatch.setattr(
        report,
        "build_dataset",
        lambda *args, **kwargs: {"splits": {"train": rows, "validation": rows}},
    )
    monkeypatch.setattr(
        report,
        "train_model",
        lambda *args, **kwargs: SimpleNamespace(
            predictor=object(),
            manifest={
                "validation_metrics": {"overall_mae": 0.5},
                "hyperparameters": {"example": 1},
            },
        ),
    )
    monkeypatch.setattr(report, "_comparison_calls", lambda *args: [{"call_id": "history-1"}, {"call_id": "live-1"}])

    def evaluate(*args, **kwargs):
        policies = []
        for rank, (dispatch, reposition) in enumerate(report.POLICIES, start=1):
            policies.append(
                {
                    "dispatch_strategy": dispatch,
                    "reposition_strategy": reposition,
                    "scenario_rank": rank,
                    "metrics": {
                        "completed_live_calls": 5,
                        "pending_live_calls": 1,
                        "mean_live_wait_seconds": float(rank),
                        "total_live_wait_seconds": float(rank * 5),
                        "reposition_distance_m": float(rank),
                        "empty_distance_m": float(rank),
                        "occupancy_rate_percent": 50.0,
                    },
                }
            )
        return {
            "forecast_h1": {},
            "actual_h1": {},
            "forecast_h1_mae": 0.5,
            "policy_results": policies,
        }

    monkeypatch.setattr(report, "evaluate_policy_set", evaluate)

    result = report.evaluate_scenario_suite(_config())

    assert result["scenario_count"] == 7
    assert result["policy_count"] == 8
    assert result["combination_count"] == 56
    assert len(result["scenario_results"]) == 7
    assert all(len(item["policy_results"]) == 8 for item in result["scenario_results"])
    assert result["presentation_leader"] == {
        "dispatch_strategy": report.POLICIES[0][0],
        "reposition_strategy": report.POLICIES[0][1],
    }


def test_html_states_scope_and_caution(monkeypatch):
    monkeypatch.setattr(report, "evaluate_scenario_suite", lambda config: None)
    result = {
        "schema_version": report.REPORT_SCHEMA_VERSION,
        "combination_count": 56,
        "aggregate_results": [
            {
                "dispatch_strategy": "nearest-idle",
                "reposition_strategy": "none",
                "scenario_wins": 7,
                "mean_scenario_rank": 1.0,
                "completed_live_calls": 35,
                "pending_live_calls": 0,
                "mean_live_wait_seconds": 2.0,
                "total_live_wait_seconds": 70.0,
                "reposition_distance_m": 0.0,
                "empty_distance_m": 100.0,
                "occupancy_rate_percent": 50.0,
            }
        ],
        "scenario_results": [],
        "warnings": ["seed 44의 대표 예시입니다."],
    }

    document = report.build_html_report(result)

    assert "seed 44의 7개 수요 시나리오" in document
    assert "총 8개 정책" in document
    assert "최종 통계적 최적 정책이라는 뜻은 아닙니다" in document
