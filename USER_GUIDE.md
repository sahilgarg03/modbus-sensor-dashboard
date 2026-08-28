# ZENACA &bull; AW5145W Smart Monitor Platform

## Overview
**ZENACA AW5145W Smart Monitor** is an enterprise-grade web and desktop platform designed for monitoring single or multiple AW5145W Temperature & Humidity loggers (scalable up to 100+ devices). It replaces legacy mobile configuration apps with a reliable, standalone desktop & web utility featuring **Modbus TCP (Port 502)** telemetry, **2-Level Automated Email Escalation**, per-device threshold limits, and **dynamic UI rendering** with 3 color palettes and solar daylight auto-adaptation.

---

## Key Features

### 1. Dynamic Multi-Device Dashboard
- **Scale from 1 to 100+ Devices**: The grid dynamically renders ONLY configured devices — if only 1 device is connected, the UI presents an elegant full-card telemetry view without empty slots.
- **Summary KPI Tiles**: Active devices count, online health, Level 2 critical alarms, Level 1 warnings, and real-time average temperature and humidity across all zones.
- **Live 1-Second Telemetry**: Continuous streaming with sub-50ms latency.
- **Live Sparkline Trendlines**: 15-point real-time trendlines embedded directly inside every device card.
- **Zone & Location Filtering**: Filter devices by room/zone (e.g. *Server Room A*, *Cold Storage*, *Warehouse B*).

### 2. Isolated Wi-Fi Provisioning (Bottom Sidebar)
- **Tucked Neatly at the Bottom of the Sidebar**: Situated out of the way so it does not clutter daily monitoring operations.
- **ESP-Touch / SmartConfig UDP Engine**: Pure Python byte-exact implementation capable of provisioning unconfigured ESP devices directly from your PC.
- **Subnet LAN Scanner**: Rapidly scans the local `/24` subnet and automatically discovers responsive ESP devices.

### 3. 3-Tier Threshold Limits & Alarm Management
- Configure individual thresholds for each sensor device:
  - **Temperature (°C)**: Critical Min Limit, Warning Low, Warning High, Critical Max Limit.
  - **Relative Humidity (% RH)**: Critical Min Limit, Warning Low, Warning High, Critical Max Limit.
- **3-Tier Visual Status Indicators**:
  - 🟢 **Within Limits (Normal)**: Green status badge and safe operating highlight.
  - 🟡 **Warning**: Amber/yellow status badge with buffer zone highlight.
  - 🔴 **Out of Limits**: Pulsing red neon border and critical breach alert.
  - ⚪ **Offline**: Device unreachable.
- **Interactive Status Filtering**: Filter devices by All Statuses, Within Limits, Warning, Out of Limits, or Offline, or click any top KPI tile for instant filtering.

### 4. 2-Level Automated Email Escalation
- **Level 1 Alert (Immediate)**: Instantly dispatches rich HTML email alerts to designated field operators/technicians upon threshold breach.
- **Level 2 Escalation (Supervisors)**: If an alarm remains unacknowledged past a configurable duration (e.g. 5, 10, 15, or 30 minutes), the system automatically escalates the incident and notifies senior supervisors and emergency contacts.
- **Auto-Resolution**: Automatically marks incidents as resolved when sensor values return to normal and logs recovery timestamps.
- **SMTP Compatibility**: Supports Gmail, Outlook, Amazon SES, and custom corporate mail servers with TLS/SSL encryption and a **"Send Test Email"** button.

### 5. 3 Curated Themes & Daylight Auto-Switch
- **Theme 1: Cyberpunk Dark**: Deep obsidian background with violet and cyan neon accents.
- **Theme 2: Slate Glass**: Charcoal frosted-glass styling with teal and warm amber highlights.
- **Theme 3: Industrial Clean Light**: Crisp platinum background with deep ocean blue accents.
- **Daylight Auto-Switch Mode**: Automatically toggles to Clean Light during daytime hours (06:00 to 18:30) and transitions to Cyberpunk/Slate Dark at night.

### 6. Wi-Fi Routers & Multi-Subnet Configuration Manager
- **Multi-Router Definition**: Register multiple Wi-Fi routers and subnet ranges (e.g. `192.168.0.x`, `192.168.29.x`, `192.168.1.x`) across your facility.
- **Cross-Subnet Multi-Scanner**: Concurrently scans all defined router subnets and auto-discovers active Modbus TCP (Port 502) and HTTP ESP loggers with 1-click registration.
- **Real-Time Network Detection & Subnet Mismatch Advisory**: Detects the laptop's currently connected Wi-Fi network and alerts you if your laptop switches to a different subnet from your devices.
- **SmartConfig Router Presets**: Save Wi-Fi credentials for each router for instant 1-click provisioning.

### 7. Customer Site Roaming & Area Wi-Fi Auto-Discovery
- **Physical Area Wi-Fi Scanner**: Click **"📡 Scan Area Wi-Fi"** inside the Wi-Fi Setup modal or desktop app to detect all available 2.4 GHz wireless networks in the customer's area. Select the customer's SSID from the dropdown to auto-populate credentials.
- **1-Click Customer Subnet Auto-Discovery**: When bringing your PC to a new customer facility, the app automatically detects the new customer subnet (e.g. `192.168.1.x`) and displays the **🌐 Customer Wi-Fi Detected** banner.
- **Instant Device Adoption**: Click **"🔍 1-Click Auto-Discover Devices"** to sweep the customer subnet (1-254) on Modbus TCP (Port 502). The wizard tests live temperature and humidity readings from every responsive sensor and offers 1-click **"✓ Adopt All & Start Live Polling"** or **"🔄 Rebind Offline Devices to Found IPs"** so telemetry transmits to your PC immediately without manual reconfiguration.
- **Multi-Timeframe Analytics**: View historical graphs across flexible intervals (**15m**, **1h**, **4h**, **8h**, **12h**, **24h**, **48h**, **7d**, **30d**) with live summary statistics and filtered CSV data export.

---

## Accessing the Platform

1. **Web Dashboard**: Open `http://localhost:8080` in your web browser.
2. **Desktop GUI App**: Run `python gui_app.py` or double-click `build_windows_exe.bat` to launch the native desktop application.
3. **Rest API & Telemetry**:
   - `GET /api/telemetry/live`: Real-time JSON telemetry stream for all devices.
   - `GET /api/network/scan-wifi-networks`: List visible area Wi-Fi networks.
   - `POST /api/network/scan-active-subnet`: Sweep customer subnet and probe sensors.
   - `POST /api/network/adopt-devices`: 1-click connect and poll discovered sensors.
   - `GET /api/telemetry/history?hours=24`: Historical telemetry for Chart.js graphing.
   - `GET /api/telemetry/export-csv?hours=24`: Download timestamped CSV export.

---

## REST API Reference

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/telemetry/live` | `GET` | Live multi-device telemetry, status, sparklines, and active alarms |
| `/api/devices` | `GET` | List all registered devices and threshold configurations |
| `/api/devices/save` | `POST` | Add or update a device with custom Min/Max thresholds |
| `/api/devices/delete` | `POST` | Remove a device by ID |
| `/api/alarms` | `GET` | Active incident queue and historical alarm log |
| `/api/alarms/ack` | `POST` | Acknowledge an active alarm incident |
| `/api/escalation/config` | `GET` | Fetch 2-level escalation recipients and SMTP settings |
| `/api/escalation/save` | `POST` | Save 2-level escalation tiers, delay timers, and SMTP credentials |
| `/api/escalation/test-email` | `POST` | Dispatch a test alert email |
| `/api/telemetry/export-csv` | `GET` | Download full 7-day historical telemetry as CSV |
| `/api/wifi/start` | `POST` | Start SmartConfig Wi-Fi UDP broadcast |
| `/api/wifi/scan-lan` | `POST` | Trigger subnet ARP and Modbus scan |
