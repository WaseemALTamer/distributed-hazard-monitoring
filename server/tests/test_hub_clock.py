# test_hub_clock.py - tests for hub_clock.py (the Pi has no RTC battery, so its
# clock can be behind after an offline boot; the first node packet corrects it)
# Run from the repo root: python -m pytest server/tests/test_hub_clock.py -v

# The clock class under test, and the module the hub uses
from server.HttpServer.hub_clock import HubClock, EARLIEST_VALID_TS
# A fresh bus for the storage test (not the hub's shared one)
from server.HttpServer.event_bus import EventBus
# WP7 storage, to check hazard events get the corrected time
from server.HttpServer.storage import ReadingStore

# A real date for the node's RTC: Thu 10 Dec 2026, 10:00:00 UTC
REAL_TIME = 1797156000.0
# Hemish's measurement: Pi 5 min 2 s behind after a cold boot with no internet
PI_BEHIND = 302.0


class FakePiClock:
    # Stands in for time.time() on a Pi whose clock is behind
    def __init__(self, start):
        self.value = start

    def __call__(self):
        return self.value


def test_before_any_packet_the_pi_clock_is_used():
    pi = FakePiClock(REAL_TIME - PI_BEHIND)
    clock = HubClock(system_clock=pi)
    # No correction yet
    assert clock.now() == REAL_TIME - PI_BEHIND
    assert clock.synced is False


def test_first_packet_corrects_a_pi_that_is_behind():
    pi = FakePiClock(REAL_TIME - PI_BEHIND)
    clock = HubClock(system_clock=pi)
    # First packet from an ESP32 whose RTC is right
    clock.on_packet_received({"mac": "02:00:00:00:00:01", "ts": REAL_TIME})
    assert clock.synced is True
    assert clock.offset == PI_BEHIND
    assert clock.now() == REAL_TIME
    # Time keeps moving: 10 s later on the Pi is 10 s later in real time
    pi.value += 10
    assert clock.now() == REAL_TIME + 10


def test_only_the_first_packet_is_used():
    pi = FakePiClock(REAL_TIME - PI_BEHIND)
    clock = HubClock(system_clock=pi)
    clock.on_packet_received({"mac": "A", "ts": REAL_TIME})
    # A later packet with a different time must NOT move the clock again
    # (that would make "last seen" gaps jump and mark nodes offline)
    clock.on_packet_received({"mac": "B", "ts": REAL_TIME + 3600})
    assert clock.offset == PI_BEHIND


def test_node_with_unset_rtc_is_ignored():
    pi = FakePiClock(REAL_TIME - PI_BEHIND)
    clock = HubClock(system_clock=pi)
    # A node with a flat RTC battery reports 1970: ignore it
    clock.on_packet_received({"mac": "A", "ts": 5.0})
    clock.on_packet_received({"mac": "A", "ts": EARLIEST_VALID_TS - 1})
    clock.on_packet_received({"mac": "A"})
    assert clock.synced is False
    # The next good packet still corrects the clock
    clock.on_packet_received({"mac": "B", "ts": REAL_TIME})
    assert clock.now() == REAL_TIME


def test_small_difference_is_not_corrected():
    # On a laptop (or a Pi that had internet) the clocks agree to within network delay
    pi = FakePiClock(REAL_TIME - 0.5)
    clock = HubClock(system_clock=pi)
    clock.on_packet_received({"mac": "A", "ts": REAL_TIME})
    assert clock.synced is True
    assert clock.offset == 0.0


def test_reset_forgets_the_correction():
    pi = FakePiClock(REAL_TIME - PI_BEHIND)
    clock = HubClock(system_clock=pi)
    clock.on_packet_received({"mac": "A", "ts": REAL_TIME})
    clock.reset()
    assert clock.synced is False
    assert clock.offset == 0.0


def test_hazard_events_are_stamped_with_the_corrected_time():
    # The bug Hemish's check found: hazard events used the Pi's (wrong) clock
    pi = FakePiClock(REAL_TIME - PI_BEHIND)
    clock = HubClock(system_clock=pi)
    bus = EventBus()
    # Same order as the hub: clock first, then storage
    bus.subscribe("packet.received", clock.on_packet_received)
    store = ReadingStore(":memory:", bus=bus, clock=clock.now)
    bus.publish("packet.received", {"mac": "02:00:00:00:00:02", "ts": REAL_TIME})
    bus.publish("hazard.changed", {"room": "B", "old_level": "SAFE", "new_level": "DANGER", "reason": "test"})
    events = store.hazard_events()
    # Stamped with real time, not 5 minutes behind
    assert events[0]["ts"] == REAL_TIME
    store.close()


def test_hub_subscribes_the_clock_before_the_registry():
    # The clock must see the first packet before the registry records any node
    from fastapi.testclient import TestClient
    from server.HttpServer import web_server
    from server.HttpServer.event_bus import bus
    from server.HttpServer.hub_clock import hub_clock
    with TestClient(web_server.app):
        handlers = bus._subscribers["packet.received"]
        assert handlers.index(hub_clock.on_packet_received) < handlers.index(web_server.registry.on_packet_received)
