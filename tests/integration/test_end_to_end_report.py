"""The integration evaluator reports experiment results without completion gates."""

from types import SimpleNamespace

import pytest

from scripts.evaluate_end_to_end import evaluate_scenario, write_html_report


class _ArtifactPredictor:
    model_id = "hist-gradient-boosting-poisson"
    lag_columns = tuple(f"lag_{index}" for index in range(1, 13))

    def predict(self, features):
        assert all(name in features for name in self.lag_columns)
        prediction_time = features["prediction_time_seconds"]
        return {
            "schema_version": "module3-forecast-0.2",
            "model": self.model_id,
            "prediction_time_seconds": prediction_time,
            "zone_id": features["zone_id"],
            "interval_seconds": 300,
            "predictions": [
                {
                    "horizon": horizon,
                    "interval_start_seconds": prediction_time + (horizon - 1) * 300,
                    "predicted_demand": float(features["rolling_mean_12"]),
                }
                for horizon in range(1, 7)
            ],
        }


def test_evaluation_report_exposes_policy_results_without_completion_gates(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "scripts.evaluate_end_to_end.load_artifact",
        lambda path: SimpleNamespace(predictor=_ArtifactPredictor()),
    )
    result = evaluate_scenario(
        artifact="trusted-artifact",
        dispatch_strategy="global-min-cost",
        reposition_strategy="forecast-surplus-min-cost-flow",
    )

    assert "verdict" not in result
    assert "checks" not in result
    assert result["model"] == "hist-gradient-boosting-poisson"
    assert result["artifact"] == "trusted-artifact"
    assert result["reposition_plan"]["schema_version"] == "module4-plan-0.2"
    assert (
        result["forecast_policy"]["policy"]
        == "global-min-cost+forecast-min-cost-flow-reposition"
    )
    assert result["history"]["call_count"] == 50
    assert set(result["history"]["calls_by_zone"]) == set(result["forecast_h1"])
    assert result["forecast_policy"]["pickup_distance_m"] == pytest.approx(380)
    assert result["control_policy"]["pickup_distance_m"] == pytest.approx(420)
    assert (
        result["forecast_policy"]["mean_live_wait_seconds"]
        < result["control_policy"]["mean_live_wait_seconds"]
    )
    # In this fixture, repositioning moves the same empty travel earlier rather
    # than reducing total empty distance. The report must preserve this tradeoff.
    assert result["forecast_policy"]["empty_distance_m"] == pytest.approx(
        result["control_policy"]["empty_distance_m"]
    )

    first = write_html_report(result, tmp_path / "integration.html")
    second = write_html_report(result, tmp_path / "integration.html")
    assert first.name == "integration.html"
    assert second.name == "integration_2.html"
    document = first.read_text(encoding="utf-8")
    assert "Module 1–4 정책 비교 실험" in document
    assert "통합 완료 판정이나 실제 데이터에서의 성능을 의미하지 않습니다" in document
    assert '<div class="card card-wide"><span>알고리즘</span>' in document
    assert '<div class="card card-wide"><span>Policy</span>' in document
    assert "통합 완료 판정 조건" not in document
    assert ">PASS<" not in document
    assert "원본 평가 JSON" in document


def test_pattern_scenario_uses_seed_and_same_dispatch_control(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "scripts.evaluate_end_to_end.load_artifact",
        lambda path: SimpleNamespace(predictor=_ArtifactPredictor()),
    )
    monkeypatch.setattr(
        "scripts.evaluate_end_to_end.PATTERN_EVALUATION_SECONDS", 300
    )

    result = evaluate_scenario(
        artifact="trusted-artifact",
        scenario="shock-drop",
        seed=44,
        dispatch_strategy="global-min-cost",
        reposition_strategy="forecast-surplus-greedy",
    )

    assert result["schema_version"] == "end-to-end-evaluation-0.2"
    assert result["scenario"] == "shock-drop"
    assert result["seed"] == 44
    assert result["scenario_manifest_id"].endswith("seed-44")
    assert result["evaluation_call_count"] > 0
    assert result["replan_count"] == 1
    assert result["control_policy"]["policy"] == "global-min-cost"
    assert result["forecast_policy"]["reposition_commands"] == len(
        result["reposition_decisions"]
    )

    document = write_html_report(result, tmp_path / "scenario.html").read_text(
        encoding="utf-8"
    )
    assert "<strong>shock-drop · seed 44</strong>" in document
    assert "<small>seed 44</small>" not in document


def test_scenario_hgb_training_requires_scenario():
    with pytest.raises(ValueError, match="requires scenario"):
        evaluate_scenario(train_scenario_hgb=True)
