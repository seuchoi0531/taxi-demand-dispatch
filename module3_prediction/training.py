"""Leakage-aware training, tuning, evaluation, and artifact persistence."""

import csv
import json
import math
import platform
import time
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import joblib
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import PoissonRegressor
from threadpoolctl import threadpool_limits

from .baseline import (
    LAG_COLUMNS,
    ROLLING_COLUMNS,
    TARGET_COLUMNS,
)
from .predictors import (
    DAMPED_HOLT_MODEL,
    EXTENDED_MODELS,
    FORECAST_SCHEMA_VERSION,
    FULL_LAG_COLUMNS,
    HIST_GRADIENT_BOOSTING_MODEL,
    METADATA_COLUMNS,
    POISSON_MODEL,
    ConstantRegressor,
    DampedHoltPredictor,
    Predictor,
    SklearnDirectPredictor,
    feature_names,
    feature_vector,
    validate_features,
)

ARTIFACT_SCHEMA_VERSION = "module3-artifact-0.1"
EVALUATION_SCHEMA_VERSION = "module3-evaluation-0.2"
POISSON_EPSILON = 1e-9
LEGACY_FEATURE_COLUMNS = (*METADATA_COLUMNS, *LAG_COLUMNS, *ROLLING_COLUMNS)
FULL_FEATURE_COLUMNS = (*METADATA_COLUMNS, *FULL_LAG_COLUMNS, *ROLLING_COLUMNS)
LEGACY_TRAINING_COLUMNS = (*LEGACY_FEATURE_COLUMNS, *TARGET_COLUMNS)
FULL_TRAINING_COLUMNS = (*FULL_FEATURE_COLUMNS, *TARGET_COLUMNS)

POISSON_GRID = (
    {"alpha": 0.0, "max_iter": 500},
    {"alpha": 0.1, "max_iter": 500},
    {"alpha": 1.0, "max_iter": 500},
)
HGB_GRID = (
    {
        "learning_rate": 0.05,
        "max_iter": 150,
        "max_leaf_nodes": 7,
        "min_samples_leaf": 5,
        "l2_regularization": 0.0,
    },
    {
        "learning_rate": 0.05,
        "max_iter": 150,
        "max_leaf_nodes": 15,
        "min_samples_leaf": 10,
        "l2_regularization": 1.0,
    },
    {
        "learning_rate": 0.1,
        "max_iter": 100,
        "max_leaf_nodes": 7,
        "min_samples_leaf": 10,
        "l2_regularization": 1.0,
    },
    {
        "learning_rate": 0.1,
        "max_iter": 100,
        "max_leaf_nodes": 15,
        "min_samples_leaf": 5,
        "l2_regularization": 0.0,
    },
)
HOLT_GRID = tuple(
    {"alpha": alpha, "beta": beta, "phi": phi}
    for alpha in (0.2, 0.5, 0.8)
    for beta in (0.1, 0.3)
    for phi in (0.8, 0.9, 0.98)
)


@dataclass(frozen=True)
class TrainingOutcome:
    predictor: Predictor
    manifest: dict


def _csv_integer(value, name):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError(f"{name}: expected a non-negative integer in CSV")
    return int(value)


def _csv_number(value, name):
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name}: expected a number in CSV") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{name}: expected a finite non-negative number")
    return parsed


def _lag_columns_for_fields(fields):
    fields = tuple(fields)
    if fields in (LEGACY_FEATURE_COLUMNS, LEGACY_TRAINING_COLUMNS):
        return LAG_COLUMNS
    if fields in (FULL_FEATURE_COLUMNS, FULL_TRAINING_COLUMNS):
        return FULL_LAG_COLUMNS
    raise ValueError("rows: expected the legacy fields or complete lag_1 through lag_12")


def validate_training_rows(rows, *, require_full_history=False):
    rows = list(rows)
    if not rows:
        raise ValueError("training rows: at least one row is required")
    first_fields = tuple(rows[0])
    lag_columns = _lag_columns_for_fields(first_fields)
    expected = (
        FULL_TRAINING_COLUMNS
        if lag_columns == FULL_LAG_COLUMNS
        else LEGACY_TRAINING_COLUMNS
    )
    if require_full_history and lag_columns != FULL_LAG_COLUMNS:
        raise ValueError(
            "damped-holt: complete lag_1 through lag_12 is required; missing lags are not inferred"
        )
    previous_key = None
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or tuple(row) != expected:
            raise ValueError(f"training rows[{index}]: inconsistent ordered fields")
        features = {name: row[name] for name in expected if name not in TARGET_COLUMNS}
        validate_features(features, lag_columns)
        for name in TARGET_COLUMNS:
            value = row[name]
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"training rows[{index}].{name}: expected a non-negative integer"
                )
        key = (row["prediction_time_seconds"], row["zone_id"])
        if previous_key is not None and key <= previous_key:
            raise ValueError("training rows: expected unique time and zone ordering")
        previous_key = key
    return rows, lag_columns


def load_model_rows(path):
    """Load either current Module 2 rows or the pending complete-lag shape."""
    with Path(path).open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames == list(LEGACY_TRAINING_COLUMNS):
            columns, lag_columns = LEGACY_TRAINING_COLUMNS, LAG_COLUMNS
        elif reader.fieldnames == list(FULL_TRAINING_COLUMNS):
            columns, lag_columns = FULL_TRAINING_COLUMNS, FULL_LAG_COLUMNS
        else:
            raise ValueError(
                "training CSV: expected legacy columns or complete lag_1 through lag_12"
            )
        rows = []
        for line_number, raw in enumerate(reader, start=2):
            if None in raw or tuple(raw) != columns:
                raise ValueError(f"training CSV line {line_number}: invalid columns")
            row = {
                "prediction_time_seconds": _csv_integer(
                    raw["prediction_time_seconds"], "prediction_time_seconds"
                ),
                "zone_id": raw["zone_id"],
                "source_kind": raw["source_kind"],
            }
            row.update({name: _csv_integer(raw[name], name) for name in lag_columns})
            row.update({name: _csv_number(raw[name], name) for name in ROLLING_COLUMNS})
            row.update({name: _csv_integer(raw[name], name) for name in TARGET_COLUMNS})
            rows.append(row)
    validated, _ = validate_training_rows(rows)
    return validated


def _features(row, lag_columns):
    columns = FULL_FEATURE_COLUMNS if lag_columns == FULL_LAG_COLUMNS else LEGACY_FEATURE_COLUMNS
    return {name: row[name] for name in columns}


def _fit_direct(rows, model_id, lag_columns, parameters):
    matrix = [feature_vector(_features(row, lag_columns), lag_columns) for row in rows]
    estimators = []
    for target in TARGET_COLUMNS:
        values = [row[target] for row in rows]
        if not any(values):
            estimator = ConstantRegressor(0.0)
        elif model_id == POISSON_MODEL:
            estimator = PoissonRegressor(**parameters).fit(matrix, values)
        else:
            estimator = HistGradientBoostingRegressor(
                loss="poisson",
                early_stopping=False,
                random_state=0,
                **parameters,
            )
            with threadpool_limits(limits=1):
                estimator.fit(matrix, values)
        estimators.append(estimator)
    return SklearnDirectPredictor(
        model_id=model_id,
        estimators=tuple(estimators),
        lag_columns=lag_columns,
        hyperparameters=dict(parameters),
    )


def _poisson_deviance(actual, predicted):
    clipped = max(float(predicted), POISSON_EPSILON)
    if actual == 0:
        return 2 * clipped
    return 2 * (clipped - actual + actual * math.log(actual / clipped))


def evaluate_predictor(rows, predictor):
    """Evaluate one explicit predictor without fitting or selecting on these rows."""
    rows, lag_columns = validate_training_rows(
        rows, require_full_history=predictor.model_id == DAMPED_HOLT_MODEL
    )
    if predictor.lag_columns != lag_columns:
        raise ValueError("evaluation rows do not match the artifact lag feature shape")
    absolute_errors = [0.0] * len(TARGET_COLUMNS)
    deviances = [0.0] * len(TARGET_COLUMNS)
    source_kinds = set()
    zero_predictions = 0
    started = time.perf_counter()
    for row in rows:
        source_kinds.add(row["source_kind"])
        forecast = predictor.predict(_features(row, lag_columns))
        for index, item in enumerate(forecast["predictions"]):
            actual = row[TARGET_COLUMNS[index]]
            predicted = item["predicted_demand"]
            absolute_errors[index] += abs(predicted - actual)
            deviances[index] += _poisson_deviance(actual, predicted)
            zero_predictions += predicted == 0
    elapsed = time.perf_counter() - started
    count = len(rows)
    by_horizon = [
        {
            "horizon": index + 1,
            "mae": absolute_errors[index] / count,
            "mean_poisson_deviance": deviances[index] / count,
        }
        for index in range(len(TARGET_COLUMNS))
    ]
    warnings = []
    if "synthetic" in source_kinds:
        warnings.append(
            "Synthetic data: metrics do not establish real-world predictive performance."
        )
    return {
        "schema_version": EVALUATION_SCHEMA_VERSION,
        "forecast_schema_version": FORECAST_SCHEMA_VERSION,
        "model": predictor.model_id,
        "primary_metric": "mean_absolute_error",
        "rows": count,
        "predictions": count * len(TARGET_COLUMNS),
        "source_kinds": sorted(source_kinds),
        "overall_mae": sum(absolute_errors) / (count * len(TARGET_COLUMNS)),
        "overall_mean_poisson_deviance": sum(deviances)
        / (count * len(TARGET_COLUMNS)),
        "poisson_deviance_prediction_floor": POISSON_EPSILON,
        "zero_predictions": zero_predictions,
        "prediction_seconds_total": elapsed,
        "prediction_seconds_per_row": elapsed / count,
        "by_horizon": by_horizon,
        "warnings": warnings,
    }


def _candidate_predictor(model_id, rows, lag_columns, parameters):
    if model_id == DAMPED_HOLT_MODEL:
        return DampedHoltPredictor(**parameters)
    return _fit_direct(rows, model_id, lag_columns, parameters)


def train_model(train_rows, validation_rows, *, model_id):
    """Select on validation, then refit a direct model on train plus validation."""
    if model_id not in EXTENDED_MODELS:
        raise ValueError(f"model_id: expected one of {', '.join(EXTENDED_MODELS)}")
    require_full = model_id == DAMPED_HOLT_MODEL
    train_rows, train_lags = validate_training_rows(
        train_rows, require_full_history=require_full
    )
    validation_rows, validation_lags = validate_training_rows(
        validation_rows, require_full_history=require_full
    )
    if train_lags != validation_lags:
        raise ValueError("train and validation rows must use the same lag feature shape")
    if (
        train_rows[-1]["prediction_time_seconds"]
        >= validation_rows[0]["prediction_time_seconds"]
    ):
        raise ValueError("train rows must end before validation rows begin")
    grid = (
        HOLT_GRID
        if model_id == DAMPED_HOLT_MODEL
        else POISSON_GRID
        if model_id == POISSON_MODEL
        else HGB_GRID
    )
    tuning_started = time.perf_counter()
    candidates = []
    for parameters in grid:
        predictor = _candidate_predictor(model_id, train_rows, train_lags, parameters)
        metrics = evaluate_predictor(validation_rows, predictor)
        candidates.append(
            (
                metrics["overall_mae"],
                json.dumps(parameters, sort_keys=True),
                predictor,
                metrics,
            )
        )
    _, _, selected, validation_metrics = min(candidates, key=lambda item: (item[0], item[1]))
    tuning_seconds = time.perf_counter() - tuning_started

    refit_started = time.perf_counter()
    if model_id == DAMPED_HOLT_MODEL:
        final_predictor = selected
    else:
        final_predictor = _fit_direct(
            [*train_rows, *validation_rows],
            model_id,
            train_lags,
            selected.hyperparameters,
        )
    refit_seconds = time.perf_counter() - refit_started
    manifest = {
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "forecast_schema_version": FORECAST_SCHEMA_VERSION,
        "model": model_id,
        "horizons": len(TARGET_COLUMNS),
        "interval_seconds": 300,
        "lag_columns": list(train_lags),
        "feature_names": list(feature_names(train_lags)),
        "excluded_feature_columns": [
            "prediction_time_seconds",
            "source_kind",
            "scenario_type",
            "scenario_id",
            "seed",
        ],
        "hyperparameters": dict(
            alpha=selected.alpha, beta=selected.beta, phi=selected.phi
        )
        if model_id == DAMPED_HOLT_MODEL
        else dict(selected.hyperparameters),
        "selection_metric": "validation_overall_mae",
        "validation_metrics": validation_metrics,
        "train_rows": len(train_rows),
        "validation_rows": len(validation_rows),
        "train_time_range_seconds": [
            train_rows[0]["prediction_time_seconds"],
            train_rows[-1]["prediction_time_seconds"],
        ],
        "validation_time_range_seconds": [
            validation_rows[0]["prediction_time_seconds"],
            validation_rows[-1]["prediction_time_seconds"],
        ],
        "source_kinds": sorted(
            {row["source_kind"] for row in (*train_rows, *validation_rows)}
        ),
        "tuning_seconds": tuning_seconds,
        "refit_seconds": refit_seconds,
        "python_version": platform.python_version(),
        "scikit_learn_version": version("scikit-learn"),
        "joblib_version": version("joblib"),
    }
    return TrainingOutcome(predictor=final_predictor, manifest=manifest)


def save_artifact(outcome, output_dir):
    """Write a new artifact directory without replacing prior results."""
    if not isinstance(outcome, TrainingOutcome):
        raise TypeError("outcome: expected TrainingOutcome")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    joblib.dump(outcome.predictor, output / "model.joblib")
    with (output / "manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(outcome.manifest, stream, indent=2, allow_nan=False)
        stream.write("\n")
    return output


def load_artifact(path):
    """Load a trusted local artifact after checking its adjacent manifest."""
    root = Path(path)
    with (root / "manifest.json").open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    required = {
        "artifact_schema_version",
        "forecast_schema_version",
        "model",
        "horizons",
        "interval_seconds",
        "lag_columns",
        "feature_names",
        "excluded_feature_columns",
        "hyperparameters",
        "selection_metric",
        "validation_metrics",
        "train_rows",
        "validation_rows",
        "train_time_range_seconds",
        "validation_time_range_seconds",
        "source_kinds",
        "tuning_seconds",
        "refit_seconds",
        "python_version",
        "scikit_learn_version",
        "joblib_version",
    }
    if not isinstance(manifest, dict) or set(manifest) != required:
        raise ValueError("artifact manifest: unexpected fields")
    if manifest["artifact_schema_version"] != ARTIFACT_SCHEMA_VERSION:
        raise ValueError("artifact manifest: unsupported schema version")
    if manifest["forecast_schema_version"] != FORECAST_SCHEMA_VERSION:
        raise ValueError("artifact manifest: unsupported forecast schema version")
    if manifest["model"] not in EXTENDED_MODELS:
        raise ValueError("artifact manifest: unsupported model")
    if manifest["horizons"] != len(TARGET_COLUMNS) or manifest["interval_seconds"] != 300:
        raise ValueError("artifact manifest: unsupported horizon or interval")
    lag_columns = tuple(manifest["lag_columns"])
    if lag_columns not in (LAG_COLUMNS, FULL_LAG_COLUMNS):
        raise ValueError("artifact manifest: unsupported lag feature shape")
    if manifest["feature_names"] != list(feature_names(lag_columns)):
        raise ValueError("artifact manifest: feature names do not match lag columns")
    if manifest["scikit_learn_version"] != version("scikit-learn"):
        raise ValueError("artifact manifest: scikit-learn version differs from runtime")
    if manifest["joblib_version"] != version("joblib"):
        raise ValueError("artifact manifest: joblib version differs from runtime")
    artifact_python = ".".join(str(manifest["python_version"]).split(".")[:2])
    runtime_python = ".".join(platform.python_version().split(".")[:2])
    if artifact_python != runtime_python:
        raise ValueError("artifact manifest: Python major/minor version differs from runtime")
    predictor = joblib.load(root / "model.joblib")
    if not isinstance(predictor, Predictor):
        raise ValueError("artifact model: expected a Module 3 Predictor")
    if predictor.model_id != manifest["model"]:
        raise ValueError("artifact model and manifest identifiers differ")
    if list(predictor.lag_columns) != manifest["lag_columns"]:
        raise ValueError("artifact model and manifest lag columns differ")
    return TrainingOutcome(predictor=predictor, manifest=manifest)
