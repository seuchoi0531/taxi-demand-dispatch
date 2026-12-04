"""Load simulation settings and existing call data, without generating calls."""

from dataclasses import dataclass
import json
from pathlib import Path
import tomllib

from .city import fields, identifier, node, number


@dataclass(frozen=True)
class TaxiConfig:
    taxi_id: str
    speed_mps: float
    initial_node: tuple[int, int]

    def __post_init__(self) -> None:
        identifier(self.taxi_id, "taxi_id")
        number(self.speed_mps, f"{self.taxi_id}.speed_mps", positive=True)
        object.__setattr__(self, "initial_node", node(self.initial_node, self.taxi_id))


@dataclass(frozen=True)
class TrafficSignal:
    intersection: tuple[int, int]
    red_seconds: float
    green_seconds: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "intersection", node(self.intersection, "signal intersection"))
        number(self.red_seconds, "red_seconds", positive=True)
        number(self.green_seconds, "green_seconds", positive=True)
        number(self.red_seconds + self.green_seconds, "signal cycle", positive=True)

    def wait_seconds(self, time_seconds: float) -> float:
        phase = time_seconds % (self.red_seconds + self.green_seconds)
        return max(0.0, self.red_seconds - phase)


@dataclass(frozen=True)
class SchoolZone:
    start: tuple[int, int]
    end: tuple[int, int]
    speed_limit_mps: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", node(self.start, "school zone start"))
        object.__setattr__(self, "end", node(self.end, "school zone end"))
        if sum(abs(a - b) for a, b in zip(self.start, self.end)) != 1:
            raise ValueError("school zone: start and end must be adjacent intersections")
        number(self.speed_limit_mps, "speed_limit_mps", positive=True)


@dataclass(frozen=True)
class SimulationConfig:
    blocks: int
    block_size_m: float
    tick_seconds: float
    taxis: tuple[TaxiConfig, ...]
    traffic_signal: TrafficSignal | None = None
    school_zone: SchoolZone | None = None

    def __post_init__(self) -> None:
        if type(self.blocks) is not int or self.blocks != 3:
            raise ValueError("blocks: this MVP requires 3 × 3 blocks")
        number(self.block_size_m, "block_size_m", positive=True)
        number(self.tick_seconds, "tick_seconds", positive=True)
        if len(self.taxis) != 3 or any(not isinstance(t, TaxiConfig) for t in self.taxis):
            raise ValueError("taxis: expected exactly 3 TaxiConfig objects")
        object.__setattr__(self, "taxis", tuple(self.taxis))
        if len({t.taxi_id for t in self.taxis}) != 3:
            raise ValueError("duplicate taxi_id")
        if self.traffic_signal is not None and not isinstance(self.traffic_signal, TrafficSignal):
            raise ValueError("traffic_signal: expected a TrafficSignal")
        if self.school_zone is not None and not isinstance(self.school_zone, SchoolZone):
            raise ValueError("school_zone: expected a SchoolZone")


def load_config(path: str | Path) -> SimulationConfig:
    with Path(path).open("rb") as source:
        data = tomllib.load(source)
    signal = data.pop("traffic_signal", None)
    zone = data.pop("school_zone", None)
    fields(data, {"blocks", "block_size_m", "tick_seconds", "taxis"}, "configuration")
    if signal is not None:
        fields(signal, {"intersection", "red_seconds", "green_seconds"}, "traffic_signal")
        signal = TrafficSignal(**signal)
    if zone is not None:
        fields(zone, {"start", "end", "speed_limit_mps"}, "school_zone")
        zone = SchoolZone(**zone)
    if not isinstance(data["taxis"], list):
        raise ValueError("taxis: expected a list")
    taxis = []
    for taxi in data["taxis"]:
        fields(taxi, {"taxi_id", "speed_mps", "initial_node"}, "taxi configuration")
        taxis.append(TaxiConfig(**taxi))
    return SimulationConfig(
        data["blocks"], data["block_size_m"], data["tick_seconds"], tuple(taxis), signal, zone,
    )


def load_calls(path: str | Path) -> list[dict]:
    with Path(path).open(encoding="utf-8") as source:
        data = json.load(source)
    fields(data, {"schema_version", "calls"}, "call scenario")
    if data["schema_version"] != "0.1" or not isinstance(data["calls"], list):
        raise ValueError("call scenario: expected schema_version '0.1' and a calls list")
    return data["calls"]
