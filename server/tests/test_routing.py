"""
Unit tests for Dijkstra evacuation routing (server/HttpServer/routing.py).

Run from the repository root with either:
    python -m unittest server.tests.test_routing -v
    python -m pytest server/tests/test_routing.py
"""

import json
import unittest
from pathlib import Path

from server.HttpServer.routing import (
    DANGER,
    SAFE,
    WARNING,
    WARNING_PENALTY,
    UNKNOWN,
    build_graph,
    compute_room_levels,
    find_route,
    normalise_mac,
    status_to_level,
)


# A small known graph:
#
#   A --1-- B --1-- EXIT1
#   |
#   4
#   |
#   C ------4------ EXIT2
#
SMALL = {
    "rooms": {
        "A": {"name": "A"},
        "B": {"name": "B"},
        "C": {"name": "C"},
        "EXIT1": {"name": "Exit 1", "exit": True},
        "EXIT2": {"name": "Exit 2", "exit": True},
    },
    "connections": [
        ["A", "B", 1],
        ["B", "EXIT1", 1],
        ["A", "C", 4],
        ["C", "EXIT2", 4],
    ],
    "devices": {},
}


class TestFindRoute(unittest.TestCase):

    def test_shortest_route_when_all_safe(self):
        route = find_route(SMALL, "A")
        self.assertTrue(route["found"])
        self.assertEqual(route["path"], ["A", "B", "EXIT1"])
        self.assertEqual(route["exit"], "EXIT1")
        self.assertEqual(route["cost"], 2)

    def test_route_avoids_danger_room(self):
        route = find_route(SMALL, "A", {"B": DANGER})
        self.assertTrue(route["found"])
        self.assertEqual(route["path"], ["A", "C", "EXIT2"])
        self.assertEqual(route["cost"], 8)
        self.assertNotIn("B", route["path"])

    def test_danger_exit_is_not_used(self):
        route = find_route(SMALL, "A", {"EXIT1": DANGER})
        self.assertEqual(route["path"], ["A", "C", "EXIT2"])

    def test_no_safe_route(self):
        route = find_route(SMALL, "A", {"B": DANGER, "C": DANGER})
        self.assertFalse(route["found"])
        self.assertEqual(route["path"], [])
        self.assertIsNone(route["exit"])
        self.assertIn("DANGER", route["reason"])

    def test_every_exit_in_danger(self):
        route = find_route(SMALL, "A", {"EXIT1": DANGER, "EXIT2": DANGER})
        self.assertFalse(route["found"])
        self.assertEqual(route["reason"], "Every exit is in DANGER")

    def test_start_room_in_danger_can_still_leave(self):
        route = find_route(SMALL, "A", {"A": DANGER})
        self.assertTrue(route["found"])
        self.assertEqual(route["path"], ["A", "B", "EXIT1"])

    def test_warning_penalty_is_50(self):
        # WP0 contract: entering a WARNING room adds +50
        self.assertEqual(WARNING_PENALTY, 50)

    def test_warning_room_is_used_only_when_no_safe_route(self):
        # C is DANGER, so the only way out is through WARNING room B: 1 + 50 + 1 = 52
        route = find_route(SMALL, "A", {"B": WARNING, "C": DANGER})
        self.assertEqual(route["path"], ["A", "B", "EXIT1"])
        self.assertEqual(route["cost"], 1 + WARNING_PENALTY + 1)
        self.assertEqual(route["warnings"], ["B"])

    def test_short_warning_room_is_avoided_when_a_safe_route_exists(self):
        # Safe: A-B-EXIT1 = 2 beats 8. With B at WARNING: 1 + 50 + 1 = 52 > 8,
        # so the longer safe route is chosen (with x3 it was 4 < 8 and went through B)
        self.assertEqual(find_route(SMALL, "A")["exit"], "EXIT1")
        route = find_route(SMALL, "A", {"B": WARNING})
        self.assertEqual(route["path"], ["A", "C", "EXIT2"])
        self.assertEqual(route["warnings"], [])

    def test_start_at_exit(self):
        route = find_route(SMALL, "EXIT1")
        self.assertEqual(route["path"], ["EXIT1"])
        self.assertEqual(route["cost"], 0)

    def test_unknown_start_room(self):
        route = find_route(SMALL, "Z")
        self.assertFalse(route["found"])

    def test_no_exits(self):
        blueprint = {"rooms": {"A": {}, "B": {}}, "connections": [["A", "B", 1]]}
        route = find_route(blueprint, "A")
        self.assertFalse(route["found"])
        self.assertEqual(route["reason"], "The building map has no exits")

    def test_disconnected_room(self):
        blueprint = json.loads(json.dumps(SMALL))
        blueprint["rooms"]["D"] = {"name": "Island"}
        route = find_route(blueprint, "D")
        self.assertFalse(route["found"])

    def test_negative_weight_rejected(self):
        blueprint = json.loads(json.dumps(SMALL))
        blueprint["connections"].append(["A", "EXIT2", -1])
        with self.assertRaises(ValueError):
            build_graph(blueprint)

    def test_connections_are_two_way(self):
        graph = build_graph(SMALL)
        self.assertIn(("A", 1.0), graph["B"])
        self.assertIn(("B", 1.0), graph["A"])

    def test_connection_to_missing_room_ignored(self):
        blueprint = json.loads(json.dumps(SMALL))
        blueprint["connections"].append(["A", "NOWHERE", 1])
        self.assertTrue(find_route(blueprint, "A")["found"])


class TestRoomLevels(unittest.TestCase):

    def test_status_to_level(self):
        self.assertEqual(status_to_level(2), SAFE)
        self.assertEqual(status_to_level(16), WARNING)
        self.assertEqual(status_to_level(17), DANGER)
        self.assertEqual(status_to_level(15), DANGER)
        self.assertEqual(status_to_level(3), UNKNOWN)   # NETWORK_ERROR
        self.assertEqual(status_to_level(None), UNKNOWN)

    def test_normalise_mac(self):
        self.assertEqual(normalise_mac("aa:bb:cc:dd:ee:01"), "AABBCCDDEE01")
        self.assertEqual(normalise_mac("AABBCCDDEE01"), "AABBCCDDEE01")

    def test_levels_from_readings_use_worst_node_in_room(self):
        blueprint = {
            "rooms": {"A": {}, "B": {}},
            "devices": {
                "02:00:00:00:00:01": "A",
                "02:00:00:00:00:02": "A",
                "02:00:00:00:00:03": "B",
            },
        }
        readings = [
            {"mac_address": "020000000001", "status": 2},
            {"mac_address": "020000000002", "status": 17},
            {"mac_address": "020000000003", "status": 2},
            {"mac_address": "FFFFFFFFFFFF", "status": 17},  # not in blueprint
        ]
        self.assertEqual(
            compute_room_levels(blueprint, readings),
            {"A": DANGER, "B": SAFE},
        )


class TestDemoBlueprint(unittest.TestCase):
    """The scenario planned for the demonstration, on config/blueprint.json."""

    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[2] / "config" / "blueprint.json"
        cls.blueprint = json.loads(path.read_text(encoding="utf-8"))

    def test_lab1_normally_uses_main_exit(self):
        route = find_route(self.blueprint, "A")
        self.assertEqual(route["path"], ["A", "B", "EXIT1"])

    def test_corridor_danger_reroutes_to_fire_exit(self):
        route = find_route(self.blueprint, "A", {"B": DANGER})
        self.assertEqual(route["path"], ["A", "C", "E", "G", "EXIT2"])

    def test_every_room_can_reach_an_exit_when_safe(self):
        for room in self.blueprint["rooms"]:
            with self.subTest(room=room):
                self.assertTrue(find_route(self.blueprint, room)["found"])


if __name__ == "__main__":
    unittest.main()
