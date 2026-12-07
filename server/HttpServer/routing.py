"""
routing.py - WP4 evacuation routing (Dijkstra) for the hub.

find_route(blueprint, levels, start_room) returns the cheapest safe path
from start_room to the nearest exit as {"path": [...], "cost": number},
or None if no safe route exists.

Rules (WP0 routing contract, same as static/routing.js):
  - DANGER rooms are removed from the graph (never walked through).
    The start room is the exception: you are already in it and must leave.
  - Entering a WARNING room adds WARNING_PENALTY (50) to the cost.
  - A room with no level yet (no sensor, or UNKNOWN) counts as SAFE.
  - If the start room is an exit, the route is just [start_room], cost 0.
  - Ties are broken by room ID in alphabetical order, so Python and
    JavaScript always pick the same route.
"""

# Extra cost for walking into a WARNING room (agreed in WP0)
WARNING_PENALTY = 50


def build_neighbours(blueprint):
    # Empty adjacency list for every room in the blueprint
    neighbours = {room_id: [] for room_id in blueprint.get("rooms", {})}
    # Each connection is [room_a, room_b, distance]
    for room_a, room_b, distance in blueprint.get("connections", []):
        # Corridors work both ways, so add the link in both directions
        neighbours.setdefault(room_a, []).append((room_b, distance))
        neighbours.setdefault(room_b, []).append((room_a, distance))
    # Sort each list by room ID so the search order is always the same
    for room_id in neighbours:
        neighbours[room_id].sort()
    # Give back {room: [(neighbour, distance), ...]}
    return neighbours


def find_route(blueprint, levels, start_room):
    # All rooms from the blueprint (empty dict if missing)
    rooms = blueprint.get("rooms", {})
    # Unknown starting room: we cannot route from it
    if start_room not in rooms:
        return None

    # Turn the connection list into "who is next to whom"
    neighbours = build_neighbours(blueprint)
    # Best known cost to reach each room (start costs 0)
    best_cost = {start_room: 0}
    # The room we came from to reach each room (to rebuild the path)
    came_from = {}
    # Rooms whose cheapest cost is final
    finished = set()

    while True:
        # Pick the unfinished room with the lowest cost; ties go to the
        # alphabetically first room ID (sorted keeps it predictable)
        current = None
        for room_id in sorted(best_cost):
            if room_id in finished:
                continue
            if current is None or best_cost[room_id] < best_cost[current]:
                current = room_id

        # Nothing left to explore: every way out is blocked
        if current is None:
            return None

        # First exit we finalise is the nearest safe exit
        if rooms[current].get("exit") is True:
            # Walk backwards from the exit to the start to rebuild the path
            path = [current]
            while path[-1] != start_room:
                path.append(came_from[path[-1]])
            # Reverse so the path reads start -> exit
            path.reverse()
            return {"path": path, "cost": best_cost[current]}

        # This room's cost can no longer improve
        finished.add(current)

        # Look at every room next to the current one
        for neighbour, distance in neighbours.get(current, []):
            # Already finalised: skip
            if neighbour in finished:
                continue
            # Ignore connections to rooms missing from the blueprint
            if neighbour not in rooms:
                continue
            # Hazard level of the neighbour (no level yet counts as SAFE)
            level = levels.get(neighbour, "SAFE")
            # DANGER rooms are off the map
            if level == "DANGER":
                continue
            # Cost to walk there: distance, plus the penalty if WARNING
            step = distance + (WARNING_PENALTY if level == "WARNING" else 0)
            new_cost = best_cost[current] + step
            # Keep it only if it beats what we had (strictly cheaper)
            if neighbour not in best_cost or new_cost < best_cost[neighbour]:
                best_cost[neighbour] = new_cost
                came_from[neighbour] = current
