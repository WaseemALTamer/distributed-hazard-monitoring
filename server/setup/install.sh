#!/usr/bin/env bash
# WP1: Raspberry Pi 3 B+ Automated Setup Script for HazardHub
# Usage:
#   bash server/setup/install.sh
# or:
#   HOTSPOT_PASSWORD='<team-password>' bash server/setup/install.sh
# (Never commit HOTSPOT_PASSWORD to Git.)

set -euo pipefail

SSID="${HOTSPOT_SSID:-HazardHub}"
WIFI_IFACE="${WIFI_IFACE:-wlan0}"
WIFI_CHANNEL="${WIFI_CHANNEL:-6}"
HUB_PORT="${HUB_PORT:-8000}"
HUB_USER="${SUDO_USER:-$(whoami)}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
VENV_DIR="${REPO_DIR}/.venv"
DATA_DIR="${REPO_DIR}/data"
SERVICE_SRC="${SCRIPT_DIR}/hub.service"
SERVICE_DST="/etc/systemd/system/hub.service"

echo "=== [1/5] Updating system packages and installing dependencies ==="
sudo apt update
sudo apt full-upgrade -y
# dnsmasq-base (not full dnsmasq) provides NetworkManager's built-in DHCP server for 10.42.0.1
sudo apt install -y git python3-venv python3-pip network-manager dnsmasq-base curl

echo "=== [2/5] Creating Python virtual environment and installing requirements ==="
mkdir -p "${DATA_DIR}"

if [ ! -d "${VENV_DIR}" ]; then
    python3 -m venv "${VENV_DIR}"
fi

"${VENV_DIR}/bin/pip" install --upgrade pip

if [ -s "${REPO_DIR}/server/requirements.txt" ]; then
    "${VENV_DIR}/bin/pip" install --prefer-binary -r "${REPO_DIR}/server/requirements.txt"
else
    echo "Notice: server/requirements.txt is missing or empty; installing default FastAPI/Uvicorn stack..."
    "${VENV_DIR}/bin/pip" install --prefer-binary fastapi "uvicorn[standard]" pydantic
fi

# Ensure repo runtime directories stay owned by HUB_USER if script was invoked via sudo
if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    chown -R "${HUB_USER}:${HUB_USER}" "${VENV_DIR}" "${DATA_DIR}"
fi

echo "=== [3/5] Installing, enabling, and verifying systemd service (hub.service) ==="
TMP_SERVICE="$(mktemp)"
sed \
    -e "s|__HUB_USER__|${HUB_USER}|g" \
    -e "s|__REPO_DIR__|${REPO_DIR}|g" \
    -e "s|__HUB_PORT__|${HUB_PORT}|g" \
    "${SERVICE_SRC}" > "${TMP_SERVICE}"

sudo cp "${TMP_SERVICE}" "${SERVICE_DST}"
rm -f "${TMP_SERVICE}"

sudo systemctl daemon-reload
sudo systemctl enable hub
sudo systemctl restart hub

echo "Waiting for HazardHub HTTP server on http://127.0.0.1:${HUB_PORT} ..."
HUB_READY=0
for _ in $(seq 1 15); do
    if curl -fsS "http://127.0.0.1:${HUB_PORT}/" >/dev/null 2>&1; then
        HUB_READY=1
        break
    fi
    sleep 1
done

sudo systemctl status hub --no-pager || true
if [ "${HUB_READY}" -eq 1 ]; then
    echo "Verified: HazardHub is responding on port ${HUB_PORT}."
else
    echo "Warning: HazardHub did not respond within 15 s. Check logs with: journalctl -u hub -n 50 --no-pager" >&2
fi

echo "=== [4/5] Creating 2.4 GHz Wi-Fi Hotspot profile (${SSID}) ==="
# Keep the hotspot password out of Git; read from env or prompt interactively.
if [ -z "${HOTSPOT_PASSWORD:-}" ]; then
    read -r -s -p "Enter Wi-Fi hotspot password for '${SSID}' (min 8 chars): " HOTSPOT_PASSWORD
    echo ""
fi

if [ "${#HOTSPOT_PASSWORD}" -lt 8 ]; then
    echo "Error: Wi-Fi hotspot password must be at least 8 characters." >&2
    exit 1
fi

sudo rfkill unblock wifi || true
sudo systemctl enable --now NetworkManager

# Remove any existing Hotspot profile to keep the script idempotent on rebuilds
if sudo nmcli connection show "Hotspot" >/dev/null 2>&1; then
    sudo nmcli connection delete "Hotspot"
fi

# Save the complete 2.4 GHz WPA2-PSK profile to disk BEFORE activating it, so an SSH
# disconnect over Wi-Fi can never leave the hotspot half-configured.
sudo nmcli connection add \
    type wifi \
    ifname "${WIFI_IFACE}" \
    con-name "Hotspot" \
    autoconnect no \
    ssid "${SSID}" \
    mode ap

sudo nmcli connection modify "Hotspot" \
    802-11-wireless.band bg \
    802-11-wireless.channel "${WIFI_CHANNEL}" \
    ipv4.method shared \
    ipv4.addresses 10.42.0.1/24 \
    ipv6.method ignore \
    wifi-sec.key-mgmt wpa-psk \
    wifi-sec.proto rsn \
    wifi-sec.pairwise ccmp \
    wifi-sec.group ccmp \
    wifi-sec.psk "${HOTSPOT_PASSWORD}" \
    connection.autoconnect yes \
    connection.autoconnect-priority 100

echo "=== [5/5] Activating Hotspot (${SSID}) ==="
echo "Switching ${WIFI_IFACE} to 2.4 GHz AP mode (10.42.0.1)."
echo "If you are connected via Wi-Fi SSH, your session will disconnect now — that is expected."
echo "Wait ~15 seconds, join Wi-Fi '${SSID}', and open:"
echo "  http://10.42.0.1:${HUB_PORT}"
echo "To SSH back into the Pi over the hotspot:"
echo "  ssh ${HUB_USER}@10.42.0.1"
echo "(Plug in Ethernet or run 'sudo nmcli connection up preconfigured' if you need internet again.)"

# Ignore SIGHUP so SSH closing mid-switch cannot abort activation
trap '' HUP
sudo nmcli connection up "Hotspot"

ip addr show "${WIFI_IFACE}"
echo "Setup complete!"
