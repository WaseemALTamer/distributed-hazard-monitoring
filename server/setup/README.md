# WP1: Raspberry Pi Platform Setup (`HazardHub`)

This folder contains the `systemd` service definition and automated installer to turn a Raspberry Pi 3 B+ into the standalone **HazardHub** 2.4 GHz Wi-Fi access point and web server (`http://10.42.0.1:8000`).

> **Security Note:** Never commit the Wi-Fi hotspot password to Git. `install.sh` reads `HOTSPOT_PASSWORD` from the environment or prompts for it interactively. Share the password with the team privately.

---

## 1. Hardware Checklist
- Raspberry Pi 3 B+ (with fan fitted when available)
- microSD card (16 GB or 32 GB) + SD adapter / card reader
- 5V / 2.5A micro-USB power supply

---

## 2. Flashing the SD Card
1. Insert the microSD card into a laptop (check the lock switch on the side of an SD adapter is slid **UP / unlocked**).
2. Open **Raspberry Pi Imager** (v2.x) and follow the steps:
   - **Device:** `Raspberry Pi 3`
   - **OS:** `Raspberry Pi OS (other)` → **`Raspberry Pi OS Lite (64-bit)`**
   - **Storage:** select your microSD card
   - **Hostname:** `hazardhub`
   - **Localisation:** `Europe/London`, keyboard `gb`
   - **User:** set your Pi username and password
   - **Wi-Fi:** enter your home Wi-Fi or phone hotspot credentials *(used only for the initial package download and `git clone`)*, country `GB`
   - **Remote access:** enable **SSH** (Use password authentication)
3. Write and verify the card (this erases any previous contents on the SD card).
4. Slide the microSD card into the Raspberry Pi 3 B+ and power it on (wait ~1–2 minutes on first boot).

---

## 3. First Boot & Installation
1. With your laptop on the same Wi-Fi/hotspot as the Pi, SSH in:
   ```bash
   ssh <username>@hazardhub.local
   ```
2. Install `git` and clone the repository:
   ```bash
   sudo apt update && sudo apt install -y git
   git clone https://github.com/WaseemALTamer/distributed-hazard-monitoring.git
   cd distributed-hazard-monitoring
   ```
   *(If running from a feature/integration branch prior to merging into `main`, switch to it first, e.g. `git checkout integration/full-system`.)*
3. Run the automated setup script (do this last, as switching `wlan0` into hotspot mode disconnects upstream Wi-Fi):
   ```bash
   bash server/setup/install.sh
   ```
   *(Enter the team's hotspot password when prompted, or pass `HOTSPOT_PASSWORD='<password>'`.)*
4. When Step 5 activates `HazardHub`, your Wi-Fi SSH session will disconnect. Wait ~15 seconds, join the **`HazardHub`** Wi-Fi network from your laptop or phone, and open **`http://10.42.0.1:8000`** (or SSH back in via `ssh <username>@10.42.0.1`).

---

## 4. What `install.sh` Does
1. Updates Raspberry Pi OS (`apt update && apt full-upgrade -y`) and installs `git`, `python3-venv`, `python3-pip`, `network-manager`, `dnsmasq-base`, and `curl`.
2. Creates `.venv` and `data/` in the repository root and installs dependencies from `server/requirements.txt` (using `--prefer-binary` for 1 GB RAM safety).
3. Populates `__HUB_USER__`, `__REPO_DIR__`, and `__HUB_PORT__` in `server/setup/hub.service`, copies it to `/etc/systemd/system/hub.service`, enables it on boot (`Restart=always`, `UDP_PORT=39394`), and verifies HTTP responses on port `8000` before touching Wi-Fi.
4. Saves the complete **2.4 GHz WPA2-PSK** `HazardHub` hotspot profile (`802-11-wireless.band bg`, channel 6, static `10.42.0.1/24` with DHCP via `ipv4.method shared`, `connection.autoconnect yes`, `connection.autoconnect-priority 100`) so ESP32 nodes can join and cold boots always bring up `HazardHub` ahead of the setup Wi-Fi.
5. Activates the `Hotspot` connection cleanly with `SIGHUP` ignored so an SSH disconnect cannot interrupt activation.

> **Tip (Getting Internet Back Later):** Plug in Ethernet, or temporarily switch back to your initial Wi-Fi with `sudo nmcli connection up preconfigured` (and switch back to the hotspot with `sudo nmcli connection up Hotspot`).

---

## 5. Verification & Physical Pi Test Log

Run the following checks once connected to **`HazardHub`** Wi-Fi and record the dated results below for the report:

- **Verify Hotspot IP (`10.42.0.1`):**
  ```bash
  ip addr show wlan0
  ```
- **Verify Service Status (and logs if needed):**
  ```bash
  sudo systemctl status hub --no-pager
  journalctl -u hub -n 50 --no-pager
  ```
- **Verify Dashboard Access:**
  Join `HazardHub` on a phone or laptop and open `http://10.42.0.1:8000`.
- **Verify Cold-Boot Time (target: < 2 minutes headless):**
  Run `sudo shutdown -h now`, unplug power, wait 1 minute, plug power back in, and time until `HazardHub` and `http://10.42.0.1:8000` are live.
- **Verify Cold-Boot Clock Behaviour (no RTC battery on Pi):**
  Right after the offline cold boot, SSH to `10.42.0.1` and run:
  ```bash
  timedatectl
  ```
  *(Report the post-reboot time/clock behaviour to Huzair.)*
- **Verify Thermal Performance (after 30 minutes running):**
  ```bash
  vcgencmd measure_temp
  ```

### Test Log

| Test | Date | Result / Notes |
| :--- | :--- | :--- |
| Cold boot test (hotspot + page live within 2 min) | 2026-12-09 | **PASS** — `HazardHub` 2.4 GHz Wi-Fi live in **40.59 s** from power-on (target `< 120 s`); Monitoring Dashboard verified live at `http://10.42.0.1:8000` over `HazardHub` Wi-Fi |
| Clean SD re-flash & rebuild from this guide | YYYY-MM-DD | *Pending final rebuild pass* |
| 30-minute temperature check (`vcgencmd measure_temp`) | 2026-12-09 | **PASS** — **36.5 °C** at cold boot → **41.9 °C** after 30 min running (+5.4 °C, well below throttling limits) |
| Cold-boot `timedatectl` clock check | 2026-12-09 | **Recorded** — reported `13:43:51` vs actual `13:48:53` (**5 min 2 s behind** real time; Pi has no RTC battery so clock pauses while powered off without internet/NTP) |
