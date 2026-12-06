"""Extended Module 3 predictors, tuning, metrics, and artifact checks."""

import csv
import json
import math

import pytest

from module3_prediction import (
    DAMPED_HOLT_MODEL,
    HIST_GRADIENT_BOOSTING_MODEL,
    POISSON_MODEL,
    build_html_report,
    damped_holt_forecast,
    evaluate_predictor,
    load_artifact,
    save_artifact,
    train_model,
)
from module3_prediction.predictors import FULL_LAG_COLUMNS
from module3_prediction.__main__ import main
from module3_prediction.training import LEGACY_TRAINING_COLUMNS


def row(time_seconds, zone_index, *, full=False, offset=0):
    zone_x, zone_y = divmod(zone_index, 3)
    result = {
        "prediction_time_seconds": time_seconds,
        "zone_id": f"zone-{zone_x}-{zone_y}",
        "source_kind": "synthetic",
    }
    lag_columns = FULL_LAG_COLUMNS if full else ("lag_1", "lag_2", "lag_3", "lag_6", "lag_12")
    result.update(
        {
            name: max(0, (13 - int(name.split("_")[1]) + zone_index + offset) % 5)
            for name in lag_columns
        }
    )
    recent = [result[f"lag_{index}"] for index in range(1, 4)]
    six = [result.get(f"lag_{index}", result["lag_3"]) for index in range(1, 7)]
    twelve = [result.get(f"lag_{index}", result["lag_12"]) for index in range(1, 13)]
    result.update(
        {
            "rolling_mean_3": sum(recent) / 3,
            "rolling_mean_6": sum(six) / 6,
            "rolling_mean_12": sum(twelve) / 12,
        }
    )
    result.update(
        {
            f"target_{horizon}": (zone_index + offset + horizon) % 5
            for horizon in range(1, 7)
        }
    )
    return result


def rows(*, full=False, start=3600, periods=3, offset=0):
    return [
        row(time_seconds, zone_index, full=full, offset=offset)
        for time_seconds in range(start, start + periods * 300, 300)
        for zone_index in range(9)
    ]


def features(training_row):
    return {name: value for name, value in training_row.items() if not name.startswith("target_")}


def test_damped_holt_preserves_a_constant_series_and_is_non_negative():
    assert damped_holt_forecast([3] * 12, alpha=0.5, beta=0.1, phi=0.9) == pytest.approx([3] * 6)
    falling = damped_holt_forecast(
        list(reversed(range(12))), alpha=0.8, beta=0.3, phi=0.98
    )
    assert len(falling) == 6
    assert all(math.isfinite(value) and value >= 0 for value in falling)


def test_damped_holt_refuses_incomplete_history():
    with pytest.raises(ValueError, match="complete lag_1 through lag_12"):
        train_model(rows(), rows(start=7200), model_id=DAMPED_HOLT_MODEL)


def test_training_rejects_overlapping_train_and_validation_times():
    with pytest.raises(ValueError, match="end before validation"):
        train_model(rows(), rows(start=3900), model_id=POISSON_MODEL)


@pytest.mark.parametrize(
    "model_id,full",
    [
        (DAMPED_HOLT_MODEL, True),
        (POISSON_MODEL, False),
        (HIST_GRADIENT_BOOSTING_MODEL, False),
    ],
)
def test_extended_models_return_versioned_six_horizon_forecasts(model_id, full):
    outcome = train_model(
        rows(full=full),
        rows(full=full, start=7200, offset=1),
        model_id=model_id,
    )
    forecast = outcome.predictor.predict(features(rows(full=full, start=10800)[0]))
    assert forecast["schema_version"] == "module3-forecast-0.2"
    assert forecast["model"] == model_id
    assert len(forecast["predictions"]) == 6
    assert all(item["predicted_demand"] >= 0 for item in forecast["predictions"])
    assert "prediction_time_seconds" not in outcome.manifest["feature_names"]
    assert "source_kind" not in outcome.manifest["feature_names"]


def test_metrics_use_a_floor_only_for_poisson_deviance():
    outcome = train_model(
        rows(full=True), rows(full=True, start=7200), model_id=DAMPED_HOLT_MODEL
    )
    evaluation = evaluate_predictor(rows(full=True, start=10800), outcome.predictor)
    assert evaluation["primary_metric"] == "mean_absolute_error"
    assert evaluation["poisson_deviance_prediction_floor"] == 1e-9
    assert math.isfinite(evaluation["overall_mean_poisson_deviance"])
    assert [item["horizon"] for item in evaluation["by_horizon"]] == list(range(1, 7))


def test_extended_predictor_builds_the_existing_self_contained_report():
    validation = rows(full=True, start=7200)
    outcome = train_model(rows(full=True), validation, model_id=DAMPED_HOLT_MODEL)
    document = build_html_report(validation, predictor=outcome.predictor)
    assert document.startswith("<!doctype html>")
    assert "감쇠 Holt 추세" in document
    assert "module3-report-data" in document
    assert "fetch(" not in document


def test_artifact_round_trip_requires_an_explicit_directory(tmp_path):
    outcome = train_model(rows(), rows(start=7200, offset=1), model_id=POISSON_MODEL)
    artifact = save_artifact(outcome, tmp_path / "poisson")
    loaded = load_artifact(artifact)
    sample = features(rows(start=10800)[0])
    assert loaded.predictor.predict(sample) == outcome.predictor.predict(sample)
    assert loaded.manifest == outcome.manifest
    with pytest.raises(FileExistsError):
        save_artifact(outcome, artifact)


def test_cli_trains_evaluates_predicts_and_reports_an_explicit_artifact(tmp_path):
    train_path = tmp_path / "train.csv"
    validation_path = tmp_path / "validation.csv"
    for path, values in (
        (train_path, rows()),
        (validation_path, rows(start=7200, offset=1)),
    ):
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=LEGACY_TRAINING_COLUMNS)
            writer.writeheader()
            writer.writerows(values)

    artifact = tmp_path / "artifact"
    main(
        [
            "train",
            "--train",
            str(train_path),
            "--validation",
            str(validation_path),
            "--output",
            str(artifact),
            "--model",
            POISSON_MODEL,
        ]
    )
    evaluation = tmp_path / "evaluation.json"
    main(
        [
            "evaluate",
            "--input",
            str(validation_path),
            "--artifact",
            str(artifact),
            "--output",
            str(evaluation),
        ]
    )
    feature_path = tmp_path / "features.json"
    feature_path.write_text(
        json.dumps(features(rows(start=10800)[0])), encoding="utf-8"
    )
    forecast = tmp_path / "forecast.json"
    main(
        [
            "predict",
            "--input",
            str(feature_path),
            "--artifact",
            str(artifact),
            "--output",
            str(forecast),
        ]
    )
    report = tmp_path / "report.html"
    main(
        [
            "report",
            "--input",
            str(validation_path),
            "--artifact",
            str(artifact),
            "--output",
            str(report),
        ]
    )
    assert json.loads(evaluation.read_text(encoding="utf-8"))["model"] == POISSON_MODEL
    assert json.loads(forecast.read_text(encoding="utf-8"))["schema_version"] == "module3-forecast-0.2"
    assert report.read_text(encoding="utf-8").startswith("<!doctype html>")
