"""
hub_clock.py - the hub's corrected clock.

Why: the Raspberry Pi 3 B+ has no RTC battery. While it is switched off its
clock stops, and with no internet on the HazardHub hotspot it boots up behind
real time (Hemish measured 5 min 2 s behind after 5 minutes off; after a night
off it would be hours behind). The ESP32 nodes have their own RTC chip
(PCF8563), so the "ts" in their packets is right.

How: the first sensible packet from a node tells us the real time. We work out
how far the Pi's clock is off (the offset) once, and from then on every
hub-side timestamp is time.time() + offset. Parts that need the time
(node registry, storage) are given hub_clock.now instead of time.time.

We correct only ONCE, at the first packet, before any node has been recorded.
Changing the offset later would make "last seen" gaps jump and could mark
nodes offline by mistake.
"""

# logging prints a line in the hub's log when the clock is corrected
import logging
# time.time() is the Pi's own (possibly wrong) clock
import time

logger = logging.getLogger(__name__)

# Node timestamps before this date are treated as "RTC not set" and ignored
# (1 Jan 2025 00:00 UTC), so a node with a flat RTC battery can't break the clock
EARLIEST_VALID_TS = 1735689600.0

# Differences smaller than this are normal network delay: no correction needed
MIN_CORRECTION_S = 2.0


class HubClock:
    def __init__(self, system_clock=time.time):
        # The clock we correct (the Pi's); tests pass a fake one
        self._system_clock = system_clock
        # Seconds to add to the Pi's clock (0 until we have synced)
        self.offset = 0.0
        # True once the first sensible packet has been seen
        self.synced = False

    def reset(self):
        # Forget any correction (called when the hub starts, and by tests)
        self.offset = 0.0
        self.synced = False

    def now(self):
        # The hub's best idea of the real time
        return self._system_clock() + self.offset

    def on_packet_received(self, reading):
        # Only the first sensible packet is used; after that, do nothing
        if self.synced or not isinstance(reading, dict):
            return
        node_ts = reading.get("ts")
        # Ignore packets with no time or with an RTC that was never set
        if not isinstance(node_ts, (int, float)) or node_ts < EARLIEST_VALID_TS:
            return
        # How far the Pi's clock is behind (+) or ahead (-) of the node
        difference = node_ts - self._system_clock()
        # From now on the clock is fixed, whatever the difference was
        self.synced = True
        if abs(difference) < MIN_CORRECTION_S:
            # Pi clock is already right (e.g. it had internet, or on a laptop)
            logger.info("Hub clock already matches node %s", reading.get("mac"))
            return
        # Remember the correction for every later timestamp
        self.offset = difference
        logger.warning(
            "Hub clock corrected by %+.1f s using node %s (Pi has no RTC battery)",
            difference, reading.get("mac"),
        )


# The one shared clock for the whole hub
hub_clock = HubClock()
