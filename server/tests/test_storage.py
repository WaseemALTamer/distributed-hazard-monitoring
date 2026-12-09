"""Tests for WP7 storage (server/HttpServer/storage.py)."""

from server.HttpServer.event_bus import EventBus
from server.HttpServer.storage import ReadingStore


def reading(mac="02:00:00:00:00:01", room="A", ts=1000.0, **values):
    base = {"mac": mac, "room": room, "ts": ts, "status": 2,
            "temperature": 21.0, "humidity": 40.0, "carbon_dioxide": 600.0,
            "natural_gas": 1.0, "carbon_monoxide": 1.0, "smoke": 1.0}
    base.update(values)
    return base


def test_every_reading_is_recorded_from_the_bus():
    bus = EventBus()
    store = ReadingStore(":memory:", bus=bus)
    for ts in (1000, 1010, 1020):
        bus.publish("reading.updated", reading(ts=ts))
    rows = store.history("A")
    assert [row["ts"] for row in rows] == [1000, 1010, 1020]
    assert rows[0]["carbon_dioxide"] == 600.0


def test_history_filters_by_room_and_time():
    store = ReadingStore(":memory:")
    store.add_reading(reading(room="A", ts=1000))
    store.add_reading(reading(room="A", ts=2000))
    store.add_reading(reading(room="B", ts=1500))
    assert len(store.history("A")) == 2
    assert [r["ts"] for r in store.history("A", 1500, 2500)] == [2000]
    assert store.history("C") == []


def test_history_is_oldest_first_and_limited_to_newest_rows():
    store = ReadingStore(":memory:")
    for ts in range(10):
        store.add_reading(reading(ts=ts))
    rows = store.history("A", limit=3)
    assert [r["ts"] for r in rows] == [7, 8, 9]


def test_hazard_changes_are_recorded():
    bus = EventBus()
    store = ReadingStore(":memory:", bus=bus, clock=lambda: 5000.0)
    bus.publish("hazard.changed", {"room": "B", "old_level": "SAFE", "new_level": "DANGER",
                                   "reason": "smoke and CO2 above threshold"})
    events = store.hazard_events("B")
    assert events == [{"ts": 5000.0, "room": "B", "old_level": "SAFE",
                       "new_level": "DANGER", "reason": "smoke and CO2 above threshold"}]


def test_retention_deletes_old_readings():
    now = [100 * 86400.0]
    store = ReadingStore(":memory:", clock=lambda: now[0])
    store.add_reading(reading(ts=1))          # stored at day 100
    now[0] = 200 * 86400.0
    store.add_reading(reading(ts=2))          # stored at day 200
    assert store.prune(retention_days=30) == 1
    assert [r["ts"] for r in store.history("A")] == [2]


def test_csv_export_has_header_and_rows():
    store = ReadingStore(":memory:")
    store.add_reading(reading(room="A", ts=1000))
    lines = store.export_csv().strip().splitlines()
    assert lines[0].startswith("ts,received_at,mac,room,status,temperature")
    assert len(lines) == 2


def test_close_unsubscribes_from_the_bus():
    bus = EventBus()
    store = ReadingStore(":memory:", bus=bus)
    store.close()
    bus.publish("reading.updated", reading())   # must not raise on a closed database
