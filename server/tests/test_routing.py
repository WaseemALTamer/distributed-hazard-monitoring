# test_routing.py - WP4 tests for routing.py (Dijkstra evacuation routes)
# Run from the repo root: python -m pytest server/tests/test_routing.py -v

# json reads the blueprint and the shared test cases
import json
# pathlib builds file paths that work on Mac, Windows and the Pi
from pathlib import Path

# pytest runs the tests and lets one test run once per case
import pytest

# The function under test
from server.HttpServer.routing import find_route, WARNING_PENALTY

# Repo root is two folders up from this file (server/tests/ -> repo)
REPO_ROOT = Path(__file__).resolve().parents[2]
# The real demo building used by the hub
DEMO_BLUEPRINT = json.loads((REPO_ROOT / "config" / "blueprint.json").read_text())
# Cases shared with test_routing.js, so Python and JS must agree
CASES = json.loads((Path(__file__).parent / "routing_cases.json").read_text())["cases"]


# Run this test once for every shared case, named after the case
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_routing_case(case):
    # A case may bring its own small building; otherwise use the demo one
    blueprint = case.get("blueprint", DEMO_BLUEPRINT)
    # Ask for the route and compare with the expected answer
    assert find_route(blueprint, case["levels"], case["start"]) == case["expected"]


def test_warning_penalty_is_50():
    # WP0 contract: WARNING rooms add +50
    assert WARNING_PENALTY == 50


def test_demo_blueprint_has_two_exits_and_valid_links():
    # The demo needs a second way out to show re-routing
    rooms = DEMO_BLUEPRINT["rooms"]
    exits = [room_id for room_id, room in rooms.items() if room.get("exit") is True]
    assert len(exits) >= 2
    # Every connection must join two real rooms with a positive distance
    for room_a, room_b, distance in DEMO_BLUEPRINT["connections"]:
        assert room_a in rooms and room_b in rooms
        assert distance > 0
    # Every device must be placed in a real room
    for mac, room_id in DEMO_BLUEPRINT["devices"].items():
        assert room_id in rooms, mac


def test_levels_are_not_changed():
    # Routing must only read the levels, never edit the hub's copy
    levels = {"B": "DANGER"}
    find_route(DEMO_BLUEPRINT, levels, "A")
    assert levels == {"B": "DANGER"}


def test_dashboard_loads_routing_js_before_app_js():
    # The web server and its test client (no "with", so the hub's UDP side does not start)
    from fastapi.testclient import TestClient
    from server.HttpServer.web_server import app
    client = TestClient(app)
    # The browser must be able to download routing.js
    assert client.get("/static/routing.js").status_code == 200
    # The dashboard page must load routing.js first, so findRoute exists when app.js runs
    page = client.get("/").text
    assert page.index("/static/routing.js") < page.index("/static/app.js")
