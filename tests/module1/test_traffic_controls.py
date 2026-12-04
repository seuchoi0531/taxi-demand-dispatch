from dataclasses import replace

import pytest

from module1_simulation import SchoolZone, Simulation, TrafficSignal, load_config


def test_taxi_waits_then_slows_then_resumes_normal_speed():
    config = load_config("configs/module1_traffic_demo.toml")
    simulation = Simulation(replace(config, tick_seconds=3))
    simulation.reposition("taxi-2", [3, 1])

    simulation.advance(2)
    assert simulation.snapshot()[1].x_m == 20
    simulation.advance()
    assert simulation.snapshot()[1].x_m == pytest.approx(22)
    simulation.advance(3)
    assert simulation.snapshot()[1].x_m == pytest.approx(40)
    simulation.advance(2)

    events = simulation.events()
    waits = [event for event in events if event["event"] == "signal_wait_started"]
    assert [event["details"]["wait_seconds"] for event in waits] == [8]
    assert events[-1]["event"] == "reposition_completed"
    assert events[-1]["time_seconds"] == pytest.approx(23)
    metrics = simulation.metrics()["by_taxi"]["taxi-2"]
    assert metrics["reposition_seconds"] == pytest.approx(23)
    assert metrics["empty_distance_m"] == pytest.approx(40)


def test_reverse_school_zone_pickup_limit_and_no_stop_mid_segment():
    config = load_config("configs/module1_traffic_demo.toml")
    taxis = list(config.taxis)
    taxis[1] = replace(taxis[1], initial_node=(2, 1))
    config = replace(config, taxis=tuple(taxis), tick_seconds=1,
                     traffic_signal=TrafficSignal((2, 1), 1, 2))
    calls = [{"call_id": "call", "origin": [1, 1], "destination": [0, 1],
              "requested_at_seconds": 0}]
    simulation = Simulation(config, calls)
    simulation.advance()
    simulation.dispatch("taxi-2", "call")
    simulation.advance(10)

    assert simulation.passenger_snapshots()[0].picked_up_at_seconds == pytest.approx(11)
    assert all(event["event"] != "signal_wait_started" for event in simulation.events())


def test_school_zone_requires_one_road_segment():
    with pytest.raises(ValueError, match="adjacent"):
        SchoolZone((0, 0), (1, 1), 2)
