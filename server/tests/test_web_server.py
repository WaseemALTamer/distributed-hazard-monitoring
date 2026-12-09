
import socket

from fastapi.testclient import TestClient
from generated.protocol import Message, Information, ContentType
from server.HttpServer import web_server

from server.HttpServer.storage import ReadingStore

app = web_server.app
client = TestClient(app)


def seeded_store():
    """The same three sample readings the endpoint used to hard-code, now stored in SQLite (WP7)."""
    store = ReadingStore(":memory:")
    store.add_reading({"mac": "02:00:00:00:00:01", "room": "A", "ts": 1000, "temperature": 21.5, "humidity": 40.0})
    store.add_reading({"mac": "02:00:00:00:00:01", "room": "A", "ts": 2000, "temperature": 22.0, "humidity": 42.0})
    store.add_reading({"mac": "02:00:00:00:00:02", "room": "B", "ts": 1500, "temperature": 23.0, "humidity": 45.0})
    return store


def test_get_nodes(monkeypatch):
    sample_readings = {
        "AA:BB:CC:DD:EE:01": {
            "device_name": "NODE-1",
            "mac": "AA:BB:CC:DD:EE:01",
            "temperature": 25.5,
            "humidity": 60.0
        }
    }

    monkeypatch.setattr(web_server, "latest_readings", sample_readings)

    response = client.get("/api/nodes")
    assert response.status_code == 200

    data = response.json()
    assert isinstance(data, list)
    assert len(data) == 1
    assert data[0]["device_name"] == "NODE-1"
    assert data[0]["mac"] == "AA:BB:CC:DD:EE:01"
    assert data[0]["temperature"] == 25.5
    assert data[0]["humidity"] == 60.0


def test_get_blueprint():
    response = client.get("/api/blueprint")
    assert response.status_code == 200

    data = response.json()
    assert "rooms" in data
    assert "connections" in data
    assert "devices" in data

    assert "A" in data["rooms"]
    assert "B" in data["rooms"]
    assert "EXIT1" in data["rooms"]
    assert data["rooms"]["EXIT1"]["exit"] is True


def test_get_history(monkeypatch):
    monkeypatch.setattr(web_server, "store", seeded_store())
    response = client.get("/api/history?room=A")
    assert response.status_code == 200

    data = response.json()
    assert len(data) == 2
    assert all(reading["room"] == "A" for reading in data)


def test_get_history_time_range(monkeypatch):
    monkeypatch.setattr(web_server, "store", seeded_store())
    response = client.get("/api/history?room=A&from=1500&to=2500")
    assert response.status_code == 200

    data = response.json()
    assert len(data) == 1
    assert data[0]["room"] == "A"
    assert data[0]["ts"] == 2000


def test_websocket_connection(monkeypatch):
    monkeypatch.setattr(web_server, "latest_readings", {})

    with client.websocket_connect("/ws") as websocket:
        data = websocket.receive_json()

        assert data["type"] == "snapshot"
        assert "blueprint" in data
        assert data["nodes"] == []
        assert "levels" in data

        websocket.send_text("ping")
        response = websocket.receive_json()
        assert response["type"] == "pong"


def test_websocket_broadcast(monkeypatch):
    monkeypatch.setattr(web_server, "latest_readings", {})
    monkeypatch.setenv("UDP_PORT", "0")

    with TestClient(app) as test_client:
        with test_client.websocket_connect("/ws") as ws1:
            with test_client.websocket_connect("/ws") as ws2:
                snapshot1 = ws1.receive_json()
                snapshot2 = ws2.receive_json()

                assert snapshot1["type"] == "snapshot"
                assert snapshot2["type"] == "snapshot"

                ws1.send_text("demo_reading")

                update1 = ws1.receive_json()
                update2 = ws2.receive_json()

                assert update1["type"] == "reading"
                assert update2["type"] == "reading"
                assert update1["room"] == "A"
                assert update2["room"] == "A"
                assert update1["temperature"] == 30
                assert update2["temperature"] == 30


def test_udp_to_websocket_integration(monkeypatch):
    monkeypatch.setattr(web_server, "latest_readings", {})
    monkeypatch.setenv("UDP_PORT", "0")

    with TestClient(app) as test_client:
        udp_transport = app.state.udp_transport
        udp_port = udp_transport.get_extra_info("sockname")[1]

        with test_client.websocket_connect("/ws") as websocket:
            snapshot = websocket.receive_json()
            assert snapshot["type"] == "snapshot"
            assert snapshot["nodes"] == []

            message = Message(
                device_name="INTEGRATION-TEST",
                mac_address=0xAABBCCDDEE03,
                content_type=ContentType.INFORMATION,
                content=Information(
                    temperature=31.5,
                    humidity=58.0,
                    status=2
                )
            )

            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.sendto(message.to_bytes(), ("127.0.0.1", udp_port))

            update = websocket.receive_json()
            assert update["type"] == "reading"
            assert update["device_name"] == "INTEGRATION-TEST"
            assert update["mac"] == "AA:BB:CC:DD:EE:03"
            assert update["temperature"] == 31.5
            assert update["humidity"] == 58.0

            response = test_client.get("/api/nodes")
            assert response.status_code == 200

            nodes = response.json()
            assert len(nodes) == 1
            assert nodes[0]["device_name"] == "INTEGRATION-TEST"
            assert nodes[0]["mac"] == "AA:BB:CC:DD:EE:03"
            assert nodes[0]["temperature"] == 31.5
            assert nodes[0]["humidity"] == 58.0


def test_replay_api(monkeypatch):
    monkeypatch.setattr(web_server, "store", seeded_store())
    response = client.post(
        "/api/replay",
        json={
            "room": "A",
            "from_time": 1500,
            "to_time": 2500
        }
    )

    assert response.status_code == 200

    data = response.json()
    assert data["type"] == "replay"
    assert data["room"] == "A"
    assert len(data["readings"]) == 1
    assert data["readings"][0]["ts"] == 2000
    assert data["readings"][0]["temperature"] == 22.0


# WP9 integration (3 Dec): a dangerous UDP packet must turn its room DANGER on the dashboard
def test_dangerous_packet_turns_room_danger_on_dashboard(monkeypatch):
    monkeypatch.setattr(web_server, "latest_readings", {})   # start with no stored readings
    monkeypatch.setenv("UDP_PORT", "0")                      # let the OS pick a free UDP port for the test

    with TestClient(app) as test_client:                      # "with" runs the lifespan, so registry + engine are created
        udp_port = app.state.udp_transport.get_extra_info("sockname")[1]   # the port the receiver actually got

        with test_client.websocket_connect("/ws") as websocket:
            snapshot = websocket.receive_json()
            assert snapshot["levels"]["A"] == "SAFE"          # real levels from the engine, every room starts SAFE
            assert snapshot["levels"]["EXIT1"] == "SAFE"

            message = Message(
                device_name="GAS-TEST",
                mac_address=0xAABBCCDDEE01,                   # this MAC is mapped to room A in config/blueprint.json
                content_type=ContentType.INFORMATION,
                content=Information(natrual_gas=20.0, status=2)   # natural gas 20 is above the DANGER threshold (15)
            )
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.sendto(message.to_bytes(), ("127.0.0.1", udp_port))

            assert websocket.receive_json()["type"] == "reading"   # first the raw reading arrives (as before)

            hazard = websocket.receive_json()                  # then the hazard engine's verdict
            assert hazard["type"] == "hazard"
            assert hazard["room"] == "A"
            assert hazard["level"] == "DANGER"
            assert "natural gas" in hazard["reason"]


def test_snapshot_lists_offline_nodes_with_last_seen(monkeypatch):
    """A dashboard opened after a node went silent must still show it offline, with when it was last heard."""
    class FakeRegistry:
        nodes = {"02:00:00:00:00:05": {"online": False, "last_seen": 1700000000.0},
                 "02:00:00:00:00:06": {"online": True, "last_seen": 1700000100.0}}

    monkeypatch.setattr(web_server, "registry", FakeRegistry())
    with client.websocket_connect("/ws") as websocket:
        snapshot = websocket.receive_json()
    assert snapshot["offline"] == {"02:00:00:00:00:05": 1700000000.0}
