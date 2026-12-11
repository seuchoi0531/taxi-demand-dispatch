"""Executable checks for the extended Module 3 forecast boundary."""

import json
import math
import re
from pathlib import Path

from module3_prediction.predictors import DampedHoltPredictor


def test_extended_forecast_matches_schema_and_time_semantics():
    schema = json.loads(
        Path("docs/contracts/module3_forecast_v0_2.schema.json").read_text(
            encoding="utf-8"
        )
    )
    features = {
        "prediction_time_seconds": 7200,
        "zone_id": "zone-2-1",
        "source_kind": "real",
        **{f"lag_{index}": index % 4 for index in range(1, 13)},
        "rolling_mean_3": 2.0,
        "rolling_mean_6": 1.5,
        "rolling_mean_12": 1.75,
    }
    forecast = DampedHoltPredictor(alpha=0.5, beta=0.1, phi=0.9).predict(features)
    assert set(forecast) == set(schema["required"]) == set(schema["properties"])
    assert forecast["schema_version"] == schema["properties"]["schema_version"]["const"]
    assert forecast["model"] in schema["properties"]["model"]["enum"]
    assert re.fullmatch(schema["properties"]["zone_id"]["pattern"], forecast["zone_id"])
    for horizon, item in enumerate(forecast["predictions"], start=1):
        assert item["horizon"] == horizon
        assert item["interval_start_seconds"] == 7200 + (horizon - 1) * 300
        assert math.isfinite(item["predicted_demand"]) and item["predicted_demand"] >= 0
