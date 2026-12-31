"""
Command sender (command_sender.py)

Closes the loop from hub to node. The hazard engine publishes "command.send"
when a room enters or leaves DANGER, to warn the nodes in neighbouring rooms.
This module turns each command into a protocol packet and sends it to the
node's IP address on the protocol port, where the firmware's
ProtocalEventHandler decodes it and DeviceStatusManager changes the LED
sequence.

Packet layout (the same Message header every node already decodes):
    Message(device_name="HUB", content_type=SET_DEVICE_STATUS,
            content=SetDeviceStatus(status))   -> 80 + 1 = 81 bytes
"""

from __future__ import annotations

import logging
import socket
import sys
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "protocol"))

from protocol import ContentType, Message, SetDeviceStatus  # Waseem's protocol

try:
    from server.HttpServer import config
except ImportError:
    import config  # type: ignore

logger = logging.getLogger(__name__)

HUB_NAME = "HUB"


def hub_addresses() -> set[str]:
    """
    IP addresses of this computer. Simulated nodes running on the hub's own
    machine report the hub's address, and a command sent there would arrive
    back at the hub's own receiver instead of at a node.
    """
    addresses = {"127.0.0.1", "0.0.0.0", "::1", "localhost"}
    try:
        addresses.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return addresses


def encode_set_status(status: int) -> bytes:
    """Encode a SetDeviceStatus command exactly as the firmware expects it."""
    message = Message(
        device_name=HUB_NAME,
        mac_address=0,
        is_encrypted=0,
        content_type=ContentType.SET_DEVICE_STATUS,
        content=SetDeviceStatus(status=int(status)),
    )
    return message.to_bytes()


class CommandSender:
    """Subscribe to command.send and transmit each command to the right node."""

    def __init__(
        self,
        bus: Any,
        lookup_ip: Callable[[str], str | None],
        transport: Any,
        port: int = config.UDP_PORT,
        own_addresses: set[str] | None = None,
    ) -> None:
        self.bus = bus
        self.lookup_ip = lookup_ip      # MAC -> last known IP (from the node registry)
        self.transport = transport      # the receiver's UDP socket, reused for sending
        self.port = port
        self.own_addresses = hub_addresses() if own_addresses is None else set(own_addresses)
        self.sent: list[dict[str, Any]] = []      # log of commands sent (for tests and the report)
        self.skipped: list[dict[str, Any]] = []   # commands that could not be sent
        bus.subscribe("command.send", self.on_command)

    def on_command(self, command: dict[str, Any]) -> None:
        if not isinstance(command, dict):
            return
        if command.get("command") != config.COMMAND_SET_DEVICE_STATUS:
            self.skipped.append({**command, "why": "unknown command"})
            return

        mac = str(command.get("mac", "")).strip().upper()
        ip = self.lookup_ip(mac)
        if not ip:
            # the node has never reported, so the hub does not know where it is
            self.skipped.append({**command, "why": "no IP address known"})
            logger.info("Cannot send status %s to %s: no IP known yet", command.get("value"), mac)
            return

        if ip in self.own_addresses or ip.startswith("127."):
            # a simulated node on the hub's own computer: it cannot receive commands
            self.skipped.append({**command, "why": "address is the hub itself"})
            return

        packet = encode_set_status(command["value"])
        try:
            self.transport.sendto(packet, (ip, self.port))
        except OSError as error:
            self.skipped.append({**command, "why": str(error)})
            logger.warning("Sending status to %s (%s) failed: %s", mac, ip, error)
            return

        self.sent.append({"mac": mac, "ip": ip, "status": int(command["value"])})
        logger.info("Sent status %s to %s at %s", command["value"], mac, ip)

    def close(self) -> None:
        self.bus.unsubscribe("command.send", self.on_command)
        
