"""Versioned predictors for trained and damped-trend demand forecasts."""

import math
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .baseline import (
    HORIZONS,
    INTERVAL_SECONDS,
    LAG_COLUMNS,
    ROLLING_COLUMNS,
    ZONES,
)

DAMPED_HOLT_MODEL = "damped-holt"
POISSON_MODEL = "poisson-regression"
HIST_GRADIENT_BOOSTING_MODEL = "hist-gradient-boosting-poisson"
TRAINED_MODELS = (POISSON_MODEL, HIST_GRADIENT_BOOSTING_MODEL)
EXTENDED_MODELS = (DAMPED_HOLT_MODEL, *TRAINED_MODELS)
FULL_LAG_COLUMNS = tuple(f"lag_{index}" for index in range(1, 13))
METADATA_COLUMNS = ("prediction_time_seconds", "zone_id", "source_kind")
FORECAST_SCHEMA_VERSION = "module3-forecast-0.2"


@runtime_checkable
class Predictor(Protocol):
    """Common boundary used by artifact-backed Module 3 predictors."""

    model_id: str
    lag_columns: tuple[str, ...]

    def predict(self, features):
        """Return one version 0.2 forecast."""


def _non_negative_integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name}: expected a non-negative integer")
    return value


def _non_negative_number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name}: expected a finite non-negative number")
    return value


def validate_features(features, lag_columns):
    """Validate one exact online feature mapping for an artifact."""
    expected = {*METADATA_COLUMNS, *lag_columns, *ROLLING_COLUMNS}
    if not isinstance(features, dict) or set(features) != expected:
        raise ValueError(
            "features: expected exactly metadata, artifact lag, and rolling fields"
        )
    prediction_time = _non_negative_integer(
        features["prediction_time_seconds"], "prediction_time_seconds"
    )
    if prediction_time % INTERVAL_SECONDS:
        raise ValueError("prediction_time_seconds: expected a 300-second boundary")
    if features["zone_id"] not in ZONES:
        raise ValueError("zone_id: expected zone-0-0 through zone-2-2")
    if features["source_kind"] not in ("real", "synthetic"):
        raise ValueError("source_kind: expected real or synthetic")
    for name in lag_columns:
        _non_negative_integer(features[name], name)
    for name in ROLLING_COLUMNS:
        _non_negative_number(features[name], name)
    return features


def feature_vector(features, lag_columns):
    """Encode numerical history and a deterministic zone one-hot vector."""
    validate_features(features, lag_columns)
    numerical = [float(features[name]) for name in (*lag_columns, *ROLLING_COLUMNS)]
    one_hot = [1.0 if features["zone_id"] == zone else 0.0 for zone in ZONES]
    return [*numerical, *one_hot]


def feature_names(lag_columns):
    return (*lag_columns, *ROLLING_COLUMNS, *(f"zone={zone}" for zone in ZONES))


def _forecast(features, model_id, demands):
    prediction_time = features["prediction_time_seconds"]
    checked = []
    for horizon, demand in enumerate(demands, start=1):
        if type(demand) not in (int, float) or not math.isfinite(demand) or demand < 0:
            raise ValueError(
                f"{model_id} H{horizon}: expected a finite non-negative prediction"
            )
        checked.append(float(demand))
    if len(checked) != HORIZONS:
        raise ValueError(f"{model_id}: expected exactly {HORIZONS} predictions")
    return {
        "schema_version": FORECAST_SCHEMA_VERSION,
        "model": model_id,
        "prediction_time_seconds": prediction_time,
        "zone_id": features["zone_id"],
        "interval_seconds": INTERVAL_SECONDS,
        "predictions": [
            {
                "horizon": horizon,
                "interval_start_seconds": prediction_time
                + (horizon - 1) * INTERVAL_SECONDS,
                "predicted_demand": checked[horizon - 1],
            }
            for horizon in range(1, HORIZONS + 1)
        ],
    }


def damped_holt_forecast(history, *, alpha, beta, phi, horizons=HORIZONS):
    """Forecast a complete oldest-to-newest series with damped Holt equations."""
    history = list(history)
    if len(history) < 2:
        raise ValueError("history: expected at least two consecutive observations")
    for index, value in enumerate(history):
        _non_negative_number(value, f"history[{index}]")
    for name, value in (("alpha", alpha), ("beta", beta), ("phi", phi)):
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 1:
            raise ValueError(f"{name}: expected a finite number in (0, 1]")
    if type(horizons) is not int or horizons <= 0:
        raise ValueError("horizons: expected a positive integer")

    level = float(history[0])
    trend = float(history[1]) - float(history[0])
    for observation in history[1:]:
        previous_level = level
        level = alpha * observation + (1 - alpha) * (level + phi * trend)
        trend = beta * (level - previous_level) + (1 - beta) * phi * trend

    result = []
    damped_sum = 0.0
    for horizon in range(1, horizons + 1):
        damped_sum += phi**horizon
        result.append(max(0.0, level + damped_sum * trend))
    return result


@dataclass(frozen=True)
class DampedHoltPredictor:
    alpha: float
    beta: float
    phi: float
    model_id: str = DAMPED_HOLT_MODEL
    lag_columns: tuple[str, ...] = FULL_LAG_COLUMNS

    def predict(self, features):
        validate_features(features, self.lag_columns)
        history = [features[name] for name in reversed(self.lag_columns)]
        demands = damped_holt_forecast(
            history, alpha=self.alpha, beta=self.beta, phi=self.phi
        )
        return _forecast(features, self.model_id, demands)


@dataclass(frozen=True)
class ConstantRegressor:
    """Pickle-safe zero-count fallback for a horizon with no positive targets."""

    value: float

    def predict(self, rows):
        return [self.value] * len(rows)


@dataclass(frozen=True)
class SklearnDirectPredictor:
    model_id: str
    estimators: tuple[object, ...]
    lag_columns: tuple[str, ...]
    hyperparameters: dict

    def __post_init__(self):
        if self.model_id not in TRAINED_MODELS:
            raise ValueError(f"model_id: expected one of {', '.join(TRAINED_MODELS)}")
        if len(self.estimators) != HORIZONS:
            raise ValueError(f"estimators: expected exactly {HORIZONS} estimators")
        if self.lag_columns not in (LAG_COLUMNS, FULL_LAG_COLUMNS):
            raise ValueError("lag_columns: expected legacy or complete 12-lag features")

    def predict(self, features):
        vector = [feature_vector(features, self.lag_columns)]
        demands = []
        for horizon, estimator in enumerate(self.estimators, start=1):
            prediction = estimator.predict(vector)
            if len(prediction) != 1:
                raise ValueError(f"{self.model_id} H{horizon}: invalid estimator output")
            demands.append(float(prediction[0]))
        return _forecast(features, self.model_id, demands)
