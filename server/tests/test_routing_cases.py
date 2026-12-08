# test_routing_cases.py - extra WP4 routing tests (Huzair), one test per case in routing_cases.json
# Run from the repo root: python -m pytest server/tests/test_routing_cases.py -v

# json reads the blueprint and the cases
import json
# pathlib builds file paths that work on Mac, Windows and the Pi
from pathlib import Path

# pytest runs the same test once per case
import pytest

# The function under test (Aarion's routing.py, with the +50 WARNING rule)
from server.HttpServer.routing import find_route

# Repo root is two folders up from this file (server/tests/ -> repo)
REPO_ROOT = Path(__file__).resolve().parents[2]
# The ten-location demo building used by the hub
DEMO_BLUEPRINT = json.loads((REPO_ROOT / "config" / "blueprint.json").read_text())
# The list of situations and their expected routes
CASES = json.loads((Path(__file__).parent / "routing_cases.json").read_text())["cases"]


# Run this test once for every case, named after the case
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_routing_case(case):
    # A case may bring its own small building; otherwise use the demo one
    blueprint = case.get("blueprint", DEMO_BLUEPRINT)
    # Ask for the route (note the argument order: blueprint, start, levels)
    result = find_route(blueprint, case["start"], case["levels"])
    # Only the keys listed in "expected" have to match (found, path, cost)
    for key, value in case["expected"].items():
        assert result[key] == value, f"{key}: got {result[key]!r}, expected {value!r}"


def test_levels_are_not_changed():
    # Routing must only read the hub's levels, never edit them
    levels = {"B": "DANGER"}
    find_route(DEMO_BLUEPRINT, "A", levels)
    assert levels == {"B": "DANGER"}
