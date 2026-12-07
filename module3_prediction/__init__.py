"""Public entry points for reproducible demand forecasting."""

from .baseline import evaluate, load_rows, predict, write_json
from .predictors import (
    DAMPED_HOLT_MODEL,
    HIST_GRADIENT_BOOSTING_MODEL,
    POISSON_MODEL,
    DampedHoltPredictor,
    SklearnDirectPredictor,
    damped_holt_forecast,
)
from .report import build_html_report, write_html_report
from .training import (
    evaluate_predictor,
    load_artifact,
    load_model_rows,
    save_artifact,
    train_model,
)

__all__ = [
    "DAMPED_HOLT_MODEL",
    "DampedHoltPredictor",
    "HIST_GRADIENT_BOOSTING_MODEL",
    "POISSON_MODEL",
    "SklearnDirectPredictor",
    "build_html_report",
    "damped_holt_forecast",
    "evaluate",
    "evaluate_predictor",
    "load_artifact",
    "load_model_rows",
    "load_rows",
    "predict",
    "save_artifact",
    "train_model",
    "write_html_report",
    "write_json",
]
