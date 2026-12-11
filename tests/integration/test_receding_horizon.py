from dataclasses import replace

from module1_simulation import Simulation, load_config
from module3_prediction import predict
from scripts.receding_horizon import run_receding_horizon


def _forecast_rows(observation):
    now = int(observation["time_seconds"])
    rows = []
    for x in range(3):
        for y in range(3):
            rows.append(
                {
                    "prediction_time_seconds": now,
                    "zone_id": f"zone-{x}-{y}",
                    "source_kind": "synthetic",
                    "lag_1": 0,
                    "lag_2": 0,
                    "lag_3": 0,
                    "lag_6": 0,
                    "lag_12": 0,
                    "rolling_mean_3": 0.0,
                    "rolling_mean_6": 0.0,
                    "rolling_mean_12": 0.0,
                }
            )
    return [predict(row, model="rolling-mean-12") for row in rows]


def test_replans_with_a_new_forecast_every_five_minutes():
    config = replace(load_config("configs/module1_demo.toml"), tick_seconds=1)
    simulation = Simulation(config)
    simulation.advance(3600)
    forecast_times = []

    def provider(observation):
        forecast_times.append(observation["time_seconds"])
        return _forecast_rows(observation)

    result = run_receding_horizon(
        simulation,
        end_time_seconds=4500,
        forecast_provider=provider,
        dispatch_strategy="nearest-idle",
        reposition_strategy="forecast-mpc-weighted-min-cost-flow",
    )

    assert forecast_times == [3600, 3900, 4200]
    assert [item["time_seconds"] for item in result["replans"]] == forecast_times
    assert all(
        len(horizons) == 6
        for item in result["replans"]
        for horizons in item["forecast_horizons"].values()
    )
    assert all(
        item["plan"]["policy"]
        == "nearest-idle+forecast-mpc-weighted-min-cost-flow-reposition"
        for item in result["replans"]
    )
    assert result["end_time_seconds"] == 4500
