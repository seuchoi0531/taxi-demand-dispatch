"""Pure Module 4 policy logic over public observation and forecast contracts."""

from collections.abc import Mapping, Sequence
import math


ZONES = tuple(f"zone-{x}-{y}" for x in range(3) for y in range(3))
DISPATCH_STRATEGIES = ("nearest-idle", "global-min-cost")
REPOSITION_STRATEGIES = (
    "none",
    "forecast-surplus-greedy",
    "forecast-surplus-min-cost-flow",
    "forecast-mpc-weighted-min-cost-flow",
)
MPC_HORIZON_WEIGHTS = (6, 5, 4, 3, 2, 1)
FORECAST_MODELS_BY_VERSION = {
    "module3-forecast-0.1": ("rolling-mean-12", "recent-trend"),
    "module3-forecast-0.2": (
        "rolling-mean-12",
        "recent-trend",
        "damped-holt",
        "poisson-regression",
        "hist-gradient-boosting-poisson",
    ),
}
TAXI_STATES = ("idle", "to_pickup", "occupied", "repositioning")
PASSENGER_STATES = ("waiting", "assigned", "onboard", "completed")


def _number(value, name, *, positive=False):
    valid = type(value) in (int, float) and math.isfinite(value)
    if not valid or (value <= 0 if positive else value < 0):
        bound = "positive" if positive else "non-negative"
        raise ValueError(f"{name}: expected a finite {bound} number")
    return value


def _finite_number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name}: expected a finite number")
    return value


def _identifier(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name}: expected a non-empty string")
    return value


def _exact_fields(value, expected, name):
    if not isinstance(value, Mapping) or set(value) != set(expected):
        raise ValueError(f"{name}: expected exactly these fields: {sorted(expected)}")


def _node(value, name):
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(type(part) is not int or not 0 <= part <= 3 for part in value)):
        raise ValueError(f"{name}: expected an intersection [x,y] with integers 0..3")
    return tuple(value)


def _zone_at(x_m, y_m, block_size_m):
    extent = 3 * block_size_m
    if not 0 <= x_m <= extent or not 0 <= y_m <= extent:
        raise ValueError("taxi position: expected coordinates inside the city")
    x = min(int(x_m / block_size_m), 2)
    y = min(int(y_m / block_size_m), 2)
    return f"zone-{x}-{y}"


def _validate_observation(observation, block_size_m):
    _number(block_size_m, "block_size_m", positive=True)
    _exact_fields(
        observation,
        {"schema_version", "tick", "time_seconds", "taxis", "passengers", "metrics"},
        "observation",
    )
    if observation["schema_version"] != "0.1":
        raise ValueError("observation.schema_version: expected 0.1")
    if type(observation["tick"]) is not int or observation["tick"] < 0:
        raise ValueError("observation.tick: expected a non-negative integer")
    now = _number(observation["time_seconds"], "observation.time_seconds")
    if not isinstance(observation["taxis"], list):
        raise ValueError("observation.taxis: expected a list")
    if not isinstance(observation["passengers"], list):
        raise ValueError("observation.passengers: expected a list")
    if not isinstance(observation["metrics"], Mapping):
        raise ValueError("observation.metrics: expected an object")

    taxis = []
    taxi_ids = set()
    taxi_fields = {
        "taxi_id", "x_m", "y_m", "heading_degrees", "distance_m", "state",
        "call_id", "zone_id",
    }
    for index, taxi in enumerate(observation["taxis"]):
        name = f"observation.taxis[{index}]"
        _exact_fields(taxi, taxi_fields, name)
        taxi_id = _identifier(taxi["taxi_id"], f"{name}.taxi_id")
        if taxi_id in taxi_ids:
            raise ValueError(f"{name}.taxi_id: duplicate {taxi_id}")
        taxi_ids.add(taxi_id)
        x_m = _number(taxi["x_m"], f"{name}.x_m")
        y_m = _number(taxi["y_m"], f"{name}.y_m")
        _finite_number(taxi["heading_degrees"], f"{name}.heading_degrees")
        _number(taxi["distance_m"], f"{name}.distance_m")
        if taxi["state"] not in TAXI_STATES:
            raise ValueError(f"{name}.state: unsupported taxi state")
        if taxi["call_id"] is not None:
            _identifier(taxi["call_id"], f"{name}.call_id")
        expected_zone = _zone_at(x_m, y_m, block_size_m)
        if taxi["zone_id"] != expected_zone:
            raise ValueError(f"{name}.zone_id: expected {expected_zone}")
        taxis.append(dict(taxi))

    passengers = []
    call_ids = set()
    passenger_fields = {
        "call_id", "origin", "destination", "requested_at_seconds", "state",
        "taxi_id", "assigned_at_seconds", "picked_up_at_seconds",
        "completed_at_seconds", "x_m", "y_m", "wait_seconds",
    }
    for index, passenger in enumerate(observation["passengers"]):
        name = f"observation.passengers[{index}]"
        _exact_fields(passenger, passenger_fields, name)
        call_id = _identifier(passenger["call_id"], f"{name}.call_id")
        if call_id in call_ids:
            raise ValueError(f"{name}.call_id: duplicate {call_id}")
        call_ids.add(call_id)
        _node(passenger["origin"], f"{name}.origin")
        _node(passenger["destination"], f"{name}.destination")
        requested = _number(passenger["requested_at_seconds"], f"{name}.requested_at_seconds")
        if requested > now:
            raise ValueError(f"{name}.requested_at_seconds: future calls are not observable")
        if passenger["state"] not in PASSENGER_STATES:
            raise ValueError(f"{name}.state: unsupported passenger state")
        if passenger["taxi_id"] is not None:
            _identifier(passenger["taxi_id"], f"{name}.taxi_id")
        for field in ("assigned_at_seconds", "picked_up_at_seconds", "completed_at_seconds"):
            if passenger[field] is not None:
                _number(passenger[field], f"{name}.{field}")
        _number(passenger["x_m"], f"{name}.x_m")
        _number(passenger["y_m"], f"{name}.y_m")
        _number(passenger["wait_seconds"], f"{name}.wait_seconds")
        passengers.append(dict(passenger))
    return now, taxis, passengers


def _validate_forecasts(forecasts, now):
    if not isinstance(forecasts, Sequence) or isinstance(forecasts, (str, bytes)):
        raise ValueError("forecasts: expected a sequence")
    if len(forecasts) != len(ZONES):
        raise ValueError("forecasts: expected exactly one forecast for each of 9 zones")
    demands = {}
    horizon_demands = {}
    model = None
    schema_version = None
    forecast_fields = {
        "schema_version", "model", "prediction_time_seconds", "zone_id",
        "interval_seconds", "predictions",
    }
    prediction_fields = {"horizon", "interval_start_seconds", "predicted_demand"}
    for index, forecast in enumerate(forecasts):
        name = f"forecasts[{index}]"
        _exact_fields(forecast, forecast_fields, name)
        if forecast["schema_version"] not in FORECAST_MODELS_BY_VERSION:
            raise ValueError(f"{name}.schema_version: unsupported forecast contract")
        schema_version = (
            forecast["schema_version"] if schema_version is None else schema_version
        )
        if forecast["schema_version"] != schema_version:
            raise ValueError("forecasts: all zones must use the same schema version")
        if forecast["model"] not in FORECAST_MODELS_BY_VERSION[schema_version]:
            raise ValueError(f"{name}.model: unsupported forecast model")
        model = forecast["model"] if model is None else model
        if forecast["model"] != model:
            raise ValueError("forecasts: all zones must use the same model")
        prediction_time = forecast["prediction_time_seconds"]
        if type(prediction_time) is not int or prediction_time < 0 or prediction_time % 300:
            raise ValueError(f"{name}.prediction_time_seconds: expected a 300-second boundary")
        if not math.isclose(prediction_time, now, rel_tol=0, abs_tol=1e-9):
            raise ValueError("forecasts: prediction time must match observation time")
        zone_id = forecast["zone_id"]
        if zone_id not in ZONES or zone_id in demands:
            raise ValueError(f"{name}.zone_id: expected one unique known zone")
        if forecast["interval_seconds"] != 300:
            raise ValueError(f"{name}.interval_seconds: expected 300")
        predictions = forecast["predictions"]
        if not isinstance(predictions, list) or len(predictions) != 6:
            raise ValueError(f"{name}.predictions: expected six horizons")
        for offset, prediction in enumerate(predictions):
            item_name = f"{name}.predictions[{offset}]"
            _exact_fields(prediction, prediction_fields, item_name)
            horizon = offset + 1
            if prediction["horizon"] != horizon:
                raise ValueError(f"{item_name}.horizon: expected {horizon}")
            if prediction["interval_start_seconds"] != prediction_time + offset * 300:
                raise ValueError(f"{item_name}.interval_start_seconds: invalid horizon time")
            _number(prediction["predicted_demand"], f"{item_name}.predicted_demand")
        values = tuple(float(item["predicted_demand"]) for item in predictions)
        demands[zone_id] = values[0]
        horizon_demands[zone_id] = values
    if set(demands) != set(ZONES):
        raise ValueError("forecasts: expected all zones exactly once")
    return model, demands, horizon_demands


def _mpc_weighted_demands(horizon_demands):
    """Return a near-term-weighted demand rate for receding-horizon planning."""
    total_weight = sum(MPC_HORIZON_WEIGHTS)
    return {
        zone: sum(
            weight * demand
            for weight, demand in zip(
                MPC_HORIZON_WEIGHTS, horizon_demands[zone], strict=True
            )
        )
        / total_weight
        for zone in ZONES
    }


def _road_distance(x_m, y_m, destination, block_size_m):
    target_x, target_y = (part * block_size_m for part in destination)
    return abs(x_m - target_x) + abs(y_m - target_y)


def _movement_cost(taxi, destination, block_size_m, cost_provider):
    if cost_provider is None:
        return _road_distance(
            taxi["x_m"], taxi["y_m"], destination, block_size_m
        )
    cost = cost_provider(dict(taxi), list(destination), block_size_m)
    if cost is None:
        return None
    return _number(cost, "cost_provider result")


def _waiting_passengers(passengers):
    return sorted(
        (passenger for passenger in passengers if passenger["state"] == "waiting"),
        key=lambda passenger: (
            passenger["requested_at_seconds"],
            passenger["call_id"],
        ),
    )


def _dispatch_nearest(
    now, taxis, passengers, block_size_m, cost_provider
):
    available = {taxi["taxi_id"]: taxi for taxi in taxis if taxi["state"] == "idle"}
    commands = []
    decisions = []
    for passenger in _waiting_passengers(passengers):
        if not available:
            break
        candidates = []
        for taxi in available.values():
            cost = _movement_cost(
                taxi, passenger["origin"], block_size_m, cost_provider
            )
            if cost is not None:
                candidates.append((cost, taxi["taxi_id"], taxi))
        if not candidates:
            raise ValueError(
                f"dispatch: no reachable idle taxi for {passenger['call_id']}"
            )
        distance, _, taxi = min(candidates)
        commands.append(
            {
                "type": "dispatch",
                "taxi_id": taxi["taxi_id"],
                "call_id": passenger["call_id"],
            }
        )
        decisions.append(
            {
                "type": "dispatch",
                "taxi_id": taxi["taxi_id"],
                "call_id": passenger["call_id"],
                "wait_seconds": now - passenger["requested_at_seconds"],
                "pickup_distance_m": distance,
            }
        )
        del available[taxi["taxi_id"]]
    return commands, decisions, set(available)


def _minimum_assignment(costs):
    """Return one minimum-cost column per row for a rows <= columns matrix."""
    if not costs:
        return []
    row_count = len(costs)
    column_count = len(costs[0])
    if row_count > column_count or any(len(row) != column_count for row in costs):
        raise ValueError("assignment costs: expected a rectangular rows <= columns matrix")

    row_potential = [0.0] * (row_count + 1)
    column_potential = [0.0] * (column_count + 1)
    matched_row = [0] * (column_count + 1)
    predecessor = [0] * (column_count + 1)
    tolerance = 1e-12

    for row_index in range(1, row_count + 1):
        matched_row[0] = row_index
        minimum = [math.inf] * (column_count + 1)
        used = [False] * (column_count + 1)
        column = 0
        while True:
            used[column] = True
            current_row = matched_row[column]
            delta = math.inf
            next_column = 0
            for candidate in range(1, column_count + 1):
                if used[candidate]:
                    continue
                reduced = (
                    costs[current_row - 1][candidate - 1]
                    - row_potential[current_row]
                    - column_potential[candidate]
                )
                if reduced < minimum[candidate] - tolerance:
                    minimum[candidate] = reduced
                    predecessor[candidate] = column
                if minimum[candidate] < delta - tolerance:
                    delta = minimum[candidate]
                    next_column = candidate
            if not math.isfinite(delta):
                raise ValueError("global-min-cost dispatch: no feasible assignment")
            for candidate in range(column_count + 1):
                if used[candidate]:
                    row_potential[matched_row[candidate]] += delta
                    column_potential[candidate] -= delta
                else:
                    minimum[candidate] -= delta
            column = next_column
            if matched_row[column] == 0:
                break
        while True:
            previous = predecessor[column]
            matched_row[column] = matched_row[previous]
            column = previous
            if column == 0:
                break

    assignment = [-1] * row_count
    for column in range(1, column_count + 1):
        if matched_row[column]:
            assignment[matched_row[column] - 1] = column - 1
    return assignment


def _dispatch_global_min_cost(
    now, taxis, passengers, block_size_m, cost_provider
):
    available = sorted(
        (taxi for taxi in taxis if taxi["state"] == "idle"),
        key=lambda taxi: taxi["taxi_id"],
    )
    selected = _waiting_passengers(passengers)[: len(available)]
    if not selected:
        return [], [], {taxi["taxi_id"] for taxi in available}

    costs = []
    for passenger in selected:
        row = []
        for taxi in available:
            cost = _movement_cost(
                taxi, passenger["origin"], block_size_m, cost_provider
            )
            row.append(math.inf if cost is None else cost)
        costs.append(row)
    assignment = _minimum_assignment(costs)

    commands = []
    decisions = []
    assigned_ids = set()
    for passenger, taxi_index in zip(selected, assignment, strict=True):
        taxi = available[taxi_index]
        distance = costs[len(commands)][taxi_index]
        assigned_ids.add(taxi["taxi_id"])
        commands.append(
            {
                "type": "dispatch",
                "taxi_id": taxi["taxi_id"],
                "call_id": passenger["call_id"],
            }
        )
        decisions.append(
            {
                "type": "dispatch",
                "taxi_id": taxi["taxi_id"],
                "call_id": passenger["call_id"],
                "wait_seconds": now - passenger["requested_at_seconds"],
                "pickup_distance_m": distance,
            }
        )
    return commands, decisions, {
        taxi["taxi_id"] for taxi in available if taxi["taxi_id"] not in assigned_ids
    }


def _zone_anchor(zone_id):
    _, x, y = zone_id.split("-")
    return [int(x), int(y)]


def _reposition_inputs(taxis, available_ids, demands):
    available = {taxi["taxi_id"]: taxi for taxi in taxis if taxi["taxi_id"] in available_ids}
    by_zone = {zone_id: [] for zone_id in ZONES}
    for taxi in available.values():
        by_zone[taxi["zone_id"]].append(taxi)
    for zone_taxis in by_zone.values():
        zone_taxis.sort(key=lambda taxi: taxi["taxi_id"])

    required = {zone: math.ceil(demands[zone]) for zone in ZONES}
    surplus = {zone: max(0, len(by_zone[zone]) - required[zone]) for zone in ZONES}
    deficit = {zone: max(0, required[zone] - len(by_zone[zone])) for zone in ZONES}
    return available, by_zone, surplus, deficit


def _reposition_greedy(
    taxis, available_ids, demands, block_size_m, cost_provider
):
    available, _, surplus, deficit = _reposition_inputs(
        taxis, available_ids, demands
    )
    candidates = dict(available)
    commands = []
    decisions = []
    while any(surplus.values()) and any(deficit.values()):
        target_zone = min(
            (zone for zone in ZONES if deficit[zone] > 0),
            key=lambda zone: (-deficit[zone], -demands[zone], zone),
        )
        destination = _zone_anchor(target_zone)
        reachable = []
        for taxi in candidates.values():
            if surplus[taxi["zone_id"]] <= 0 or taxi["zone_id"] == target_zone:
                continue
            cost = _movement_cost(taxi, destination, block_size_m, cost_provider)
            if cost is not None:
                reachable.append((cost, taxi["taxi_id"], taxi))
        if not reachable:
            break
        distance, _, taxi = min(reachable)
        source_zone = taxi["zone_id"]
        commands.append({"type": "reposition", "taxi_id": taxi["taxi_id"], "destination": destination})
        decisions.append({
            "type": "reposition",
            "taxi_id": taxi["taxi_id"],
            "source_zone_id": source_zone,
            "target_zone_id": target_zone,
            "destination": destination,
            "forecast_demand": demands[target_zone],
            "target_deficit_before": deficit[target_zone],
            "reposition_distance_m": distance,
        })
        surplus[source_zone] -= 1
        deficit[target_zone] -= 1
        del candidates[taxi["taxi_id"]]
    return commands, decisions


def _add_flow_edge(graph, source, target, capacity, cost):
    forward = {"to": target, "reverse": len(graph[target]), "capacity": capacity, "cost": cost}
    reverse = {"to": source, "reverse": len(graph[source]), "capacity": 0, "cost": -cost}
    graph[source].append(forward)
    graph[target].append(reverse)
    return len(graph[source]) - 1


def _minimum_cost_flow(graph, source, sink, maximum_flow):
    flow = 0
    total_cost = 0.0
    node_count = len(graph)
    tolerance = 1e-12
    while flow < maximum_flow:
        distance = [math.inf] * node_count
        previous = [None] * node_count
        distance[source] = 0.0
        for _ in range(node_count - 1):
            changed = False
            for node in range(node_count):
                if not math.isfinite(distance[node]):
                    continue
                for edge_index, edge in enumerate(graph[node]):
                    if edge["capacity"] <= 0:
                        continue
                    candidate = distance[node] + edge["cost"]
                    if candidate < distance[edge["to"]] - tolerance:
                        distance[edge["to"]] = candidate
                        previous[edge["to"]] = (node, edge_index)
                        changed = True
            if not changed:
                break
        if previous[sink] is None:
            break
        amount = maximum_flow - flow
        node = sink
        while node != source:
            parent, edge_index = previous[node]
            amount = min(amount, graph[parent][edge_index]["capacity"])
            node = parent
        node = sink
        while node != source:
            parent, edge_index = previous[node]
            edge = graph[parent][edge_index]
            edge["capacity"] -= amount
            graph[node][edge["reverse"]]["capacity"] += amount
            node = parent
        flow += amount
        total_cost += amount * distance[sink]
    return flow, total_cost


def _reposition_min_cost_flow(
    taxis, available_ids, demands, block_size_m, cost_provider
):
    available, by_zone, surplus, deficit = _reposition_inputs(
        taxis, available_ids, demands
    )
    supply_zones = [zone for zone in ZONES if surplus[zone] > 0]
    target_zones = [zone for zone in ZONES if deficit[zone] > 0]
    maximum_flow = min(sum(surplus.values()), sum(deficit.values()))
    if not maximum_flow:
        return [], []

    source = 0
    next_node = 1
    supply_nodes = {}
    for zone in supply_zones:
        supply_nodes[zone] = next_node
        next_node += 1
    taxi_nodes = {}
    candidate_taxis = sorted(
        (
            taxi
            for zone in supply_zones
            for taxi in by_zone[zone]
        ),
        key=lambda taxi: taxi["taxi_id"],
    )
    for taxi in candidate_taxis:
        taxi_nodes[taxi["taxi_id"]] = next_node
        next_node += 1
    target_nodes = {}
    for zone in target_zones:
        target_nodes[zone] = next_node
        next_node += 1
    sink = next_node
    graph = [[] for _ in range(sink + 1)]

    for zone in supply_zones:
        _add_flow_edge(graph, source, supply_nodes[zone], surplus[zone], 0.0)
    for taxi in candidate_taxis:
        _add_flow_edge(
            graph,
            supply_nodes[taxi["zone_id"]],
            taxi_nodes[taxi["taxi_id"]],
            1,
            0.0,
        )
    assignment_edges = []
    for taxi in candidate_taxis:
        taxi_node = taxi_nodes[taxi["taxi_id"]]
        for zone in target_zones:
            destination = _zone_anchor(zone)
            cost = _movement_cost(taxi, destination, block_size_m, cost_provider)
            if cost is None:
                continue
            edge_index = _add_flow_edge(
                graph, taxi_node, target_nodes[zone], 1, cost
            )
            assignment_edges.append(
                (taxi, zone, taxi_node, edge_index, cost)
            )
    for zone in target_zones:
        _add_flow_edge(graph, target_nodes[zone], sink, deficit[zone], 0.0)

    _minimum_cost_flow(graph, source, sink, maximum_flow)
    selected = [
        (taxi, zone, cost)
        for taxi, zone, node, edge_index, cost in assignment_edges
        if graph[node][edge_index]["capacity"] == 0
    ]
    selected.sort(key=lambda item: (item[1], item[0]["taxi_id"]))

    commands = []
    decisions = []
    remaining_deficit = dict(deficit)
    for taxi, target_zone, distance in selected:
        destination = _zone_anchor(target_zone)
        commands.append(
            {
                "type": "reposition",
                "taxi_id": taxi["taxi_id"],
                "destination": destination,
            }
        )
        decisions.append(
            {
                "type": "reposition",
                "taxi_id": taxi["taxi_id"],
                "source_zone_id": taxi["zone_id"],
                "target_zone_id": target_zone,
                "destination": destination,
                "forecast_demand": demands[target_zone],
                "target_deficit_before": remaining_deficit[target_zone],
                "reposition_distance_m": distance,
            }
        )
        remaining_deficit[target_zone] -= 1
    return commands, decisions


def _policy_name(dispatch_strategy, reposition_strategy):
    if dispatch_strategy == "nearest-idle":
        if reposition_strategy == "none":
            return "nearest-idle"
        if reposition_strategy == "forecast-surplus-greedy":
            return "nearest-idle+forecast-surplus-reposition"
        if reposition_strategy == "forecast-surplus-min-cost-flow":
            return "nearest-idle+forecast-min-cost-flow-reposition"
        return "nearest-idle+forecast-mpc-weighted-min-cost-flow-reposition"
    if reposition_strategy == "none":
        return "global-min-cost"
    if reposition_strategy == "forecast-surplus-greedy":
        return "global-min-cost+forecast-surplus-reposition"
    if reposition_strategy == "forecast-surplus-min-cost-flow":
        return "global-min-cost+forecast-min-cost-flow-reposition"
    return "global-min-cost+forecast-mpc-weighted-min-cost-flow-reposition"


def build_plan(
    observation,
    *,
    block_size_m,
    forecasts=None,
    dispatch_strategy=None,
    reposition_strategy=None,
    cost_provider=None,
):
    """Return deterministic commands and auditable reasons without mutating inputs.

    Dispatch always uses released calls only. Forecast repositioning requires a
    complete nine-zone Module 3 forecast set.
    """
    now, taxis, passengers = _validate_observation(observation, block_size_m)
    if cost_provider is not None and not callable(cost_provider):
        raise ValueError("cost_provider: expected a callable or None")
    if dispatch_strategy is None:
        dispatch_strategy = "nearest-idle"
    if dispatch_strategy not in DISPATCH_STRATEGIES:
        raise ValueError(
            f"dispatch_strategy: expected one of {', '.join(DISPATCH_STRATEGIES)}"
        )
    if reposition_strategy is None:
        reposition_strategy = (
            "forecast-surplus-greedy" if forecasts is not None else "none"
        )
    if reposition_strategy not in REPOSITION_STRATEGIES:
        raise ValueError(
            "reposition_strategy: expected one of "
            + ", ".join(REPOSITION_STRATEGIES)
        )
    if forecasts is None and reposition_strategy != "none":
        raise ValueError(
            "forecasts: required for the selected reposition strategy"
        )

    dispatch = (
        _dispatch_nearest
        if dispatch_strategy == "nearest-idle"
        else _dispatch_global_min_cost
    )
    commands, decisions, available_ids = dispatch(
        now, taxis, passengers, block_size_m, cost_provider
    )
    demands = None
    horizon_demands = None
    if forecasts is not None:
        _, demands, horizon_demands = _validate_forecasts(forecasts, now)
    if reposition_strategy == "forecast-surplus-greedy":
        reposition_commands, reposition_decisions = _reposition_greedy(
            taxis, available_ids, demands, block_size_m, cost_provider
        )
        commands.extend(reposition_commands)
        decisions.extend(reposition_decisions)
    elif reposition_strategy == "forecast-surplus-min-cost-flow":
        reposition_commands, reposition_decisions = _reposition_min_cost_flow(
            taxis, available_ids, demands, block_size_m, cost_provider
        )
        commands.extend(reposition_commands)
        decisions.extend(reposition_decisions)
    elif reposition_strategy == "forecast-mpc-weighted-min-cost-flow":
        planning_demands = _mpc_weighted_demands(horizon_demands)
        reposition_commands, reposition_decisions = _reposition_min_cost_flow(
            taxis, available_ids, planning_demands, block_size_m, cost_provider
        )
        commands.extend(reposition_commands)
        decisions.extend(reposition_decisions)
    policy = _policy_name(dispatch_strategy, reposition_strategy)
    legacy_policy = policy in (
        "nearest-idle",
        "nearest-idle+forecast-surplus-reposition",
    )
    return {
        "schema_version": "module4-plan-0.1" if legacy_policy else "module4-plan-0.2",
        "policy": policy,
        "time_seconds": now,
        "commands": commands,
        "decisions": decisions,
    }
