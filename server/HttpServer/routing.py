"""
Evacuation routing for the DHM hub.

The building blueprint is an undirected weighted graph: rooms are nodes,
connections are edges and rooms marked "exit" are targets. Dijkstra's
algorithm (Dijkstra, 1959) finds the cheapest route from a starting room to
any exit, using the current hazard level of each room:

    DANGER   -> the room cannot be entered (the start room is the exception:
                you are already in it and need to get out)
    WARNING  -> entering the room adds WARNING_PENALTY (50) to the cost, so the
                route avoids it whenever any safe way out exists (WP0 rule)
    SAFE / UNKNOWN -> normal edge weight

This file only uses the standard library so it can be unit tested without
the web server.
"""

from __future__ import annotations

import heapq


SAFE = "SAFE"
WARNING = "WARNING"
DANGER = "DANGER"
UNKNOWN = "UNKNOWN"

# Extra cost for walking into a WARNING room (WP0: +50, not a multiplier,
# so even a short WARNING room loses to a longer safe route)
WARNING_PENALTY = 50.0


# DeviceStatus codes from the protocol (see protocol/protocol.py)
_STATUS_NORMAL = {2}
_STATUS_WARNING = {11, 14, 16}  # METHANE_DETECTED, SMOKE_DETECTED, WARNING
_STATUS_DANGER = {12, 15, 17}   # METHANE_LEVEL_HIGH, SMOKE_LEVEL_HIGH, DANGER

_LEVEL_RANK = {UNKNOWN: 0, SAFE: 1, WARNING: 2, DANGER: 3}


def normalise_mac(mac: str) -> str:
    """'aa:bb:cc:dd:ee:01' and 'AABBCCDDEE01' both become 'AABBCCDDEE01'."""
    return "".join(ch for ch in str(mac) if ch.isalnum()).upper()


def status_to_level(status) -> str:
    """Map a node's DeviceStatus code to a room hazard level."""
    try:
        status = int(status)
    except (TypeError, ValueError):
        return UNKNOWN

    if status in _STATUS_DANGER:
        return DANGER
    if status in _STATUS_WARNING:
        return WARNING
    if status in _STATUS_NORMAL:
        return SAFE
    return UNKNOWN


def compute_room_levels(blueprint: dict, readings) -> dict[str, str]:
    """
    Work out each room's level from the latest reading of every node.

    A room with several nodes takes the worst level reported. Rooms with no
    reporting node are left out (the dashboard shows them as UNKNOWN).
    """
    device_rooms = {
        normalise_mac(mac): room
        for mac, room in (blueprint.get("devices") or {}).items()
    }
    rooms = blueprint.get("rooms") or {}

    levels: dict[str, str] = {}

    for reading in readings:
        room = device_rooms.get(normalise_mac(reading.get("mac_address", "")))
        if room is None or room not in rooms:
            continue

        level = status_to_level(reading.get("status"))
        if _LEVEL_RANK[level] > _LEVEL_RANK[levels.get(room, UNKNOWN)]:
            levels[room] = level

    return levels


def build_graph(blueprint: dict) -> dict[str, list[tuple[str, float]]]:
    """Adjacency list {room: [(neighbour, weight), ...]} from the blueprint."""
    rooms = blueprint.get("rooms") or {}
    graph: dict[str, list[tuple[str, float]]] = {room: [] for room in rooms}

    for connection in blueprint.get("connections") or []:
        if not isinstance(connection, (list, tuple)) or len(connection) < 2:
            continue

        start, end = connection[0], connection[1]
        weight = connection[2] if len(connection) > 2 else 1

        if start not in graph or end not in graph:
            continue

        try:
            weight = float(weight)
        except (TypeError, ValueError):
            continue

        if weight < 0:
            raise ValueError(
                f"Connection {start}-{end} has a negative weight; "
                "Dijkstra's algorithm needs weights >= 0"
            )

        graph[start].append((end, weight))
        graph[end].append((start, weight))

    return graph


def find_route(blueprint: dict, start: str, levels: dict[str, str] | None = None) -> dict:
    """
    Find the cheapest safe route from `start` to any exit.

    Returns a dict:
        found      True if a route exists
        path       list of room ids from start to the exit ([] if not found)
        exit       the exit room reached (None if not found)
        cost       total route cost (None if not found)
        warnings   rooms on the route that are at WARNING level
        reason     short explanation when no route is found
    """
    levels = levels or {}
    rooms = blueprint.get("rooms") or {}

    if start not in rooms:
        return _no_route(f"Unknown room '{start}'")

    exits = {
        room_id for room_id, room in rooms.items()
        if isinstance(room, dict) and room.get("exit") is True
    }

    if not exits:
        return _no_route("The building map has no exits")

    usable_exits = {e for e in exits if levels.get(e) != DANGER}

    if not usable_exits:
        return _no_route("Every exit is in DANGER")

    graph = build_graph(blueprint)

    distances = {start: 0.0}
    previous: dict[str, str] = {}
    visited: set[str] = set()
    queue = [(0.0, start)]

    while queue:
        distance, room = heapq.heappop(queue)

        if room in visited:
            continue
        visited.add(room)

        if room in usable_exits:
            path = [room]
            while path[-1] != start:
                path.append(previous[path[-1]])
            path.reverse()

            return {
                "found": True,
                "path": path,
                "exit": room,
                "cost": round(distance, 3),
                "warnings": [r for r in path if levels.get(r) == WARNING],
                "reason": None,
            }

        for neighbour, weight in graph.get(room, []):
            level = levels.get(neighbour)

            if level == DANGER:
                continue  # never walk into a dangerous room

            cost = weight + (WARNING_PENALTY if level == WARNING else 0.0)
            new_distance = distance + cost

            if new_distance < distances.get(neighbour, float("inf")):
                distances[neighbour] = new_distance
                previous[neighbour] = room
                heapq.heappush(queue, (new_distance, neighbour))

    return _no_route("No exit can be reached without passing through a DANGER room")


def _no_route(reason: str) -> dict:
    return {
        "found": False,
        "path": [],
        "exit": None,
        "cost": None,
        "warnings": [],
        "reason": reason,
    }
