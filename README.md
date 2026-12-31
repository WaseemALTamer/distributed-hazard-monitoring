# Distributed Hazard Monitoring System

A university prototype for real-time environmental hazard detection across multiple rooms in a building. Distributed ESP32 sensor nodes monitor air quality (CO2, temperature, humidity, natural gas, carbon monoxide, smoke) and broadcast readings over UDP to a central Raspberry Pi hub, which evaluates per-room hazard levels, provides live evacuation routing, and warns adjacent rooms when danger is detected.

> **Prototype monitoring system. Do not rely on this dashboard for emergency evacuation decisions.**

---

## Table of Contents

- [Architecture Overview](#architecture-overview)
- [Features](#features)
- [Hardware](#hardware)
- [Project Structure](#project-structure)
- [Protocol](#protocol)
- [Setup & Installation](#setup--installation)
  - [Raspberry Pi Hub Setup](#raspberry-pi-hub-setup)
  - [ESP32 Firmware Setup](#esp32-firmware-setup)
  - [Running Without Hardware (Simulator)](#running-without-hardware-simulator)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [Testing](#testing)
- [Known Limitations](#known-limitations)

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                        BUILDING (2.4 GHz Wi-Fi)                     │
│                                                                     │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐    ┌──────────┐       │
│  │  ESP32   │    │  ESP32   │    │  ESP32   │    │  ESP32   │       │
│  │  Node A  │    │  Node B  │    │  Node C  │    │  Node D  │       │
│  │ (Room A) │    │ (Room B) │    │ (Room C) │    │ (Room D) │       │
│  └────┬─────┘    └────┬─────┘    └────┬─────┘    └────┬─────┘       │
│       │               │               │               │             │
│       └───────────┬───┴───────┬───────┴───────────────┘             │
│                   │    UDP broadcast :39394                         │
│                   ▼                                                 │
│          ┌────────────────┐                                         │
│          │  Raspberry Pi  │                                         │
│          │  HazardHub     │                                         │
│          │                │                                         │
│          │  - UDP receive │                                         │
│          │  - Hazard eval │                                         │
│          │  - SQLite log  │                                         │
│          │  - Web server  │                                         │
│          │  - Wi-Fi AP    │                                         │
│          └───────┬────────┘                                         │
│                  │ HTTP :8000                                       │
│                  ▼                                                  │
│          ┌────────────────┐                                         │
│          │   Dashboard    │                                         │
│          │  (Browser)     │                                         │
│          └────────────────┘                                         │
└─────────────────────────────────────────────────────────────────────┘
```

### Data Flow

1. **Sensor Node** reads environmental sensors every 500 ms and broadcasts a UDP packet (105 bytes) to `255.255.255.255:39394` at intervals of 10 s (normal) or 500 ms (danger).
2. **Hub receives** the packet, validates it through the packet guard (size, content type, encryption flag, finite sensor values), and publishes it on the internal event bus as `packet.received`.
3. **Node Registry** maps the packet's MAC address to a room using the building blueprint, tracks last-seen time, and publishes `reading.updated`. Nodes silent for 30 s are marked offline.
4. **Hazard Engine** evaluates each reading against threshold rules (including a smoke + CO2 cross-check and 3-reading de-escalation hysteresis), determines the room's level (SAFE / WARNING / DANGER), and publishes `hazard.changed` when a room's level transitions.
5. **Command Sender** sends WARNING status back to nodes in rooms adjacent to a DANGER room, so they can alert occupants before the hazard reaches them. When the danger clears, NORMAL status is sent.
6. **Storage** records every reading and every hazard level change in SQLite for incident reconstruction and CSV export.
7. **Dashboard** receives live updates via WebSocket, shows per-room hazard levels on a floor plan, computes Dijkstra-based evacuation routes that avoid DANGER rooms, and provides history charts and replay.

### Hazard Level Rules

| Condition | Level |
|-----------|-------|
| Smoke ≥ 15 **and** CO2 ≥ 1500 | DANGER |
| Natural gas ≥ 15 | DANGER |
| Carbon monoxide ≥ 1000 | DANGER |
| CO2 ≥ 2500 (standalone) | DANGER |
| ESP reports danger status (codes 12, 15, 17) | DANGER |
| Smoke ≥ 5 (below danger threshold) | WARNING |
| Natural gas ≥ 5 | WARNING |
| Carbon monoxide ≥ 100 | WARNING |
| CO2 ≥ 1500 | WARNING |
| All readings below warning thresholds | SAFE |

A room with multiple nodes takes the **worst** level reported. Escalation to a higher level happens immediately; de-escalation requires 3 consecutive lower readings (hysteresis).

---

## Features

- **Multi-sensor monitoring**: CO2, temperature, humidity (SCD40x), smoke, carbon monoxide, and natural gas (analog MEMS sensors)
- **Per-room hazard evaluation** with configurable thresholds and hysteresis
- **Neighbour-room warning**: when a room enters DANGER, adjacent rooms' nodes are sent a WARNING status automatically
- **Live WebSocket dashboard** with floor plan, room colours, and hazard banner
- **Dijkstra evacuation routing** that avoids DANGER rooms and penalises WARNING rooms
- **Node placement from the dashboard** — assign or move nodes to rooms without restarting the hub
- **Historical storage** (SQLite) with CSV export and incident replay
- **Offline node detection** (30 s silence timeout, 5 s check interval)
- **Hub clock correction** — the Pi has no RTC battery; the first valid node packet corrects the hub clock
- **Custom binary protocol** with C code generation from a single Python source
- **Virtual node simulator** for testing the full hub pipeline without hardware
- **Automated Raspberry Pi setup** script (hotspot, systemd service, venv)
- **Custom PCB** designed in KiCad for the sensor node

---

## Hardware

### Sensor Node (ESP32)

| Component | Part | Connection |
|-----------|------|------------|
| Microcontroller | ESP32-WROOM-32 (DevKit V1) | — |
| CO2 / Temp / Humidity | Sensiron SCD40x (I2C) | SDA=21, SCL=22 |
| Smoke sensor | DFRobot SEN0570 (analog) | GPIO 32 |
| Carbon monoxide sensor | DFRobot SEN0564 (analog) | GPIO 35 |
| Natural gas sensor | MQ series (analog) | GPIO 34 |
| RTC module | PCF8563 (I2C) | SDA=21, SCL=22 |
| RGB LED | Common cathode | R=4, G=18, B=19 (PWM) |
| Danger button | Push button (INPUT_PULLUP) | GPIO 12 |
| Normal button | Push button (INPUT_PULLUP) | GPIO 13 |

The PCB is designed in KiCad and located in the `PCB/` directory.

### Hub

| Component | Specification |
|-----------|---------------|
| Board | Raspberry Pi 3 B+ |
| OS | Raspberry Pi OS Lite (64-bit) |
| Role | Wi-Fi access point ("HazardHub") + web server |
| IP | 10.42.0.1:8000 (dashboard), UDP port 39394 (sensor packets) |

---

## Project Structure

```
distributed-hazard-monitoring/
├── config/
│   └── blueprint.json          # Building rooms, connections, and device placements
├── firmware/
│   ├── SensorNode/             # ESP32 firmware for physical sensor nodes
│   │   └── main/
│   │       ├── main.ino        # Entry point (setup/loop)
│   │       ├── sensor_manager.*    # Reads all sensors, converts to PPM
│   │       ├── sensor_environment.*# SCD40x I2C sensor wrapper
│   │       ├── data_broadcaster.*  # Encodes and broadcasts UDP packets
│   │       ├── network_wifi.*      # Wi-Fi STA + fallback AP + UDP send/receive
│   │       ├── device_status_manager.* # State machine (boot/normal/warning/danger)
│   │       ├── sequence_manager.*      # Non-blocking step sequencer for LED patterns
│   │       ├── sequence_boot.*         # Boot animation sequence
│   │       ├── sequence_normal.*       # Green breathe (normal state)
│   │       ├── sequence_warning.*      # Red/green alternating (hub warning)
│   │       ├── sequence_danger.*       # 2 Hz red blink (danger state)
│   │       ├── sequence_wifi_connecting.* # Blue pulse (connecting)
│   │       ├── sequence_reboot.*       # Blue flash then ESP.restart()
│   │       ├── protocol_event_handler.* # Decodes incoming UDP and dispatches callbacks
│   │       ├── led_controller.*        # PWM transitions with easing
│   │       ├── rtc_clock.*             # PCF8563 RTC wrapper with events
│   │       ├── buttons.*               # Debounced button events with callbacks
│   │       ├── config.*                # NVS-persisted settings (name, Wi-Fi, port)
│   │       ├── constants.h             # Pin definitions and tuning constants
│   │       └── tick_system/            # Non-blocking timing utilities
│   ├── VirtualNode/            # Identical firmware structure (software-only variant)
│   ├── libraries/              # External Arduino libraries (Rtc_Pcf8563, SparkFun_SCD4x)
│   ├── build.bat               # Compile firmware with arduino-cli
│   └── upload.bat              # Upload compiled firmware to ESP32
├── generated/
│   ├── protocol.py             # Python protocol (generated copy)
│   ├── protocol.h              # C header (generated from protocol.py)
│   └── protocol.c              # C implementation (generated from protocol.py)
├── protocol/
│   ├── protocol.py             # Single source of truth for the wire protocol
│   ├── generate_c.py           # Generates C encode/decode functions from protocol.py
│   └── tests/                  # Protocol round-trip and decoder tests
├── server/
│   ├── HttpServer/             # FastAPI hub application
│   │   ├── web_server.py       # Main app: lifespan, WebSocket, REST endpoints
│   │   ├── udp_receiver.py     # Async UDP listener on port 39394
│   │   ├── packet_guard.py     # Validates and decodes incoming packets
│   │   ├── event_bus.py        # In-process pub/sub (sync and async handlers)
│   │   ├── node_registry.py    # Tracks nodes, maps MAC to room, offline detection
│   │   ├── hazard_engine.py    # Evaluates room levels, neighbour warnings
│   │   ├── command_sender.py   # Sends SetDeviceStatus commands to nodes
│   │   ├── storage.py          # SQLite recording and CSV export
│   │   ├── routing.py          # Dijkstra evacuation routing
│   │   ├── hub_clock.py        # Clock correction from node timestamps
│   │   ├── config.py           # Thresholds, paths, and constants
│   │   └── static/             # Dashboard HTML/CSS/JS
│   ├── NodeSimulator/          # Virtual sensor nodes for testing
│   │   ├── main.py             # CLI entry point
│   │   ├── simulator.py        # Broadcast loop with interactive commands
│   │   └── nodes.py            # NormalNode and DangerousNode generators
│   ├── setup/
│   │   ├── install.sh          # Automated Pi setup (hotspot + systemd)
│   │   └── hub.service         # systemd unit file
│   ├── tests/                  # pytest suite for all hub modules
│   ├── tools/
│   │   └── packet_listener.py  # Raw UDP diagnostic listener
│   └── requirements.txt        # Python dependencies
├── PCB/                        # KiCad schematic and PCB layout
└── .github/workflows/tests.yml # CI: runs pytest on every push/PR
```

---

## Protocol

All communication uses a fixed-layout binary protocol over UDP. The protocol is defined once in `protocol/protocol.py` and automatically generates C code (`generated/protocol.h` and `generated/protocol.c`) for the firmware. Each component (firmware, server, simulator) keeps its own copy rather than importing from a shared package, keeping the build simple for the team.

### Packet Format

Every packet starts with an 80-byte **Message** header:

| Offset | Field | Type | Size |
|--------|-------|------|------|
| 0 | device_name | char[64] | 64 |
| 64 | mac_address | uint8[6] | 6 |
| 70 | time_stamp | double | 8 |
| 78 | is_encrypted | uint8 | 1 |
| 79 | content_type | uint8 | 1 |

For sensor readings (`content_type = 3`), a 25-byte **Information** payload follows (total: 105 bytes):

| Offset | Field | Type | Size |
|--------|-------|------|------|
| 80 | status | uint8 | 1 |
| 81 | temperature | float | 4 |
| 85 | humidity | float | 4 |
| 89 | carbon_dioxide | float | 4 |
| 93 | natrual_gas | float | 4 |
| 97 | carbon_monoxide | float | 4 |
| 101 | smoke | float | 4 |

All integers are little-endian. Strings are null-padded.

### Message Types

| Content Type | Value | Purpose |
|--------------|-------|---------|
| MESSAGE | 1 | Top-level envelope |
| COMMAND | 2 | Hub-to-node command wrapper |
| INFORMATION | 3 | Sensor reading (node-to-hub) |
| DISCOVERY | 4 | Node presence ping |
| WIFI_CONNECT | 5 | Send Wi-Fi credentials to a node |
| SET_DEVICE_STATUS | 6 | Force a node into a state |
| SET_DEVICE_NAME | 7 | Rename a node |
| SET_DATE_TIME | 8 | Sync a node's RTC |

### Regenerating C Code

```bash
cd protocol
python generate_c.py
```

This reads `protocol.py`, generates `generated/protocol.h`, `generated/protocol.c`, and copies `protocol.py` into `generated/`. Then copy the generated files to the relevant component (`firmware/*/main/`, `server/HttpServer/`, etc.).

---

## Setup & Installation

### Raspberry Pi Hub Setup

The fastest way to set up the Pi is the automated install script. It configures the Wi-Fi hotspot, installs Python dependencies, and sets up the systemd service.

**Prerequisites:**
- Raspberry Pi 3 B+ with Raspberry Pi OS Lite (64-bit) flashed
- Internet connection (Wi-Fi or Ethernet) for initial package download

**Steps:**

```bash
# SSH into the Pi
ssh <username>@hazardhub.local

# Clone the repository
git clone https://github.com/WaseemALTamer/distributed-hazard-monitoring.git
cd distributed-hazard-monitoring

# Run the automated setup (will prompt for hotspot password)
bash server/setup/install.sh
```

After the script completes:
1. Join the **HazardHub** Wi-Fi network from your laptop or phone
2. Open **http://10.42.0.1:8000** in a browser
3. The dashboard should show "Waiting for sensor readings..."

**Managing the service:**
```bash
sudo systemctl status hub          # Check if running
sudo systemctl restart hub         # Restart
journalctl -u hub -n 50 --no-pager # View logs
```

**Manual setup (without the script):**
```bash
python3 -m venv .venv
.venv/bin/pip install -r server/requirements.txt
.venv/bin/uvicorn server.HttpServer.web_server:app --host 0.0.0.0 --port 8000
```

### ESP32 Firmware Setup

**Prerequisites:**
- [arduino-cli](https://arduino.github.io/arduino-cli/) installed
- ESP32 board support: `arduino-cli core install esp32:esp32`
- External libraries in `firmware/libraries/`:
  - `Rtc_Pcf8563` (v1.0.3)
  - `SparkFun_SCD4x_Arduino_Library` (v1.1.2)

**Build and upload:**

```bash
cd firmware

# Edit build.bat to set TARGET=SensorNode (or VirtualNode)
# Edit upload.bat to set PORT=COMx (your ESP32's port)

build.bat    # Compiles with arduino-cli
upload.bat   # Uploads to the ESP32
```

**First boot behaviour:**
1. The node starts with no saved configuration
2. It creates a fallback hotspot (`NODE-1-HOTSPOT`)
3. Send it Wi-Fi credentials and a device name via the protocol (WIFI_CONNECT and SET_DEVICE_NAME messages)
4. The node saves the config to NVS and reboots
5. On reboot it connects to the HazardHub Wi-Fi and begins broadcasting

### Running Without Hardware (Simulator)

The Node Simulator broadcasts virtual sensor nodes over UDP, identical to what real ESP32 nodes send. This is useful for testing the hub, dashboard, and hazard engine without any hardware.

```bash
# From the repository root
cd server/NodeSimulator

# Default: 3 normal + 1 dangerous node, broadcasting every 10 seconds
python main.py

# Custom configuration
python main.py --normal 5 --dangerous 2 --interval 5

# Use a different MAC range if running two simulators
python main.py --normal 5 --dangerous 2 --first-mac 100
```

**Interactive commands** (type while the simulator is running):
- `danger 2` — switch node 2 to dangerous readings and broadcast immediately
- `normal 2` — switch node 2 back to normal readings
- `status` — list all nodes, their MACs, and current modes

The simulator sends to `255.255.255.255:39394` by default. Make sure the hub is running on the same machine (or network) to receive the packets.

---

## Configuration

### Building Blueprint (`config/blueprint.json`)

The blueprint defines the building layout used by the hazard engine, evacuation routing, and dashboard:

```json
{
  "rooms": {
    "A": { "name": "Lab 1", "x": 100, "y": 80 },
    "EXIT1": { "name": "Main exit", "x": 540, "y": 80, "exit": true },
    ...
  },
  "connections": [
    ["A", "B", 5],
    ["B", "EXIT1", 8],
    ...
  ],
  "devices": {
    "AA:BB:CC:DD:EE:01": "A",
    "02:00:00:00:00:01": "A",
    ...
  }
}
```

- **rooms**: Room ID to name/position. Rooms with `"exit": true` are evacuation targets.
- **connections**: Undirected edges `[roomA, roomB, weight]` for Dijkstra routing.
- **devices**: MAC address (colon-separated uppercase) to room ID mapping.

Nodes can also be placed or moved from the dashboard (`POST /api/devices`), which updates this file automatically.

### Hazard Thresholds (`server/HttpServer/config.py`)

All thresholds are centralised in `config.py`:

| Parameter | Default | Description |
|-----------|---------|-------------|
| SMOKE_WARNING_THRESHOLD | 5.0 | Smoke level for WARNING |
| SMOKE_DANGER_THRESHOLD | 15.0 | Smoke level for DANGER (requires CO2 ≥ 1500) |
| SMOKE_DANGER_CO2_THRESHOLD | 1500.0 | CO2 required alongside smoke for DANGER |
| NATURAL_GAS_WARNING_THRESHOLD | 5.0 | Natural gas for WARNING |
| NATURAL_GAS_DANGER_THRESHOLD | 15.0 | Natural gas for DANGER |
| CARBON_MONOXIDE_WARNING_THRESHOLD | 100.0 | CO for WARNING |
| CARBON_MONOXIDE_DANGER_THRESHOLD | 1000.0 | CO for DANGER |
| CO2_WARNING_THRESHOLD | 1500.0 | CO2 for WARNING |
| CO2_DANGER_THRESHOLD | 2500.0 | CO2 for DANGER |
| CLEAR_READINGS_REQUIRED | 3 | Consecutive low readings to de-escalate |
| NODE_OFFLINE_TIMEOUT_S | 30.0 | Seconds of silence before marking offline |

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `UDP_PORT` | 39394 | UDP listening port |
| `HUB_DB_PATH` | `data/hazard.db` | SQLite database path (`:memory:` for testing) |
| `HOTSPOT_SSID` | HazardHub | Wi-Fi AP name (install script only) |
| `HOTSPOT_PASSWORD` | (prompted) | Wi-Fi AP password (install script only) |

---

## API Reference

### REST Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Dashboard (HTML) |
| GET | `/api/nodes` | Latest reading from each node |
| GET | `/api/blueprint` | Building blueprint JSON |
| GET | `/api/route?from=ROOM` | Evacuation route from a room to the nearest safe exit |
| GET | `/api/history?room=ROOM&from=T&to=T` | Recorded readings for a room |
| GET | `/api/hazard-events?room=ROOM` | All recorded hazard level changes |
| GET | `/api/export?room=ROOM` | CSV export of readings |
| POST | `/api/devices` | Place a node in a room (`{"mac": "...", "room": "..."}`) |
| POST | `/api/replay` | Get readings for a time range |

### WebSocket (`/ws`)

On connect, the server sends a snapshot:
```json
{
  "type": "snapshot",
  "blueprint": { ... },
  "nodes": [ ... ],
  "levels": { "A": "SAFE", "B": "DANGER", ... },
  "offline": { "MAC": "last_seen_timestamp", ... }
}
```

Live events pushed to the dashboard:
- `{"type": "reading", ...}` — new sensor reading
- `{"type": "hazard", "room": "...", "level": "...", "reason": "..."}` — room level changed
- `{"type": "node", "mac": "...", "online": true/false}` — node came online or went offline
- `{"type": "blueprint", "blueprint": {...}}` — blueprint updated (e.g. device placement)

---

## Testing

### Running the Test Suite

```bash
# Install test dependencies
pip install -r server/requirements.txt

# Run all tests
HUB_DB_PATH=":memory:" python -m pytest protocol/tests/test_protocal.py server/tests/test_*.py -v
```

Tests are run automatically on every push and pull request via GitHub Actions (`.github/workflows/tests.yml`).

### Test Coverage

The test suite covers:
- Protocol encoding/decoding round-trips
- Packet guard validation (size, content type, encryption, finite values)
- Event bus pub/sub
- Node registry (MAC-to-room mapping, offline detection)
- Hazard engine (threshold evaluation, hysteresis, neighbour warnings)
- Routing (Dijkstra with hazard-aware edge costs)
- Storage (readings, hazard events, CSV export, retention pruning)
- Command sender (encoding, IP lookup, self-address filtering)
- Hub clock correction
- Web server endpoints
- Simulator behaviour

---

## Known Limitations

- **Sensor calibration**: Gas sensor readings (natural gas, CO, smoke) are uncalibrated prototype outputs using approximate power-law curves from datasheets. Values will vary between units and environments.
- **Single hub**: The system runs on one Raspberry Pi with no redundancy. If the Pi goes down, monitoring stops.
- **No encryption**: Packets are transmitted in plaintext (`is_encrypted = 0`). The protocol reserves a field for future encryption.
- **UDP broadcast**: Sensor packets are broadcast to `255.255.255.255`, meaning any device on the network can read them. Suitable for a controlled demo environment, not production.
- **Pi clock drift**: The Raspberry Pi 3 B+ has no RTC battery. The hub corrects its clock once from the first valid node packet, but if no nodes are present at boot, timestamps may be incorrect until a node reports.
- **Simulator is broadcast-only**: The virtual node simulator does not respond to hub commands (SetDeviceStatus). It only broadcasts readings.
- **Temperature ignored**: The hazard engine intentionally ignores temperature readings for hazard evaluation (they are recorded but do not affect room levels).
- **Protocol field name**: The protocol uses `natrual_gas` (a typo preserved for backward compatibility). The packet guard renames it to `natural_gas` internally.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.