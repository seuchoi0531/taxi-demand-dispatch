"""All-algorithm Module 3 comparison report."""

import pytest

from module3_prediction.comparison_report import (
    ALL_MODELS,
    build_comparison_html,
    evaluate_algorithms,
)
from module3_prediction.predictors import FULL_LAG_COLUMNS


def _rows(start, *, full, periods=3, offset=0):
    values = []
    lag_columns = (
        FULL_LAG_COLUMNS
        if full
        else ("lag_1", "lag_2", "lag_3", "lag_6", "lag_12")
    )
    for time_seconds in range(start, start + periods * 300, 300):
        for zone_index in range(9):
            zone_x, zone_y = divmod(zone_index, 3)
            row = {
                "prediction_time_seconds": time_seconds,
                "zone_id": f"zone-{zone_x}-{zone_y}",
                "source_kind": "synthetic",
            }
            row.update(
                {
                    name: max(
                        0,
                        (13 - int(name.split("_")[1]) + zone_index + offset) % 5,
                    )
                    for name in lag_columns
                }
            )
            recent = [row[f"lag_{index}"] for index in range(1, 4)]
            six = [row.get(f"lag_{index}", row["lag_3"]) for index in range(1, 7)]
            twelve = [
                row.get(f"lag_{index}", row["lag_12"]) for index in range(1, 13)
            ]
            row.update(
                {
                    "rolling_mean_3": sum(recent) / 3,
                    "rolling_mean_6": sum(six) / 6,
                    "rolling_mean_12": sum(twelve) / 12,
                }
            )
            row.update(
                {
                    f"target_{horizon}": (zone_index + offset + horizon) % 5
                    for horizon in range(1, 7)
                }
            )
            values.append(row)
    return values


def test_comparison_report_evaluates_every_model_with_complete_lags():
    result = evaluate_algorithms(
        _rows(3600, full=True),
        _rows(7200, full=True, offset=1),
        _rows(10800, full=True, offset=2),
    )

    assert [item["model"] for item in result["models"]] == list(ALL_MODELS)
    assert {item["status"] for item in result["models"]} == {"evaluated"}
    assert all(item["overall_mae"] >= 0 for item in result["models"])
    assert all(item["validation_mae"] >= 0 for item in result["models"])
    expected = min(result["models"], key=lambda item: (item["validation_mae"], item["model"]))
    assert result["best_model"] == expected["model"]
    document = build_comparison_html(result)
    assert document.startswith("<!doctype html>")
    assert all(model in document for model in ALL_MODELS)
    assert "module3-comparison-data" in document
    assert "fetch(" not in document


def test_comparison_report_keeps_damped_holt_visible_when_lags_are_incomplete():
    result = evaluate_algorithms(
        _rows(3600, full=False),
        _rows(7200, full=False, offset=1),
        _rows(10800, full=False, offset=2),
    )

    damped = next(item for item in result["models"] if item["model"] == "damped-holt")
    assert damped["status"] == "unavailable"
    assert "lag_1~lag_12" in damped["reason"]
    assert len(result["models"]) == len(ALL_MODELS)


def test_comparison_report_rejects_test_data_before_validation_ends():
    with pytest.raises(ValueError, match="validation rows must end before test"):
        evaluate_algorithms(
            _rows(3600, full=False),
            _rows(7200, full=False),
            _rows(7500, full=False),
        )
