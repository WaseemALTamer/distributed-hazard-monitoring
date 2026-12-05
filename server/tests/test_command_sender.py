"""Tests for hub -> node commands (server/HttpServer/command_sender.py)."""

import socket

from fastapi.testclient import TestClient

from generated.protocol import ContentType, Information, Message
from server.HttpServer import config, web_server
from server.HttpServer.command_sender import CommandSender, encode_set_status
from server.HttpServer.event_bus import EventBus
from server.HttpServer.hazard_engine import HazardEngine


class FakeTransport:
    def __init__(self):
        self.packets = []

    def sendto(self, data, addr):
        self.packets.append((data, addr))


def test_packet_decodes_as_set_device_status():
    packet = encode_set_status(config.DEVICE_STATUS_WARNING)
    assert len(packet) == 81                       # 80-byte header + 1-byte status
    message = Message().decode(packet)
    assert message.device_name == "HUB"
    assert message.content_type == ContentType.SET_DEVICE_STATUS
    assert message.content.status == 16


def test_command_is_sent_to_the_nodes_last_ip():
    bus, transport = EventBus(), FakeTransport()
    sender = CommandSender(bus, {"02:00:00:00:00:02": "192.168.4.7"}.get, transport, port=39394, own_addresses=set())
    bus.publish("command.send", {"mac": "02:00:00:00:00:02",
                                 "command": config.COMMAND_SET_DEVICE_STATUS, "value": 16})
    assert transport.packets[0][1] == ("192.168.4.7", 39394)
    assert sender.sent == [{"mac": "02:00:00:00:00:02", "ip": "192.168.4.7", "status": 16}]


def test_unknown_node_is_skipped_not_crashed():
    bus, transport = EventBus(), FakeTransport()
    sender = CommandSender(bus, lambda mac: None, transport)
    bus.publish("command.send", {"mac": "02:00:00:00:00:09",
                                 "command": config.COMMAND_SET_DEVICE_STATUS, "value": 16})
    assert transport.packets == []
    assert sender.skipped[0]["why"] == "no IP address known"


def test_commands_to_the_hubs_own_address_are_skipped():
    bus, transport = EventBus(), FakeTransport()
    sender = CommandSender(bus, lambda mac: "10.77.18.6", transport, own_addresses={"10.77.18.6"})
    bus.publish("command.send", {"mac": "02:00:00:00:00:02",
                                 "command": config.COMMAND_SET_DEVICE_STATUS, "value": 16})
    assert transport.packets == []
    assert sender.skipped[0]["why"] == "address is the hub itself"


def test_danger_in_one_room_warns_the_neighbouring_nodes():
    blueprint = {
        "rooms": {"A": {}, "B": {}, "C": {}},
        "connections": [["A", "B", 1], ["B", "C", 1]],
        "devices": {"02:00:00:00:00:01": "A", "02:00:00:00:00:02": "B", "02:00:00:00:00:03": "C"},
    }
    ips = {"02:00:00:00:00:01": "10.42.0.11", "02:00:00:00:00:02": "10.42.0.12", "02:00:00:00:00:03": "10.42.0.13"}
    bus, transport = EventBus(), FakeTransport()
    HazardEngine(bus=bus, blueprint=blueprint)
    CommandSender(bus, ips.get, transport, own_addresses=set())

    bus.publish("reading.updated", {"mac": "02:00:00:00:00:02", "room": "B", "status": 2,
                                    "natural_gas": 20.0})          # B goes DANGER

    sent = {addr[0]: Message().decode(data).content.status for data, addr in transport.packets}
    assert sent == {"10.42.0.11": 16, "10.42.0.13": 16}            # A and C told WARNING, B left alone


def test_hub_routes_around_danger_and_warns_neighbours(monkeypatch):
    """End to end: a dangerous packet changes the hazard level, the route and the neighbour nodes."""
    monkeypatch.setattr(web_server, "latest_readings", {})
    monkeypatch.setenv("UDP_PORT", "0")

    with TestClient(web_server.app) as client:
        port = web_server.app.state.udp_transport.get_extra_info("sockname")[1]

        before = client.get("/api/route?from=A").json()
        assert before["path"] == ["A", "B", "EXIT1"]

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as node:
            for mac in (0x020000000001, 0x020000000002):        # node in A reports normal, so the hub learns its IP
                status, gas = (2, 1.0) if mac == 0x020000000001 else (2, 20.0)
                node.sendto(Message(device_name="T", mac_address=mac, content_type=ContentType.INFORMATION,
                                    content=Information(status=status, natrual_gas=gas)).to_bytes(),
                            ("127.0.0.1", port))
            node.settimeout(2)

            import time
            deadline = time.time() + 2
            while time.time() < deadline and web_server.current_levels().get("B") != "DANGER":
                time.sleep(0.02)

        assert web_server.current_levels()["B"] == "DANGER"     # node 2 is in the North corridor (B)
        after = client.get("/api/route?from=A").json()
        assert after["found"] and "B" not in after["path"]
        assert after["path"][-1] == "EXIT2"                     # rerouted to the fire exit
        assert client.get("/api/history?room=B").json()[-1]["natural_gas"] == 20.0
