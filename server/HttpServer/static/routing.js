// routing.js - WP4 evacuation routing (Dijkstra) for the dashboard.
//
// findRoute(blueprint, levels, startRoom) returns the cheapest safe path
// from startRoom to the nearest exit as {path: [...], cost: number},
// or null if no safe route exists.
//
// Same rules as server/HttpServer/routing.py (WP0 routing contract):
//   - DANGER rooms are removed from the graph (never walked through).
//     The start room is the exception: you are already in it and must leave.
//   - Entering a WARNING room adds WARNING_PENALTY (50) to the cost.
//   - A room with no level yet (no sensor, or UNKNOWN) counts as SAFE.
//   - If the start room is an exit, the route is just [startRoom], cost 0.
//   - Ties are broken by room ID in alphabetical order, so Python and
//     JavaScript always pick the same route.

// Extra cost for walking into a WARNING room (agreed in WP0)
const WARNING_PENALTY = 50;

function buildNeighbours(blueprint) {
    // Empty adjacency list for every room in the blueprint
    const neighbours = {};
    for (const roomId of Object.keys(blueprint.rooms || {})) {
        neighbours[roomId] = [];
    }
    // Each connection is [roomA, roomB, distance]
    for (const [roomA, roomB, distance] of blueprint.connections || []) {
        // Corridors work both ways, so add the link in both directions
        (neighbours[roomA] = neighbours[roomA] || []).push([roomB, distance]);
        (neighbours[roomB] = neighbours[roomB] || []).push([roomA, distance]);
    }
    // Sort each list by room ID (then distance), same order as Python
    for (const roomId of Object.keys(neighbours)) {
        neighbours[roomId].sort((p, q) =>
            p[0] < q[0] ? -1 : p[0] > q[0] ? 1 : p[1] - q[1]
        );
    }
    // Give back {room: [[neighbour, distance], ...]}
    return neighbours;
}

function findRoute(blueprint, levels, startRoom) {
    // All rooms from the blueprint (empty object if missing)
    const rooms = blueprint.rooms || {};
    // No levels given: treat every room as SAFE
    levels = levels || {};
    // Unknown starting room: we cannot route from it
    if (!(startRoom in rooms)) {
        return null;
    }

    // Turn the connection list into "who is next to whom"
    const neighbours = buildNeighbours(blueprint);
    // Best known cost to reach each room (start costs 0)
    const bestCost = { [startRoom]: 0 };
    // The room we came from to reach each room (to rebuild the path)
    const cameFrom = {};
    // Rooms whose cheapest cost is final
    const finished = new Set();

    while (true) {
        // Pick the unfinished room with the lowest cost; ties go to the
        // alphabetically first room ID (sorted keeps it predictable)
        let current = null;
        for (const roomId of Object.keys(bestCost).sort()) {
            if (finished.has(roomId)) {
                continue;
            }
            if (current === null || bestCost[roomId] < bestCost[current]) {
                current = roomId;
            }
        }

        // Nothing left to explore: every way out is blocked
        if (current === null) {
            return null;
        }

        // First exit we finalise is the nearest safe exit
        if (rooms[current].exit === true) {
            // Walk backwards from the exit to the start to rebuild the path
            const path = [current];
            while (path[path.length - 1] !== startRoom) {
                path.push(cameFrom[path[path.length - 1]]);
            }
            // Reverse so the path reads start -> exit
            path.reverse();
            return { path: path, cost: bestCost[current] };
        }

        // This room's cost can no longer improve
        finished.add(current);

        // Look at every room next to the current one
        for (const [neighbour, distance] of neighbours[current] || []) {
            // Already finalised: skip
            if (finished.has(neighbour)) {
                continue;
            }
            // Ignore connections to rooms missing from the blueprint
            if (!(neighbour in rooms)) {
                continue;
            }
            // Hazard level of the neighbour (no level yet counts as SAFE)
            const level = levels[neighbour] || "SAFE";
            // DANGER rooms are off the map
            if (level === "DANGER") {
                continue;
            }
            // Cost to walk there: distance, plus the penalty if WARNING
            const step = distance + (level === "WARNING" ? WARNING_PENALTY : 0);
            const newCost = bestCost[current] + step;
            // Keep it only if it beats what we had (strictly cheaper)
            if (!(neighbour in bestCost) || newCost < bestCost[neighbour]) {
                bestCost[neighbour] = newCost;
                cameFrom[neighbour] = current;
            }
        }
    }
}

// In Node.js (for the tests) export the function; in the browser
// findRoute is simply a global that app.js can call
if (typeof module !== "undefined" && module.exports) {
    module.exports = { findRoute, WARNING_PENALTY };
}
