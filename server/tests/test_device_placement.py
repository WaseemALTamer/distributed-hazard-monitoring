"""Placing a node in a room while the hub runs (POST /api/devices)."""

import json
import shutil
import socket
import time

from fastapi.testclient import TestClient

from generated.protocol import ContentType, Information, Message
from server.HttpServer import config, web_server
from server.HttpServer.event_bus import EventBus
from server.HttpServer.hazard_engine import HazardEngine
from server.HttpServer.node_registry import NodeRegistry

UNPLACED = 0x020000000009          # simulator node 9: not in the blueprint


def copy_blueprint(tmp_path, monkeypatch):
    path = tmp_path / "blueprint.json"
    shutil.copy(config.BLUEPRINT_PATH, path)
    monkeypatch.setattr(config, "BLUEPRINT_PATH", path)
    return path


def send(port, mac, gas):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as node:
        node.sendto(Message(device_name="T", mac_address=mac, content_type=ContentType.INFORMATION,
                            content=Information(status=2, natrual_gas=gas)).to_bytes(),
                    ("127.0.0.1", port))


def wait_for(condition, seconds=2.0):
    deadline = time.time() + seconds
    while time.time() < deadline and not condition():
        time.sleep(0.02)
    return condition()


def test_blueprint_writer_keeps_the_hand_written_layout():
    text = config.BLUEPRINT_PATH.read_text(encoding="utf-8")
    assert web_server.format_blueprint(json.loads(text)) == text


def test_placing_a_node_saves_it_and_lets_it_raise_an_alarm(tmp_path, monkeypatch):
    path = copy_blueprint(tmp_path, monkeypatch)
    monkeypatch.setattr(web_server, "latest_readings", {})
    monkeypatch.setenv("UDP_PORT", "0")

    with TestClient(web_server.app) as client:
        port = web_server.app.state.udp_transport.get_extra_info("sockname")[1]

        send(port, UNPLACED, 20.0)                                  # dangerous, but not placed
        assert wait_for(lambda: "02:00:00:00:00:09" in web_server.registry.nodes)
        assert web_server.current_levels()["F"] == "SAFE"

        with client.websocket_connect("/ws") as ws:
            ws.receive_json()                                        # snapshot
            reply = client.post("/api/devices", json={"mac": "020000000009", "room": "F"})
            assert reply.json() == {"mac": "02:00:00:00:00:09", "room": "F"}
            update = ws.receive_json()
            assert update["type"] == "blueprint"
            assert update["blueprint"]["devices"]["02:00:00:00:00:09"] == "F"

        assert json.loads(path.read_text())["devices"]["02:00:00:00:00:09"] == "F"

        send(port, UNPLACED, 20.0)                                   # next reading counts for the Kitchen
        assert wait_for(lambda: web_server.current_levels()["F"] == "DANGER")


def test_bad_placements_are_refused(tmp_path, monkeypatch):
    path = copy_blueprint(tmp_path, monkeypatch)
    before = path.read_text()
    client = TestClient(web_server.app)
    assert client.post("/api/devices", json={"mac": "02:00:00:00:00:09", "room": "Z"}).status_code == 404
    assert client.post("/api/devices", json={"mac": "02:00:00:00:00:09", "room": "EXIT1"}).status_code == 400
    assert client.post("/api/devices", json={"mac": "not-a-mac", "room": "A"}).status_code == 400
    assert path.read_text() == before


def test_moving_a_node_out_clears_the_room_it_left():
    blueprint = {"rooms": {"A": {}, "B": {}}, "connections": [["A", "B", 1]],
                 "devices": {"02:00:00:00:00:01": "A"}}
    bus = EventBus()
    registry = NodeRegistry(bus=bus, blueprint=blueprint)
    engine = HazardEngine(bus=bus, blueprint=blueprint)

    bus.publish("packet.received", {"mac": "02:00:00:00:00:01", "status": 2, "natural_gas": 20.0})
    assert engine.room_levels["A"] == "DANGER"

    registry.assign_device("02:00:00:00:00:01", "B")
    engine.assign_device("02:00:00:00:00:01", "B")
    assert engine.room_levels["A"] == "SAFE"                         # no evidence left in A

    bus.publish("packet.received", {"mac": "02:00:00:00:00:01", "status": 2, "natural_gas": 20.0})
    assert engine.room_levels["B"] == "DANGER"
