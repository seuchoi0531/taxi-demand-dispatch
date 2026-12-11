from types import SimpleNamespace

import pytest

from module3_prediction.comparison_report import ALL_MODELS
from module3_prediction.predictors import FULL_LAG_COLUMNS
from module4_dispatch import comparison_report


class _Simulation:
    def observe(self):
        return {"metrics": {"by_taxi": {}, "rejected_commands": 0}}


def _forecast(*, model):
    return [
        {
            "schema_version": "module3-forecast-0.2",
            "model": model,
            "prediction_time_seconds": 3600,
            "zone_id": f"zone-{x}-{y}",
            "interval_seconds": 300,
            "predictions": [
                {
                    "horizon": horizon,
                    "interval_start_seconds": 3600 + (horizon - 1) * 300,
                    "predicted_demand": 1.0,
                }
                for horizon in range(1, 7)
            ],
        }
        for x in range(3)
        for y in range(3)
    ]


def _metrics(policy):
    value = float(len(policy))
    return {
        "policy": policy,
        "completed_live_calls": 5,
        "pending_live_calls": 0,
        "mean_live_wait_seconds": value,
        "max_live_wait_seconds": value + 1,
        "total_live_wait_seconds": value * 5,
        "pickup_distance_m": value,
        "fleet_distance_m": value,
        "empty_distance_m": value,
        "idle_seconds": value,
        "pickup_seconds": value,
        "occupied_seconds": value,
        "reposition_seconds": value,
        "rejected_commands": 0,
    }


def _predictors():
    return {
        model: SimpleNamespace(model_id=model, lag_columns=FULL_LAG_COLUMNS)
        for model in comparison_report.ALL_MODELS
    }


def _patch_evaluation(monkeypatch):
    monkeypatch.setattr(
        comparison_report, "Simulation", lambda config, calls: _Simulation()
    )
    monkeypatch.setattr(comparison_report, "load_config", lambda path: object())
    monkeypatch.setattr(comparison_report, "_advance_history", lambda simulation: None)
    monkeypatch.setattr(
        comparison_report,
        "_forecast_provider",
        lambda predictor: lambda observation: _forecast(model=predictor.model_id),
    )

    def run(
        simulation,
        *,
        end_time_seconds,
        forecast_provider,
        dispatch_strategy,
        reposition_strategy,
    ):
        decisions = (
            []
            if reposition_strategy == "none"
            else [{"type": "reposition", "reposition_distance_m": 20.0}]
        )
        plan = {
            "schema_version": "module4-plan-0.2",
            "policy": f"{dispatch_strategy}+{reposition_strategy}",
            "commands": [],
            "decisions": decisions,
        }
        return {
            "replans": [
                {"time_seconds": 3600 + index * 300, "plan": plan}
                for index in range(6)
            ],
            "dispatch_decisions": [],
        }

    monkeypatch.setattr(comparison_report, "run_receding_horizon", run)
    monkeypatch.setattr(
        comparison_report,
        "_policy_result",
        lambda simulation, before_metrics, decisions, *, policy: _metrics(policy),
    )


def test_evaluates_all_forty_model_policy_combinations(monkeypatch):
    _patch_evaluation(monkeypatch)

    result = comparison_report.evaluate_policies(_predictors())

    assert result["models"] == list(comparison_report.ALL_MODELS)
    assert len(result["policy_results"]) == 40
    assert {
        (
            item["model"],
            item["dispatch_strategy"],
            item["reposition_strategy"],
        )
        for item in result["policy_results"]
    } == {
        (model, dispatch, reposition)
        for model in comparison_report.ALL_MODELS
        for dispatch in comparison_report.DISPATCH_STRATEGIES
        for reposition in comparison_report.REPOSITION_STRATEGIES
    }
    assert all(item["replan_count"] == 6 for item in result["policy_results"])
    assert all(
        item["metrics"]["total_empty_seconds"]
        == item["metrics"]["idle_seconds"]
        + item["metrics"]["pickup_seconds"]
        + item["metrics"]["reposition_seconds"]
        for item in result["policy_results"]
    )
    assert all("wait_saved_per_reposition_km" in item["metrics"] for item in result["policy_results"])
    assert "selected_configuration" not in result
    assert "selection_order" not in result
    assert "does not select an overall winner" in result["comparison_note"]


def test_report_is_korean_self_contained_and_preserves_existing_file(
    tmp_path, monkeypatch
):
    _patch_evaluation(monkeypatch)
    result = comparison_report.evaluate_policies(_predictors())

    first = comparison_report.write_html_report(result, tmp_path / "module4.html")
    second = comparison_report.write_html_report(result, tmp_path / "module4.html")

    assert first.name == "module4.html"
    assert second.name == "module4_2.html"
    document = first.read_text(encoding="utf-8")
    assert "Module 3 × Module 4 전체 조합 비교" in document
    assert "총 40개 조합" in document
    assert all(model in document for model in ALL_MODELS)
    assert "forecast-mpc-weighted-min-cost-flow" in document
    assert "대기 절감/재배치 km" in document
    assert "전체 우승 조합을 선정하지 않습니다" in document
    assert "선정 모델" not in document
    assert "선정 순서" not in document
    assert "selected_configuration" not in document


def _training_rows(start, *, periods=3, offset=0):
    rows = []
    for time_seconds in range(start, start + periods * 300, 300):
        for zone_index in range(9):
            x, y = divmod(zone_index, 3)
            row = {
                "prediction_time_seconds": time_seconds,
                "zone_id": f"zone-{x}-{y}",
                "source_kind": "synthetic",
            }
            row.update(
                {
                    f"lag_{lag}": (zone_index + lag + offset) % 4
                    for lag in range(1, 13)
                }
            )
            row.update(
                {
                    "rolling_mean_3": 1.0,
                    "rolling_mean_6": 1.0,
                    "rolling_mean_12": 1.0,
                }
            )
            row.update(
                {
                    f"target_{horizon}": (zone_index + horizon + offset) % 4
                    for horizon in range(1, 7)
                }
            )
            rows.append(row)
    return rows


def test_prepares_every_predictor_from_complete_lags():
    predictors, metadata = comparison_report.prepare_predictors(
        _training_rows(3600),
        _training_rows(7200, offset=1),
    )

    assert set(predictors) == set(comparison_report.ALL_MODELS)
    assert set(metadata) == set(comparison_report.ALL_MODELS)
    assert all(metadata[model]["validation_mae"] >= 0 for model in metadata)


def test_all_model_report_rejects_incomplete_lags():
    rows = _training_rows(3600)
    for row in rows:
        for lag in (4, 5, 7, 8, 9, 10, 11):
            del row[f"lag_{lag}"]
    validation = _training_rows(7200)
    for row in validation:
        for lag in (4, 5, 7, 8, 9, 10, 11):
            del row[f"lag_{lag}"]

    with pytest.raises(ValueError, match="complete lag_1 through lag_12"):
        comparison_report.prepare_predictors(rows, validation)
