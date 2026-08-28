# ESP Wi-Fi Configurator & Temperature/Humidity Logger Utility

A lightweight, high-performance Windows desktop application and suite designed to configure ESP8266 & ESP32 devices with Wi-Fi credentials using Espressif's **SmartConfig (ESP-Touch v1 & v2)** protocol, completely replacing the need for the unapproved Android APK (`esptouch-v2.4.0.apk`).

Included with this utility is direct integration for **Temperature & Humidity Data Loggers**, providing instant device discovery, connection verification, and live sensor monitoring.

---

## Key Features

1. **Native Windows Desktop GUI & Standalone Executable**:
   - Modern dark-themed user interface (`gui_app.py`).
   - 1-Click build script (`build_windows_exe.bat`) to compile a single standalone `ESP_WiFi_Configurator.exe` requiring **zero Python installation** on client machines.

2. **100% Pure-Python ESP-Touch Engine**:
   - Accurately generates Guide Codes (preamble) and Datum/Data Codes with standard **CRC-8/MAXIM** checksums.
   - Dual broadcast (`255.255.255.255`) and multicast (`234.x.x.x`) transmission over UDP port `7001`.

3. **Real-Time Device Acknowledgment & Discovery**:
   - Concurrently listens on UDP port `18266` and `7001` for the ESP device's connection acknowledgment packet.
   - Captures and displays the device's **Assigned IP Address**, **MAC Address (BSSID)**, and connection latency in real-time.

4. **Temperature & Humidity Logger Integration**:
   - **Automated Probe**: Queries the connected ESP logger on standard REST endpoints (`/data`, `/api/sensor`, `/readings`, `/metrics`, `/status`, `/`).
   - **Live Telemetry Dashboard**: Displays real-time Temperature (°C / °F), Relative Humidity (% RH), device name, and uptime.
   - **Continuous Monitor**: Real-time polling mode for monitoring temperature and humidity trends.

5. **Multi-Interface Support**:
   - **Desktop GUI**: `python gui_app.py` or `ESP_WiFi_Configurator.exe`.
   - **Web Interface**: `python web_app.py` (accessible at `http://localhost:8080`).
   - **Command-Line Interface (CLI)**: `python cli.py --ssid "WiFi_Name" --password "WiFi_Pass"`.

---

## File Structure

```
Router Configuration/
├── esptouch_protocol.py     # Pure-Python ESP-Touch engine (CRC8, packet generators, broadcaster, listener)
├── network_utils.py         # Network adapter and connected Wi-Fi SSID auto-discovery
├── logger_probe.py          # Temperature & Humidity sensor probe and continuous monitor
├── gui_app.py               # Modern Desktop GUI Application (Tkinter/TTK)
├── web_app.py               # Embedded Web Server & Responsive Dashboard (http://localhost:8080)
├── cli.py                   # Scriptable command-line interface tool
├── build_exe.py             # PyInstaller packaging configuration
├── build_windows_exe.bat    # 1-Click Windows batch script to build standalone .exe
├── test_esptouch.py         # Automated unit test suite
├── requirements.txt         # Dependency manifest
├── USER_GUIDE.md            # Detailed step-by-step user manual
└── esptouch-v2.4.0.apk       # Original reference Android APK
```

---

## Quick Start Guide

### Option 1: Run the Desktop GUI App

```bash
python gui_app.py
```
*(On Windows, you can simply double click `gui_app.py` or the compiled `.exe`)*

1. Click **Auto-Detect** to automatically load your connected 2.4 GHz Wi-Fi SSID.
2. Enter your Wi-Fi password.
3. Put your ESP device / Temperature Logger into **SmartConfig** or **Setup mode**.
4. Click **Start Wi-Fi Configuration**.
5. Once configured, the device IP and MAC will appear under **Discovered Devices**.
6. Click **Open in Logger Monitor** to view live temperature and humidity readings!

---

### Option 2: Build Standalone Windows `.exe`

Double-click `build_windows_exe.bat` or run:
```bash
python build_exe.py
```
The standalone executable will be created at `dist\ESP_WiFi_Configurator.exe`.

---

### Option 3: Run the Web Dashboard

```bash
python web_app.py
```
Open your browser to `http://localhost:8080` to configure devices and view live telemetry.

---

### Option 4: Command-Line (Headless / Automated Scripting)

```bash
python cli.py -s "MyHomeWiFi" -p "SecretPassword" --probe
```

---

## Running the Automated Test Suite

```bash
python test_esptouch.py
```
Verifies CRC-8/MAXIM calculation, packet length encoding, datum serialization, mock ESP handshake listener, and logger parser.
