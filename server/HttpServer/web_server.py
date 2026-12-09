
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
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from server.HttpServer.udp_receiver import start_udp_receiver
from server.HttpServer.event_bus import bus                 # the hub's shared message channel (same one the receiver uses)
from server.HttpServer.node_registry import NodeRegistry    # Hemish's WP3: tracks nodes and maps them to rooms
from server.HttpServer.hazard_engine import HazardEngine    # Hemish's WP3: works out SAFE/WARNING/DANGER per room
from server.HttpServer import config                        # Hemish's settings (blueprint path etc.)
from server.HttpServer.routing import find_route            # WP4: Dijkstra evacuation routing
from server.HttpServer.storage import ReadingStore          # WP7: SQLite recording of every reading
from server.HttpServer.command_sender import CommandSender  # hub -> node SetDeviceStatus commands
from server.HttpServer.hub_clock import hub_clock            # corrected clock (the Pi has no RTC battery)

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

# The hazard engine for the running hub (set when the hub starts, used by the WebSocket snapshot and routing)
hazard_engine: HazardEngine | None = None

# The reading store (set when the hub starts; tests can replace it)
store: ReadingStore | None = None

# The node registry (set when the hub starts), used to tell a newly opened dashboard which nodes are offline
registry: NodeRegistry | None = None


def offline_nodes() -> dict[str, float]:
    """MAC -> time last heard (Unix seconds) for every node the registry has marked offline."""
    if registry is None:
        return {}
    return {mac: record["last_seen"] for mac, record in registry.nodes.items() if not record.get("online", True)}


def current_levels() -> dict[str, str]:
    """
    Room hazard levels from the hazard engine, the single source of truth
    for the dashboard, the node warnings and the evacuation route.
    """
    return dict(hazard_engine.room_levels) if hazard_engine else {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    global hazard_engine, store, registry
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

    # Nodes and the simulator broadcast on port 39394
    udp_port = int(os.getenv("UDP_PORT", "39394"))

    transport, protocol = await start_udp_receiver(
        on_sensor_reading,
        host="0.0.0.0",
        port=udp_port
    )

    app.state.udp_transport = transport

    # Pi clock fix: subscribe BEFORE the registry, so the very first packet
    # corrects the hub clock before any node is recorded (the Pi has no RTC battery)
    hub_clock.reset()
    bus.subscribe("packet.received", hub_clock.on_packet_received)

    # --- WP9 integration: join Hemish's registry and hazard engine to the running hub ---
    registry = NodeRegistry(bus=bus, blueprint=config.BLUEPRINT_PATH, clock=hub_clock.now)  # listens to packet.received, publishes reading.updated
    hazard_engine = HazardEngine(bus=bus, blueprint=config.BLUEPRINT_PATH)  # listens to reading.updated, publishes hazard.changed

    # WP7: record every reading and every level change
    store = ReadingStore(config.DB_PATH, bus=bus, retention_days=config.RETENTION_DAYS, clock=hub_clock.now)

    # Hub -> node: send the hazard engine's neighbour warnings to the real nodes
    def node_ip(mac: str):
        record = registry.nodes.get(mac)
        return record.get("ip") if record else None

    sender = CommandSender(bus=bus, lookup_ip=node_ip, transport=transport, port=udp_port)

    async def on_hazard_changed(event: dict):                         # runs every time a room's level changes
        await manager.broadcast({                                     # send it to every open dashboard
            "type": "hazard",                                         # app.js looks for type "hazard"
            "room": event["room"],                                    # which room changed
            "level": event["new_level"],                              # the engine calls it new_level; app.js wants level
            "reason": event["reason"],                                # why (e.g. "natural gas above threshold")
        })

    async def on_node_status(event: dict, online: bool):
        await manager.broadcast({
            "type": "node",
            "mac": event.get("mac"),
            "room": event.get("room"),
            "online": online,
            "last_seen": event.get("last_seen"),
        })

    async def on_offline(event: dict):
        await on_node_status(event, False)

    async def on_online(event: dict):
        await on_node_status(event, True)

    bus.subscribe("hazard.changed", on_hazard_changed)                # forward every level change to the dashboard
    bus.subscribe("node.offline", on_offline)
    bus.subscribe("node.online", on_online)

    # Start the 5-second offline check only now, after every handler above is subscribed,
    # so no packet can arrive during this await before storage/commands/dashboard are listening (Hemish's review)
    await registry.start_monitoring()

    try:
        yield
    finally:
        transport.close()

        # Shut down the WP3 parts cleanly and take them off the bus,
        # so restarting the hub (or running tests) never leaves old copies listening
        await registry.stop_monitoring()
        bus.unsubscribe("packet.received", hub_clock.on_packet_received)
        bus.unsubscribe("packet.received", registry.on_packet_received)
        bus.unsubscribe("reading.updated", hazard_engine.on_reading_updated)
        bus.unsubscribe("hazard.changed", on_hazard_changed)
        bus.unsubscribe("node.offline", on_offline)
        bus.unsubscribe("node.online", on_online)
        sender.close()
        store.close()
        store = None
        registry = None
        hazard_engine = None   # so current_levels() never returns stale levels after shutdown (Hemish's review)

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
    with open(config.BLUEPRINT_PATH, "r") as file:
        blueprint = json.load(file)

    return blueprint


@app.get("/api/route")
def get_route(start: str = Query(alias="from")):
    """
    Cheapest route from a room to an exit that avoids DANGER rooms,
    calculated with Dijkstra's algorithm on the building blueprint,
    using the hazard engine's room levels.
    """
    blueprint = get_blueprint()

    if start not in (blueprint.get("rooms") or {}):
        raise HTTPException(
            status_code=404,
            detail=f"Unknown room '{start}'"
        )

    return find_route(blueprint, start, current_levels())


@app.get("/api/history")
def get_history(
    room: str,
    from_time: float | None = Query(default=None, alias="from"),
    to_time: float | None = Query(default=None, alias="to")
):
    """Recorded readings for one room, oldest first (WP7)."""
    if store is None:
        return []

    return store.history(room, from_time, to_time)


@app.get("/api/hazard-events")
def get_hazard_events(room: str | None = None):
    """Every recorded room level change, for reconstructing an incident."""
    if store is None:
        return []

    return store.hazard_events(room)


@app.get("/api/export", response_class=PlainTextResponse)
def export_csv(room: str | None = None):
    """CSV export of recorded readings (Data Management Plan)."""
    if store is None:
        raise HTTPException(status_code=503, detail="Storage is not running")

    return PlainTextResponse(
        store.export_csv(room),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=dhm_readings.csv"},
    )


class DeviceAssignment(BaseModel):
    mac: str
    room: str | None = None     # None takes the node out of every room


def normalise_mac(mac: str) -> str:
    """'020000000009', '02-00-00-00-00-09' and '02:00:00:00:00:09' all become 02:00:00:00:00:09."""
    digits = "".join(ch for ch in mac if ch.isalnum()).upper()
    if len(digits) != 12 or any(ch not in "0123456789ABCDEF" for ch in digits):
        raise HTTPException(status_code=400, detail=f"'{mac}' is not a MAC address")
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2))


def format_blueprint(blueprint: dict) -> str:
    """JSON in the blueprint's hand-written layout: one room, connection or device per line."""
    newline = "\n"

    def block(name, items, opener, closer):
        lines = ("," + newline).join(f"    {item}" for item in items)
        return f'  "{name}": {opener}{newline}{lines}{newline}  {closer}'

    rooms = [f"{json.dumps(k)}: {json.dumps(v).replace('{', '{ ').replace('}', ' }')}"
             for k, v in (blueprint.get("rooms") or {}).items()]
    connections = [json.dumps(c) for c in blueprint.get("connections") or []]
    devices = [f"{json.dumps(k)}: {json.dumps(v)}" for k, v in (blueprint.get("devices") or {}).items()]

    parts = [block("rooms", rooms, "{", "}"), block("connections", connections, "[", "]"),
             block("devices", devices, "{", "}")]
    extra = {k: v for k, v in blueprint.items() if k not in ("rooms", "connections", "devices")}
    parts += [f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in extra.items()]
    return "{" + newline + ("," + newline).join(parts) + newline + "}" + newline


@app.post("/api/devices")
async def assign_device(request: DeviceAssignment):
    """
    Place a node in a room from the dashboard. The blueprint file is updated so
    the placement survives a restart, the registry and hazard engine use it from
    the node's next reading, and every open dashboard gets the new blueprint.
    """
    mac = normalise_mac(request.mac)
    blueprint = get_blueprint()
    rooms = blueprint.get("rooms") or {}

    if request.room is not None:
        if request.room not in rooms:
            raise HTTPException(status_code=404, detail=f"Unknown room '{request.room}'")
        if rooms[request.room].get("exit"):
            raise HTTPException(status_code=400, detail="A node cannot be placed in an exit")

    devices = {
        existing: room
        for existing, room in (blueprint.get("devices") or {}).items()
        if "".join(ch for ch in existing if ch.isalnum()).upper() != mac.replace(":", "")
    }
    if request.room is not None:
        devices[mac] = request.room
    blueprint["devices"] = devices

    with open(config.BLUEPRINT_PATH, "w", encoding="utf-8") as file:
        file.write(format_blueprint(blueprint))

    if registry is not None:
        registry.assign_device(mac, request.room)
    if hazard_engine is not None:
        hazard_engine.assign_device(mac, request.room)

    await manager.broadcast({"type": "blueprint", "blueprint": blueprint})
    return {"mac": mac, "room": request.room}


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
            "levels": current_levels(),  # real room levels from the hazard engine
            "offline": offline_nodes()   # nodes silent for 30 s, so a new page shows them greyed out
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
