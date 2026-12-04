"""
WP7: Storage (storage.py)

Records every reading continuously, not only during hazards, so the period
before an incident can be reconstructed (objective O6, Data Management Plan).
Subscribes to "reading.updated" (one row per reading, with the room the node
registry resolved) and "hazard.changed" (one row per room level change), and
answers history queries for the dashboard's charts and replay view.

SQLite was chosen in the Software Architecture Plan over a JSON Lines file
because history is queried by room and time. The database lives on the hub
(the Raspberry Pi), never in the repository. Gas values are uncalibrated
prototype outputs and are stored as reported.
"""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

try:
    from server.HttpServer import config
except ImportError:
    import config  # type: ignore

logger = logging.getLogger(__name__)

READING_FIELDS = [
    "temperature",
    "humidity",
    "carbon_dioxide",
    "natural_gas",
    "carbon_monoxide",
    "smoke",
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              REAL NOT NULL,      -- node timestamp (Unix seconds)
    received_at     REAL NOT NULL,      -- hub clock when stored
    mac             TEXT NOT NULL,
    room            TEXT NOT NULL,
    status          INTEGER,
    temperature     REAL,
    humidity        REAL,
    carbon_dioxide  REAL,
    natural_gas     REAL,
    carbon_monoxide REAL,
    smoke           REAL
);
CREATE INDEX IF NOT EXISTS idx_readings_room_ts ON readings (room, ts);

CREATE TABLE IF NOT EXISTS hazard_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL NOT NULL,
    room        TEXT NOT NULL,
    old_level   TEXT,
    new_level   TEXT NOT NULL,
    reason      TEXT
);
CREATE INDEX IF NOT EXISTS idx_hazard_room_ts ON hazard_events (room, ts);
"""


class ReadingStore:
    """SQLite store for readings and hazard events."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        bus: Any = None,
        clock=time.time,
        retention_days: float | None = None,
    ) -> None:
        self.path = str(path)
        self._clock = clock
        self._lock = threading.Lock()   # FastAPI may call queries from worker threads

        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)

        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._db.commit()

        if retention_days:
            self.prune(retention_days)

        self.bus = bus
        if bus is not None:
            bus.subscribe("reading.updated", self.on_reading_updated)
            bus.subscribe("hazard.changed", self.on_hazard_changed)

    # --- writing -----------------------------------------------------------

    def on_reading_updated(self, reading: dict[str, Any]) -> None:
        """Store one reading from the node registry."""
        if not isinstance(reading, dict) or not reading.get("mac"):
            return
        self.add_reading(reading)

    def add_reading(self, reading: dict[str, Any]) -> None:
        now = self._clock()
        values = [reading.get(field) for field in READING_FIELDS]
        with self._lock:
            self._db.execute(
                "INSERT INTO readings (ts, received_at, mac, room, status, "
                + ", ".join(READING_FIELDS)
                + ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    float(reading.get("ts", now)),
                    now,
                    str(reading["mac"]),
                    str(reading.get("room", config.UNASSIGNED_ROOM)),
                    reading.get("status"),
                    *values,
                ],
            )
            self._db.commit()

    def on_hazard_changed(self, event: dict[str, Any]) -> None:
        """Store one room level change from the hazard engine."""
        if not isinstance(event, dict) or "room" not in event:
            return
        with self._lock:
            self._db.execute(
                "INSERT INTO hazard_events (ts, room, old_level, new_level, reason) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    self._clock(),
                    str(event["room"]),
                    event.get("old_level"),
                    str(event.get("new_level", "")),
                    event.get("reason"),
                ],
            )
            self._db.commit()

    def prune(self, retention_days: float) -> int:
        """Delete readings older than the retention period; returns rows removed."""
        cutoff = self._clock() - retention_days * 86400
        with self._lock:
            cursor = self._db.execute("DELETE FROM readings WHERE received_at < ?", [cutoff])
            self._db.execute("DELETE FROM hazard_events WHERE ts < ?", [cutoff])
            self._db.commit()
        return cursor.rowcount

    # --- reading -----------------------------------------------------------

    def history(
        self,
        room: str,
        from_time: float | None = None,
        to_time: float | None = None,
        limit: int = 5000,
    ) -> list[dict[str, Any]]:
        """Readings for one room in time order, optionally limited to [from, to]."""
        query = "SELECT ts, mac, room, status, " + ", ".join(READING_FIELDS) + " FROM readings WHERE room = ?"
        params: list[Any] = [room]
        if from_time is not None:
            query += " AND ts >= ?"
            params.append(from_time)
        if to_time is not None:
            query += " AND ts <= ?"
            params.append(to_time)
        # newest `limit` rows, returned oldest first
        query = f"SELECT * FROM ({query} ORDER BY ts DESC LIMIT ?) ORDER BY ts ASC"
        params.append(int(limit))
        with self._lock:
            rows = self._db.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def hazard_events(self, room: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT ts, room, old_level, new_level, reason FROM hazard_events"
        params: list[Any] = []
        if room is not None:
            query += " WHERE room = ?"
            params.append(room)
        with self._lock:
            rows = self._db.execute(query + " ORDER BY ts ASC", params).fetchall()
        return [dict(row) for row in rows]

    def export_csv(self, room: str | None = None) -> str:
        """All readings (optionally for one room) as CSV, for the DMP's export requirement."""
        query = "SELECT ts, received_at, mac, room, status, " + ", ".join(READING_FIELDS) + " FROM readings"
        params: list[Any] = []
        if room is not None:
            query += " WHERE room = ?"
            params.append(room)
        with self._lock:
            rows = self._db.execute(query + " ORDER BY ts ASC", params).fetchall()
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["ts", "received_at", "mac", "room", "status", *READING_FIELDS])
        for row in rows:
            writer.writerow(list(row))
        return out.getvalue()

    def close(self) -> None:
        if self.bus is not None:
            self.bus.unsubscribe("reading.updated", self.on_reading_updated)
            self.bus.unsubscribe("hazard.changed", self.on_hazard_changed)
        with self._lock:
            self._db.close()
