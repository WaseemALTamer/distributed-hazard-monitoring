
import asyncio
import json
import os

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import (
    FastAPI,
    Query,
    WebSocket,
    WebSocketDisconnect,
    HTTPException
)
from pydantic import BaseModel

from server.HttpServer.udp_receiver import start_udp_receiver
from server.HttpServer.event_bus import bus                 # the hub's shared message channel (same one the receiver uses)
from server.HttpServer.node_registry import NodeRegistry    # Hemish's WP3: tracks nodes and maps them to rooms
from server.HttpServer.hazard_engine import HazardEngine    # Hemish's WP3: works out SAFE/WARNING/DANGER per room
from server.HttpServer import config                        # Hemish's settings (blueprint path etc.)

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections.copy():
            try:
                await connection.send_json(message)
            except Exception:
                self.disconnect(connection)


manager = ConnectionManager()

# Keep the most recent reading from each device
latest_readings: dict[str, dict] = {}

# The hazard engine for the running hub (set when the hub starts, used by the WebSocket snapshot)
hazard_engine: HazardEngine | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    pending_tasks = set()

    def on_sensor_reading(reading: dict):
        latest_readings[reading["mac"]] = reading

        task = asyncio.create_task(
            manager.broadcast({
                "type": "reading",
                **reading
            })
        )

        pending_tasks.add(task)
        task.add_done_callback(pending_tasks.discard)

    udp_port = int(os.getenv("UDP_PORT", "39394"))

    transport, protocol = await start_udp_receiver(
        on_sensor_reading,
        host="0.0.0.0",
        port=udp_port
    )

    app.state.udp_transport = transport

    # --- WP9 integration: join Hemish's registry and hazard engine to the running hub ---
    global hazard_engine                                              # we're setting the module-level variable above
    registry = NodeRegistry(bus=bus, blueprint=config.BLUEPRINT_PATH)  # listens to packet.received, publishes reading.updated
    hazard_engine = HazardEngine(bus=bus, blueprint=config.BLUEPRINT_PATH)  # listens to reading.updated, publishes hazard.changed
    await registry.start_monitoring()                                 # start the 5-second offline check in the background

    async def on_hazard_changed(event: dict):                         # runs every time a room's level changes
        await manager.broadcast({                                     # send it to every open dashboard
            "type": "hazard",                                         # app.js looks for type "hazard"
            "room": event["room"],                                    # which room changed
            "level": event["new_level"],                              # the engine calls it new_level; app.js wants level
            "reason": event["reason"],                                # why (e.g. "natural gas above threshold")
        })

    bus.subscribe("hazard.changed", on_hazard_changed)                # forward every level change to the dashboard

    try:
        yield
    finally:
        transport.close()

        # Shut down the WP3 parts cleanly and take them off the bus,
        # so restarting the hub (or running tests) never leaves old copies listening
        await registry.stop_monitoring()
        bus.unsubscribe("packet.received", registry.on_packet_received)
        bus.unsubscribe("reading.updated", hazard_engine.on_reading_updated)
        bus.unsubscribe("hazard.changed", on_hazard_changed)

        if pending_tasks:
            await asyncio.gather(
                *pending_tasks,
                return_exceptions=True
            )


app = FastAPI(lifespan=lifespan)

static_dir = Path(__file__).resolve().parent / "static"

app.mount(
    "/static",
    StaticFiles(directory=static_dir),
    name="static"
)

@app.get("/")
def dashboard():
    return FileResponse(static_dir / "index.html")

@app.get("/api/nodes")
def get_nodes():
    return list(latest_readings.values())


@app.get("/api/blueprint")
def get_blueprint():
    blueprint_path = Path("config/blueprint.json")

    with open(blueprint_path, "r") as file:
        blueprint = json.load(file)

    return blueprint


@app.get("/api/history")
def get_history(
    room: str,
    from_time: float | None = Query(default=None, alias="from"),
    to_time: float | None = Query(default=None, alias="to")
):
    # Sample history until the database is connected
    history = [
        {
            "room": "A",
            "ts": 1000,
            "temperature": 21.5,
            "humidity": 40.0
        },
        {
            "room": "A",
            "ts": 2000,
            "temperature": 22.0,
            "humidity": 42.0
        },
        {
            "room": "B",
            "ts": 1500,
            "temperature": 23.0,
            "humidity": 45.0
        }
    ]

    return [
        reading for reading in history
        if reading["room"] == room
        and (from_time is None or reading["ts"] >= from_time)
        and (to_time is None or reading["ts"] <= to_time)
    ]


class ReplayRequest(BaseModel):
    room: str
    from_time: float
    to_time: float


@app.post("/api/replay")
def start_replay(request: ReplayRequest):
    if request.from_time > request.to_time:
        raise HTTPException(
            status_code=400,
            detail="Start time must be before end time"
        )

    readings = get_history(
        room=request.room,
        from_time=request.from_time,
        to_time=request.to_time
    )

    return {
        "type": "replay",
        "room": request.room,
        "readings": readings
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)

    try:
        await websocket.send_json({
            "type": "snapshot",
            "blueprint": get_blueprint(),
            "nodes": get_nodes(),
            "levels": dict(hazard_engine.room_levels) if hazard_engine else {}   # real room levels from the hazard engine
        })

        while True:
            message = await websocket.receive_text()

            if message == "ping":
                await websocket.send_json({
                    "type": "pong"
                })

            # Temporary command for testing broadcasts
            elif message == "demo_reading":
                await manager.broadcast({
                    "type": "reading",
                    "room": "A",
                    "temperature": 30,
                    "humidity": 60,
                    "status": "normal"
                })

    except WebSocketDisconnect:
        pass

    finally:
        manager.disconnect(websocket)
