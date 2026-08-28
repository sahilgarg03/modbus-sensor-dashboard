"""
Enterprise Multi-Device IoT Web Application & Dashboard
Embedded multi-threaded server on http://localhost:8080.
Features dynamic multi-device monitoring, bottom-sidebar Wi-Fi provisioning,
per-device threshold limits, 2-level email escalation engine, and 3 color themes + daylight auto-mode.
"""

import http.server
import json
import socketserver
import threading
import time
import urllib.parse
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime

import storage_db
import logger_probe
import network_utils
import esptouch_protocol
from alarm_engine import AlarmEngine, send_smtp_email
from multi_device_poller import MultiDevicePoller
from backup_engine import BackupEngine

# Initialize Global Services
alarm_engine = AlarmEngine()
poller = MultiDevicePoller(alarm_engine=alarm_engine, poll_interval_sec=1.0)
backup_engine = BackupEngine()

# Wi-Fi Provisioning Global State
wifi_state: Dict[str, Any] = {
    "is_configuring": False,
    "is_scanning": False,
    "elapsed_seconds": 0,
    "timeout_seconds": 120,
    "target_ssid": "",
    "target_broadcast_ip": "",
    "packets_sent": 0,
    "discovered_devices": [],
    "logs": [],
    "broadcaster": None,
    "listener": None
}


def add_wifi_log(msg: str):
    timestamp = time.strftime("%H:%M:%S")
    entry = f"[{timestamp}] {msg}"
    wifi_state["logs"].append(entry)
    if len(wifi_state["logs"]) > 60:
        wifi_state["logs"].pop(0)


def start_wifi_provisioning(ssid: str, password: str, host_ip: Optional[str], timeout: int = 120):
    if wifi_state["is_configuring"]:
        return

    wifi_state["is_configuring"] = True
    wifi_state["elapsed_seconds"] = 0
    wifi_state["timeout_seconds"] = timeout
    wifi_state["target_ssid"] = ssid
    wifi_state["discovered_devices"] = []
    
    broadcast_ip = network_utils.calculate_broadcast_ip(host_ip) if host_ip else "255.255.255.255"
    wifi_state["target_broadcast_ip"] = broadcast_ip

    add_wifi_log(f"🚀 Initialized ESP-Touch SmartConfig engine for SSID: '{ssid}'")
    add_wifi_log(f"📡 Target Broadcast: {broadcast_ip}:7001 (UDP Broadcast + Multicast)")
    add_wifi_log(f"👂 Listening on UDP Port 18266 for ESP confirmation beacons...")

    def on_device_found(dev: Dict[str, Any]):
        ip = dev.get("ip")
        mac = dev.get("bssid")
        add_wifi_log(f"🎉 SUCCESS: Device Connected & Joined Wi-Fi! IP: {ip}, MAC: {mac}")
        if not any(d.get("ip") == ip for d in wifi_state["discovered_devices"]):
            wifi_state["discovered_devices"].append(dev)
            # Auto-register to database if not exists
            existing = [d for d in storage_db.get_all_devices() if d["ip"] == ip]
            if not existing:
                storage_db.add_device(f"ESP Logger ({ip.split('.')[-1]})", ip, "Main Area", "modbus", 502, 1)

    listener = esptouch_protocol.EsptouchListener(on_device_found=on_device_found, host_ip=host_ip)
    listener.start()
    wifi_state["listener"] = listener

    broadcaster = esptouch_protocol.EsptouchBroadcaster(
        ssid=ssid, password=password, host_ip=host_ip,
        broadcast_ip=broadcast_ip, use_broadcast=True, use_multicast=True
    )
    broadcaster.start(timeout_sec=timeout)
    wifi_state["broadcaster"] = broadcaster

    def timer_worker():
        start = time.time()
        last_log_sec = 0
        while wifi_state["is_configuring"]:
            elapsed = int(time.time() - start)
            wifi_state["elapsed_seconds"] = elapsed
            if wifi_state["broadcaster"]:
                wifi_state["packets_sent"] = wifi_state["broadcaster"].packets_sent

            if elapsed > 0 and elapsed % 5 == 0 and elapsed != last_log_sec:
                last_log_sec = elapsed
                add_wifi_log(f"📡 Broadcasting Wi-Fi packets... {wifi_state.get('packets_sent', 0)} sent ({elapsed}s / {timeout}s)")

            if elapsed >= timeout:
                add_wifi_log(f"⏱️ Broadcasting reached {timeout}s timeout.")
                stop_wifi_provisioning()
                break
            time.sleep(0.5)

    threading.Thread(target=timer_worker, daemon=True).start()


def stop_wifi_provisioning():
    wifi_state["is_configuring"] = False
    if wifi_state["broadcaster"]:
        wifi_state["packets_sent"] = wifi_state["broadcaster"].packets_sent
        wifi_state["broadcaster"].stop()
        wifi_state["broadcaster"] = None
    if wifi_state["listener"]:
        wifi_state["listener"].stop()
        wifi_state["listener"] = None
    add_wifi_log("⏹️ Wi-Fi provisioning stopped.")


def get_wifi_status_data() -> Dict[str, Any]:
    packets = 0
    if wifi_state.get("broadcaster"):
        packets = wifi_state["broadcaster"].packets_sent
    else:
        packets = wifi_state.get("packets_sent", 0)

    elapsed = wifi_state.get("elapsed_seconds", 0)
    timeout = wifi_state.get("timeout_seconds", 120)
    remaining = max(0, timeout - elapsed)
    pct = min(100, int((elapsed / max(1, timeout)) * 100)) if wifi_state.get("is_configuring") else (100 if elapsed > 0 else 0)

    return {
        "is_configuring": wifi_state.get("is_configuring", False),
        "is_scanning": wifi_state.get("is_scanning", False),
        "elapsed_seconds": elapsed,
        "timeout_seconds": timeout,
        "remaining_seconds": remaining,
        "progress_pct": pct,
        "packets_sent": packets,
        "target_ssid": wifi_state.get("target_ssid", ""),
        "target_broadcast_ip": wifi_state.get("target_broadcast_ip", ""),
        "discovered_devices": wifi_state.get("discovered_devices", []),
        "logs": wifi_state.get("logs", [])[-35:]
    }


def run_subnet_scan():
    if wifi_state["is_scanning"]:
        return
    wifi_state["is_scanning"] = True
    add_wifi_log("🔍 Scanning local network for connected ESP devices...")

    local_ip = network_utils.get_default_local_ip()

    def on_found(dev):
        ip = dev.get("ip")
        bssid = dev.get("bssid", "ESP Modbus Logger")
        add_wifi_log(f"Found active device on LAN: {ip} ({bssid})")
        if not any(d.get("ip") == ip for d in wifi_state["discovered_devices"]):
            wifi_state["discovered_devices"].append(dev)
            existing = [d for d in storage_db.get_all_devices() if d["ip"] == ip]
            if not existing:
                storage_db.add_device(f"ESP Device ({ip.split('.')[-1]})", ip, "Main Area", "modbus", 502, 1)

    def scan_worker():
        logger_probe.scan_subnet_for_esp(local_ip, on_device_found=on_found)
        wifi_state["is_scanning"] = False
        add_wifi_log(f"Subnet scan completed. Total devices found: {len(wifi_state['discovered_devices'])}")

    threading.Thread(target=scan_worker, daemon=True).start()


HTML_SPA_DASHBOARD = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ZENACA &bull; AW5145W Smart Monitor</title>
    <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700;800;900&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            /* Theme 1: Cyberpunk Dark (Default) */
            --bg-base: #0a0d14;
            --bg-sidebar: #0f131f;
            --bg-card: rgba(22, 27, 46, 0.85);
            --bg-card-hover: rgba(30, 37, 62, 0.95);
            --bg-input: #121726;
            --border: rgba(255, 255, 255, 0.08);
            --border-highlight: rgba(108, 92, 231, 0.4);
            --text-main: #f8fafc;
            --text-muted: #8e9bb2;
            --accent: #6c5ce7;
            --accent-hover: #5b4bc4;
            --accent-cyan: #00cec9;
            --accent-green: #00b894;
            --accent-warn: #fdcb6e;
            --accent-danger: #ff4757;
            --card-shadow: 0 8px 32px rgba(0, 0, 0, 0.35);
        }

        /* Theme 2: Slate Glass */
        [data-theme="slate"] {
            --bg-base: #0f172a;
            --bg-sidebar: #1e293b;
            --bg-card: rgba(30, 41, 59, 0.85);
            --bg-card-hover: rgba(51, 65, 85, 0.95);
            --bg-input: #0f172a;
            --border: rgba(255, 255, 255, 0.1);
            --border-highlight: rgba(14, 165, 233, 0.4);
            --text-main: #f1f5f9;
            --text-muted: #94a3b8;
            --accent: #0ea5e9;
            --accent-hover: #0284c7;
            --accent-cyan: #38bdf8;
            --accent-green: #10b981;
            --accent-warn: #f59e0b;
            --accent-danger: #ef4444;
            --card-shadow: 0 8px 32px rgba(0, 0, 0, 0.4);
        }

        /* Theme 3: Industrial Clean Light */
        [data-theme="light"] {
            --bg-base: #f1f5f9;
            --bg-sidebar: #ffffff;
            --bg-card: #ffffff;
            --bg-card-hover: #f8fafc;
            --bg-input: #f1f5f9;
            --border: #e2e8f0;
            --border-highlight: rgba(37, 99, 235, 0.4);
            --text-main: #0f172a;
            --text-muted: #64748b;
            --accent: #2563eb;
            --accent-hover: #1d4ed8;
            --accent-cyan: #0284c7;
            --accent-green: #059669;
            --accent-warn: #d97706;
            --accent-danger: #dc2626;
            --card-shadow: 0 4px 20px rgba(0, 0, 0, 0.06);
        }

        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: 'Outfit', sans-serif;
            background-color: var(--bg-base);
            color: var(--text-main);
            min-height: 100vh;
            display: flex;
            overflow-x: hidden;
            transition: background 0.3s, color 0.3s;
        }

        /* --- Sidebar Navigation --- */
        aside {
            width: 280px;
            background: var(--bg-sidebar);
            border-right: 1px solid var(--border);
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            height: 100vh;
            position: sticky;
            top: 0;
            z-index: 100;
            padding: 20px 16px;
            transition: background 0.3s, border-color 0.3s;
        }
        .logo-area { display: flex; align-items: center; gap: 12px; padding: 0 8px 20px 8px; border-bottom: 1px solid var(--border); }
        .logo-icon { width: 38px; height: 38px; border-radius: 10px; background: linear-gradient(135deg, #ff4757, #c0392b); display: flex; align-items: center; justify-content: center; font-size: 20px; color: #fff; }
        .logo-text { font-size: 18px; font-weight: 800; letter-spacing: -0.5px; color: #ff4757; }
        .logo-text span { color: #ff6b81; font-weight: 800; }
        .nav-links { margin-top: 18px; display: flex; flex-direction: column; gap: 6px; }
        .nav-item {
            display: flex; align-items: center; gap: 12px; padding: 12px 14px;
            border-radius: 10px; font-size: 14px; font-weight: 600; color: var(--text-muted);
            cursor: pointer; transition: all 0.2s; text-decoration: none;
        }
        .nav-item:hover { background: rgba(255, 255, 255, 0.04); color: var(--text-main); }
        .nav-item.active { background: var(--accent); color: #ffffff; box-shadow: 0 4px 16px rgba(108, 92, 231, 0.3); }
        .nav-badge { margin-left: auto; background: var(--accent-danger); color: #fff; font-size: 11px; padding: 2px 7px; border-radius: 10px; font-weight: 700; }

        /* Sidebar Bottom Section */
        .sidebar-bottom { border-top: 1px solid var(--border); padding-top: 16px; }
        .theme-section { margin-bottom: 14px; }
        .theme-title { font-size: 11px; font-weight: 700; text-transform: uppercase; color: var(--text-muted); margin-bottom: 8px; padding-left: 4px; }
        .theme-buttons { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
        .theme-btn {
            background: var(--bg-input); border: 1px solid var(--border); border-radius: 8px;
            padding: 8px 4px; font-size: 11px; font-weight: 600; color: var(--text-muted);
            cursor: pointer; text-align: center; transition: all 0.2s;
        }
        .theme-btn:hover { border-color: var(--accent); color: var(--text-main); }
        .theme-btn.active { background: var(--accent); color: #fff; border-color: var(--accent); }
        .daylight-toggle {
            display: flex; justify-content: space-between; align-items: center;
            background: var(--bg-input); border: 1px solid var(--border); border-radius: 8px;
            padding: 8px 12px; font-size: 12px; font-weight: 600; margin-top: 8px; cursor: pointer;
        }
        .wifi-config-btn {
            display: flex; align-items: center; justify-content: center; gap: 8px; width: 100%;
            background: rgba(0, 206, 201, 0.12); color: var(--accent-cyan); border: 1px dashed var(--accent-cyan);
            border-radius: 10px; padding: 12px; font-size: 13px; font-weight: 700; cursor: pointer;
            transition: all 0.2s; margin-top: 12px;
        }
        .wifi-config-btn:hover { background: var(--accent-cyan); color: #0a0d14; border-style: solid; }

        /* --- Main Layout & Content --- */
        main { flex: 1; padding: 28px 36px; height: 100vh; overflow-y: auto; }
        .top-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; }
        .page-title h1 { font-size: 24px; font-weight: 800; }
        .page-title p { font-size: 13px; color: var(--text-muted); margin-top: 4px; }
        .clock-badge { font-family: 'JetBrains Mono', monospace; font-size: 13px; font-weight: 600; background: var(--bg-card); border: 1px solid var(--border); padding: 8px 16px; border-radius: 20px; display: flex; align-items: center; gap: 8px; }
        .pulse-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--accent-green); animation: pulseDot 2s infinite; }
        @keyframes pulseDot { 0% { opacity: 0.5; } 50% { opacity: 1; transform: scale(1.2); } 100% { opacity: 0.5; } }

        /* KPI Header Summary Tiles */
        .kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 16px; margin-bottom: 28px; }
        .kpi-tile {
            background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px;
            padding: 16px 20px; box-shadow: var(--card-shadow); transition: transform 0.2s, border-color 0.2s;
        }
        .kpi-tile:hover { transform: translateY(-2px); border-color: var(--border-highlight); }
        .kpi-label { font-size: 12px; font-weight: 600; text-transform: uppercase; color: var(--text-muted); }
        .kpi-value { font-size: 28px; font-weight: 800; margin: 6px 0 2px 0; }
        .kpi-sub { font-size: 12px; color: var(--text-muted); }

        /* Filter & Action Controls Bar */
        .controls-bar { display: flex; justify-content: space-between; align-items: center; gap: 14px; margin-bottom: 22px; flex-wrap: wrap; }
        .search-box { position: relative; flex: 1; max-width: 340px; }
        .search-box input { width: 100%; background: var(--bg-card); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px 10px 36px; color: var(--text-main); font-family: inherit; font-size: 13px; outline: none; }
        .search-box input:focus { border-color: var(--accent); }
        .search-icon { position: absolute; left: 12px; top: 11px; font-size: 14px; color: var(--text-muted); }
        .filter-group { display: flex; gap: 8px; }
        select, input[type="text"], input[type="password"], input[type="number"] {
            background: var(--bg-card); border: 1px solid var(--border); border-radius: 10px;
            padding: 10px 14px; color: var(--text-main); font-family: inherit; font-size: 13px; outline: none;
        }
        select:focus, input:focus { border-color: var(--accent); }
        .btn {
            display: inline-flex; align-items: center; justify-content: center; gap: 8px;
            background: var(--accent); color: #fff; font-family: inherit; font-weight: 700;
            font-size: 13px; border: none; border-radius: 10px; padding: 10px 18px; cursor: pointer;
            transition: all 0.2s;
        }
        .btn:hover { background: var(--accent-hover); box-shadow: 0 4px 16px rgba(108, 92, 231, 0.4); }
        .btn.secondary { background: var(--bg-card); border: 1px solid var(--border); color: var(--text-main); }
        .btn.secondary:hover { border-color: var(--accent); background: var(--bg-card-hover); }
        .btn.danger { background: var(--accent-danger); }
        .btn.danger:hover { background: #e84118; }
        .btn.small { padding: 6px 12px; font-size: 12px; border-radius: 8px; }

        /* --- Dynamic Device Cards Grid --- */
        .devices-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 20px; }
        .device-card {
            background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px;
            padding: 22px; box-shadow: var(--card-shadow); position: relative; overflow: hidden;
            transition: transform 0.2s, border-color 0.2s, box-shadow 0.2s;
        }
        .device-card:hover { transform: translateY(-3px); border-color: var(--border-highlight); }
        .device-card.within-limits, .device-card.normal { border-color: rgba(0, 184, 148, 0.35); }
        .device-card.within-limits:hover, .device-card.normal:hover { border-color: var(--accent-green); box-shadow: 0 0 20px rgba(0, 184, 148, 0.2); }
        .device-card.warning { border-color: var(--accent-warn); box-shadow: 0 0 24px rgba(253, 203, 110, 0.25); animation: warnBorder 2s infinite; }
        .device-card.critical, .device-card.out_of_limit { border-color: var(--accent-danger); box-shadow: 0 0 28px rgba(255, 71, 87, 0.35); animation: alarmBorder 1.5s infinite; }
        .device-card.offline { opacity: 0.75; border-color: var(--border); }
        @keyframes alarmBorder { 0% { border-color: var(--accent-danger); } 50% { border-color: rgba(255, 71, 87, 0.3); } 100% { border-color: var(--accent-danger); } }
        @keyframes warnBorder { 0% { border-color: var(--accent-warn); } 50% { border-color: rgba(253, 203, 110, 0.3); } 100% { border-color: var(--accent-warn); } }

        .card-top { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; }
        .device-title { font-size: 16px; font-weight: 700; color: var(--text-main); }
        .device-meta { font-size: 12px; color: var(--text-muted); margin-top: 2px; font-family: 'JetBrains Mono', monospace; }
        .badge { font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 12px; text-transform: uppercase; display: inline-flex; align-items: center; gap: 4px; }
        .badge.within_limits, .badge.within-limits, .badge.normal { background: rgba(0, 184, 148, 0.15); color: var(--accent-green); border: 1px solid var(--accent-green); }
        .badge.warning { background: rgba(253, 203, 110, 0.18); color: var(--accent-warn); border: 1px solid var(--accent-warn); }
        .badge.out_of_limit, .badge.out-of-limit, .badge.critical { background: rgba(255, 71, 87, 0.2); color: var(--accent-danger); border: 1px solid var(--accent-danger); }
        .badge.offline { background: rgba(142, 155, 178, 0.15); color: var(--text-muted); border: 1px solid var(--border); }

        /* Gauges Layout */
        .gauges-row { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 16px; }
        .gauge-box {
            background: var(--bg-input); border: 1px solid var(--border); border-radius: 12px;
            padding: 14px; text-align: center; position: relative;
        }
        .gauge-label { font-size: 11px; font-weight: 700; text-transform: uppercase; color: var(--text-muted); }
        .gauge-val { font-size: 26px; font-weight: 800; color: var(--text-main); margin: 4px 0 2px 0; }
        .gauge-limit { font-size: 11px; color: var(--text-muted); }
        .gauge-box.within-limits { border-color: rgba(0, 184, 148, 0.3); }
        .gauge-box.within-limits .gauge-val { color: var(--accent-green); }
        .gauge-box.warning { border-color: var(--accent-warn); background: rgba(253, 203, 110, 0.08); }
        .gauge-box.warning .gauge-val { color: var(--accent-warn); }
        .gauge-box.breach, .gauge-box.critical, .gauge-box.out_of_limit { border-color: var(--accent-danger); background: rgba(255, 71, 87, 0.1); }
        .gauge-box.breach .gauge-val, .gauge-box.critical .gauge-val, .gauge-box.out_of_limit .gauge-val { color: var(--accent-danger); }

        /* Clickable KPI Tiles */
        .kpi-tile.clickable { cursor: pointer; user-select: none; }
        .kpi-tile.clickable:hover { border-color: var(--accent); }
        .kpi-tile.clickable:active { transform: scale(0.98); }

        /* Sparkline mini-graph */
        .sparkline-container { height: 36px; width: 100%; margin-bottom: 14px; }
        .sparkline-svg { width: 100%; height: 100%; overflow: visible; }

        /* Card Footer Actions */
        .card-footer { display: flex; justify-content: space-between; align-items: center; border-top: 1px solid var(--border); padding-top: 12px; font-size: 12px; color: var(--text-muted); }
        .card-actions { display: flex; gap: 6px; }

        /* --- Modals & Overlays --- */
        .modal-overlay {
            position: fixed; top: 0; left: 0; width: 100vw; height: 100vh;
            background: rgba(0, 0, 0, 0.7); backdrop-filter: blur(8px);
            display: flex; align-items: center; justify-content: center; z-index: 999;
            opacity: 0; pointer-events: none; transition: opacity 0.2s;
        }
        .modal-overlay.active { opacity: 1; pointer-events: auto; }
        .modal-card {
            background: var(--bg-sidebar); border: 1px solid var(--border); border-radius: 20px;
            padding: 30px; width: 95%; max-width: 580px; max-height: 90vh; overflow-y: auto;
            box-shadow: 0 16px 48px rgba(0,0,0,0.5); transform: translateY(20px); transition: transform 0.2s;
        }
        .modal-overlay.active .modal-card { transform: translateY(0); }
        .modal-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
        .modal-header h2 { font-size: 20px; font-weight: 800; }
        .form-row { margin-bottom: 16px; }
        .form-row label { display: block; font-size: 12px; font-weight: 700; color: var(--text-muted); margin-bottom: 6px; text-transform: uppercase; }
        .form-row input:not([type="checkbox"]):not([type="radio"]), .form-row select, .form-row textarea { width: 100%; }
        .form-row input[type="checkbox"], .form-row input[type="radio"] { width: auto; cursor: pointer; margin: 0; }
        .form-grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }

        /* Views management */
        .view-section { display: none; }
        .view-section.active { display: block; }

        /* Network & Subnet Banner */
        .network-badge {
            font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600;
            background: var(--bg-card); border: 1px solid var(--border);
            padding: 8px 16px; border-radius: 20px; display: flex; align-items: center; gap: 8px;
            color: var(--text-muted);
        }
        .network-badge code { color: var(--accent-cyan); }
        .subnet-banner {
            background: rgba(245, 158, 11, 0.12); border: 1px solid var(--accent-warn);
            border-radius: 14px; padding: 16px 20px; margin-bottom: 20px;
            display: flex; align-items: center; gap: 14px; box-shadow: 0 4px 20px rgba(245, 158, 11, 0.15);
        }

        /* Data Tables */
        .data-table { width: 100%; border-collapse: collapse; background: var(--bg-card); border-radius: 14px; overflow: hidden; border: 1px solid var(--border); }
        .data-table th { text-align: left; padding: 14px 18px; font-size: 12px; font-weight: 700; text-transform: uppercase; color: var(--text-muted); border-bottom: 1px solid var(--border); background: var(--bg-input); }
        .data-table td { padding: 14px 18px; font-size: 13px; border-bottom: 1px solid var(--border); }
        .data-table tr:last-child td { border-bottom: none; }

        /* Canvas Chart Container */
        .chart-wrapper { background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px; padding: 24px; margin-bottom: 24px; }
        canvas { width: 100% !important; }

        /* Time Range Pills */
        .time-range-pills { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
        .time-pill {
            background: var(--bg-input); border: 1px solid var(--border); color: var(--text-muted);
            padding: 6px 14px; border-radius: 20px; font-size: 12px; font-weight: 700;
            cursor: pointer; transition: all 0.2s;
        }
        .time-pill:hover { border-color: var(--accent); color: var(--text-main); }
        .time-pill.active { background: var(--accent); border-color: var(--accent); color: #ffffff; box-shadow: 0 2px 10px rgba(108, 92, 231, 0.4); }

        /* Analytics Stat Cards */
        .analytics-stats-grid {
            display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px; margin-bottom: 20px;
        }
        .stat-card {
            background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
            display: flex; flex-direction: column; gap: 4px;
        }
        .stat-card-label { font-size: 11px; font-weight: 700; text-transform: uppercase; color: var(--text-muted); }
        .stat-card-value { font-size: 20px; font-weight: 800; color: var(--text-main); }
        .stat-card-sub { font-size: 11px; color: var(--text-muted); }

        /* Animated Progress Bar & Pulse Indicators */
        @keyframes progress-stripe {
            0% { background-position: 1rem 0; }
            100% { background-position: 0 0; }
        }
        .progress-animated {
            background-image: linear-gradient(
                45deg,
                rgba(255, 255, 255, 0.2) 25%,
                transparent 25%,
                transparent 50%,
                rgba(255, 255, 255, 0.2) 50%,
                rgba(255, 255, 255, 0.2) 75%,
                transparent 75%,
                transparent
            ) !important;
            background-size: 1rem 1rem !important;
            animation: progress-stripe 0.8s linear infinite !important;
        }
        @keyframes pulse-glow {
            0%, 100% { transform: scale(1); opacity: 1; }
            50% { transform: scale(1.3); opacity: 0.5; }
        }
        .pulse-dot {
            animation: pulse-glow 1.2s ease-in-out infinite !important;
        }
    </style>
</head>
<body data-theme="cyberpunk">

<!-- Left Navigation Sidebar -->
<aside>
    <div>
        <div class="logo-area">
            <div class="logo-icon" id="sidebarLogoContainer" style="background: linear-gradient(135deg, #0984e3, #6c5ce7, #a29bfe); border-radius: 12px; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; font-size: 22px; box-shadow: 0 4px 15px rgba(108, 92, 231, 0.4); overflow: hidden; flex-shrink: 0;">🌐</div>
            <div style="flex: 1; min-width: 0;">
                <div class="logo-text" id="sidebarOrgName" style="font-size: 16px; font-weight: 900; letter-spacing: 0.5px; color: var(--accent-cyan); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">ZENACA</div>
                <div id="sidebarOrgSubtitle" style="font-size: 11px; color: var(--text-muted); font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">AW5145W Smart Monitor</div>
            </div>
        </div>

        <nav class="nav-links">
            <a class="nav-item active" onclick="switchView('dashboard')">
                <span>📊</span> Dashboard
            </a>
            <a class="nav-item" onclick="switchView('analytics')">
                <span>📈</span> Analytics & Trends
            </a>
            <a class="nav-item" onclick="switchView('alarms')">
                <span>🚨</span> Incidents & Alarms
                <span id="alarmCountBadge" class="nav-badge" style="display: none;">0</span>
            </a>
            <a class="nav-item" onclick="switchView('devices')">
                <span>⚙️</span> Device Manager & Limits
            </a>
            <a class="nav-item" onclick="switchView('routers')">
                <span>📡</span> Wi-Fi Routers & Subnets
            </a>
            <a class="nav-item" onclick="switchView('escalation')">
                <span>📧</span> 2-Level Escalation & SMTP
            </a>
            <a class="nav-item" onclick="switchView('backups')">
                <span>📦</span> Data Backups & Reports
            </a>
        </nav>
    </div>

    <!-- Bottom Sidebar Controls -->
    <div class="sidebar-bottom">
        <div class="theme-section">
            <div class="theme-title">Theme Palette</div>
            <div class="theme-buttons">
                <div class="theme-btn active" id="btnCyberpunk" onclick="setTheme('cyberpunk')">Cyberpunk</div>
                <div class="theme-btn" id="btnSlate" onclick="setTheme('slate')">Slate</div>
                <div class="theme-btn" id="btnLight" onclick="setTheme('light')">Clean Light</div>
            </div>
            <div class="daylight-toggle" onclick="toggleDaylightMode()">
                <span>🌗 Daylight Auto-Switch</span>
                <span id="daylightStatus" style="color: var(--accent-cyan);">OFF</span>
            </div>
        </div>

        <!-- Wi-Fi Provisioning separated at bottom -->
        <div class="wifi-config-btn" onclick="openWifiModal()">
            <span>⚡</span> Wi-Fi Setup (SmartConfig)
        </div>
    </div>
</aside>

<!-- Main Workspace -->
<main>
    <!-- Top Header -->
    <div class="top-header">
        <div class="page-title">
            <h1 id="pageHeading">AW5145W Smart Monitor</h1>
            <p id="pageSubHeading">Enterprise Environmental Temperature & Humidity Monitoring</p>
        </div>
        <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
            <!-- Top Theme Switcher -->
            <div class="theme-quick-bar" style="display: flex; gap: 4px; background: var(--bg-input); padding: 4px; border-radius: 20px; border: 1px solid var(--border);">
                <button class="theme-btn active" id="hdrBtnCyberpunk" onclick="setTheme('cyberpunk')" style="padding: 4px 10px; font-size: 11px; border-radius: 14px; border: none; cursor: pointer;">Cyberpunk</button>
                <button class="theme-btn" id="hdrBtnSlate" onclick="setTheme('slate')" style="padding: 4px 10px; font-size: 11px; border-radius: 14px; border: none; cursor: pointer;">Slate</button>
                <button class="theme-btn" id="hdrBtnLight" onclick="setTheme('light')" style="padding: 4px 10px; font-size: 11px; border-radius: 14px; border: none; cursor: pointer;">Clean Light</button>
            </div>
            <div id="headerProvisioningBadge" style="display: none; background: rgba(108, 92, 231, 0.2); border: 1px solid var(--accent); color: var(--accent-cyan); padding: 5px 12px; border-radius: 20px; font-size: 11px; font-weight: 700; cursor: pointer; align-items: center; gap: 6px;" onclick="openWifiModal()" title="Wi-Fi Provisioning Running in Background">
                <span class="pulse-dot" style="width: 8px; height: 8px; border-radius: 50%; background: var(--accent-green); display: inline-block;"></span>
                <span>⚡ Provisioning: <span id="hdrProvSec">120</span>s left</span>
            </div>
            <div class="network-badge" id="liveNetworkBadge" onclick="openCustomerDiscoveryModal()" style="cursor: pointer;" title="Click to Auto-Discover Devices on This Wi-Fi">
                <span>📡</span> <span id="liveWifiSsid">Detecting Wi-Fi...</span> &bull; <code id="liveHostIp">--.--.--.--</code>
            </div>
            <div class="clock-badge">
                <div class="pulse-dot"></div>
                <span id="liveClock">00:00:00</span>
            </div>
        </div>
    </div>

    <!-- VIEW 1: DASHBOARD (MAIN MULTI-DEVICE OVERVIEW) -->
    <section id="view-dashboard" class="view-section active">
        <!-- Dynamic Subnet Mismatch & Customer Wi-Fi Advisory Banner -->
        <div id="subnetMismatchBanner" class="subnet-banner" style="display: none;">
            <div style="font-size: 26px; line-height: 1;">🌐</div>
            <div style="flex: 1;">
                <div style="font-weight: 700; font-size: 14px; margin-bottom: 2px; color: var(--accent-warn);">Customer / Different Wi-Fi Subnet Detected</div>
                <div id="subnetMismatchMsg" style="font-size: 12px; color: var(--text-muted);">
                    Your PC is connected to <strong id="bannerHostIp" style="color:var(--text-main);"></strong>.
                </div>
            </div>
            <div style="display: flex; gap: 8px; flex-wrap: wrap;">
                <button class="btn small" style="background: var(--accent-cyan); color: #000; font-weight: 700;" onclick="openCustomerDiscoveryModal()">🔍 1-Click Auto-Discover Devices</button>
                <button class="btn small" style="background: var(--accent-warn); color: #000; font-weight: 700;" onclick="openWifiModal()">⚡ Provision Sensors (SmartConfig)</button>
                <button class="btn small secondary" onclick="dismissSubnetBanner()">✕ Dismiss</button>
            </div>
        </div>
        <!-- KPI Summary Cards (Interactive quick-filter tiles) -->
        <div class="kpi-grid">
            <div class="kpi-tile clickable" onclick="setStatusFilter('all')" title="Filter: Show All Devices">
                <div class="kpi-label">Active Devices</div>
                <div class="kpi-value" id="kpiTotalDevices">0</div>
                <div class="kpi-sub" id="kpiOnlineDevices">0 Online</div>
            </div>
            <div class="kpi-tile clickable" onclick="setStatusFilter('OUT_OF_LIMIT')" title="Filter: Out of Limits (Red)">
                <div class="kpi-label">🔴 Out of Limits</div>
                <div class="kpi-value" id="kpiCriticalAlarms" style="color: var(--accent-danger);">0</div>
                <div class="kpi-sub">Critical Limit Breaches</div>
            </div>
            <div class="kpi-tile clickable" onclick="setStatusFilter('WARNING')" title="Filter: Warnings (Yellow)">
                <div class="kpi-label">🟡 Warnings</div>
                <div class="kpi-value" id="kpiWarningAlarms" style="color: var(--accent-warn);">0</div>
                <div class="kpi-sub">Warning Threshold Alerts</div>
            </div>
            <div class="kpi-tile clickable" onclick="setStatusFilter('WITHIN_LIMITS')" title="Filter: Within Limits (Green)">
                <div class="kpi-label">🟢 Within Limits</div>
                <div class="kpi-value" id="kpiWithinLimits" style="color: var(--accent-green);">0</div>
                <div class="kpi-sub">Optimal Normal Range</div>
            </div>
            <div class="kpi-tile">
                <div class="kpi-label">Averages</div>
                <div class="kpi-value" id="kpiAvgTemp" style="color: #ff7675; font-size: 20px;">--.- °C</div>
                <div class="kpi-sub" id="kpiAvgHum" style="color: #74b9ff; font-weight: 600;">--.- % RH</div>
            </div>
        </div>

        <!-- Filter & Actions Bar -->
        <div class="controls-bar">
            <div class="search-box">
                <span class="search-icon">🔍</span>
                <input type="text" id="deviceSearchInput" placeholder="Search by name, Wi-Fi, IP, zone..." oninput="filterDevices()">
            </div>
            <div class="filter-group">
                <select id="routerFilter" onchange="filterDevices()">
                    <option value="all">📶 All Wi-Fi Networks</option>
                </select>
                <select id="locationFilter" onchange="filterDevices()">
                    <option value="all">All Locations</option>
                </select>
                <select id="statusFilter" onchange="filterDevices()">
                    <option value="all">⚡ All Statuses</option>
                    <option value="ONLINE">🟢 All Online Devices</option>
                    <option value="WITHIN_LIMITS">🟢 Within Limits (Normal)</option>
                    <option value="WARNING">🟡 Warning</option>
                    <option value="OUT_OF_LIMIT">🔴 Out of Limits</option>
                    <option value="OFFLINE">⚪ Offline</option>
                </select>
                <button class="btn" onclick="openAddDeviceModal()">+ Add Device</button>
            </div>
        </div>

        <!-- Dynamic Device Cards Grid (Renders ONLY configured devices) -->
        <div class="devices-grid" id="devicesGrid">
            <!-- Cards dynamically rendered via JavaScript -->
        </div>
    </section>

    <!-- VIEW 2: ANALYTICS & HISTORICAL TRENDS -->
    <section id="view-analytics" class="view-section">
        <div class="controls-bar" style="flex-wrap: wrap; gap: 14px;">
            <div style="display: flex; gap: 10px; align-items: center; flex-wrap: wrap;">
                <select id="analyticsDeviceSelect" onchange="loadAnalyticsData()" style="min-width: 220px;">
                    <option value="all">📊 All Devices Aggregate</option>
                </select>
                <div class="time-range-pills" id="analyticsPills">
                    <button class="time-pill" data-hours="0.25" onclick="setTimeRange(0.25)">15m</button>
                    <button class="time-pill" data-hours="1" onclick="setTimeRange(1)">1h</button>
                    <button class="time-pill" data-hours="4" onclick="setTimeRange(4)">4h</button>
                    <button class="time-pill" data-hours="8" onclick="setTimeRange(8)">8h</button>
                    <button class="time-pill" data-hours="12" onclick="setTimeRange(12)">12h</button>
                    <button class="time-pill active" data-hours="24" onclick="setTimeRange(24)">24h</button>
                    <button class="time-pill" data-hours="48" onclick="setTimeRange(48)">48h</button>
                    <button class="time-pill" data-hours="168" onclick="setTimeRange(168)">7d</button>
                    <button class="time-pill" data-hours="720" onclick="setTimeRange(720)">30d</button>
                </div>
                <select id="analyticsTimeRange" onchange="onTimeRangeSelectChange()" style="width: auto;">
                    <option value="0.25">Last 15 Minutes</option>
                    <option value="0.5">Last 30 Minutes</option>
                    <option value="1">Last 1 Hour</option>
                    <option value="2">Last 2 Hours</option>
                    <option value="4">Last 4 Hours</option>
                    <option value="8">Last 8 Hours</option>
                    <option value="12">Last 12 Hours</option>
                    <option value="24" selected>Last 24 Hours</option>
                    <option value="48">Last 48 Hours (2 Days)</option>
                    <option value="72">Last 72 Hours (3 Days)</option>
                    <option value="168">Last 7 Days (1 Week)</option>
                    <option value="720">Last 30 Days (1 Month)</option>
                </select>
            </div>
            <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                <!-- Threshold Line Selection / Deselection Buttons -->
                <button type="button" class="btn small" id="toggleCritLimitsBtn" onclick="toggleLimitVisibility('critical')" style="padding: 6px 12px; font-size: 11px; font-weight: 700; border: 1px solid #ff4757; background: rgba(255, 71, 87, 0.2); color: #ff4757; cursor: pointer; transition: all 0.2s ease;" title="Click to show or hide 🔴 Critical Max & Min Limit Lines">
                    <span id="critIcon">🔴</span> Critical Limits: <strong id="critStatusText">ON</strong>
                </button>
                <button type="button" class="btn small" id="toggleWarnLimitsBtn" onclick="toggleLimitVisibility('warning')" style="padding: 6px 12px; font-size: 11px; font-weight: 700; border: 1px solid #ffa502; background: rgba(255, 165, 2, 0.2); color: #ffa502; cursor: pointer; transition: all 0.2s ease;" title="Click to show or hide 🟡 High & Low Warning Threshold Lines">
                    <span id="warnIcon">🟡</span> Warning Thresholds: <strong id="warnStatusText">ON</strong>
                </button>
                <button class="btn secondary" onclick="exportAnalyticsCSV()">📥 Export Filtered CSV</button>
            </div>
        </div>

        <!-- Analytics Stats Summary Grid -->
        <div class="analytics-stats-grid">
            <div class="stat-card">
                <div class="stat-card-label" style="color: #ff7675;">🌡️ Min / Max Temp</div>
                <div class="stat-card-value"><span id="statMinTemp" style="font-size: 18px; color: #74b9ff;">--.-</span> / <span id="statMaxTemp" style="font-size: 18px; color: #ff7675;">--.-</span></div>
                <div class="stat-card-sub">Selected Period Range</div>
            </div>
            <div class="stat-card">
                <div class="stat-card-label" style="color: #ff7675;">🌡️ Avg Temperature</div>
                <div class="stat-card-value" id="statAvgTemp" style="color: #ff7675;">--.- °C</div>
                <div class="stat-card-sub">Period Mean</div>
            </div>
            <div class="stat-card">
                <div class="stat-card-label" style="color: #00cec9;">💧 Min / Max Hum</div>
                <div class="stat-card-value"><span id="statMinHum" style="font-size: 18px; color: #74b9ff;">--.-</span> / <span id="statMaxHum" style="font-size: 18px; color: #00cec9;">--.-</span></div>
                <div class="stat-card-sub">Selected Period Range</div>
            </div>
            <div class="stat-card">
                <div class="stat-card-label" style="color: #00cec9;">💧 Avg Humidity</div>
                <div class="stat-card-value" id="statAvgHum" style="color: #00cec9;">--.- %</div>
                <div class="stat-card-sub">Period Mean</div>
            </div>
            <div class="stat-card">
                <div class="stat-card-label">⏱️ Telemetry Samples</div>
                <div class="stat-card-value" id="statDataPoints" style="color: var(--accent);">0</div>
                <div class="stat-card-sub">Logged Points</div>
            </div>
        </div>

        <div class="chart-wrapper" style="margin-bottom: 24px; padding: 20px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; flex-wrap: wrap; gap: 12px;">
                <div>
                    <h3 style="font-size: 16px; font-weight: 700; margin-bottom: 2px;">🌡 Temperature Trends (°C)</h3>
                    <div style="font-size: 11px; color: var(--text-muted);">Solid line: Telemetry &bull; Dashed lines: User Defined Threshold Limits</div>
                </div>
                <!-- Interactive Threshold Selector & Buttons -->
                <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                    <span style="font-size: 11px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Thresholds:</span>
                    <button type="button" class="btn small" id="tempToggleCritBtn" onclick="toggleLimitVisibility('critical')" style="padding: 5px 12px; font-size: 11px; font-weight: 700; border-radius: 20px; border: 1px solid #ff4757; background: rgba(255, 71, 87, 0.2); color: #ff4757; cursor: pointer; transition: all 0.2s;" title="Show or Hide 🔴 Critical Limits">
                        <span class="crit-icon">🔴</span> Critical Limits: <strong class="crit-text">ON</strong>
                    </button>
                    <button type="button" class="btn small" id="tempToggleWarnBtn" onclick="toggleLimitVisibility('warning')" style="padding: 5px 12px; font-size: 11px; font-weight: 700; border-radius: 20px; border: 1px solid #ffa502; background: rgba(255, 165, 2, 0.2); color: #ffa502; cursor: pointer; transition: all 0.2s;" title="Show or Hide 🟡 Warning Thresholds">
                        <span class="warn-icon">🟡</span> Warning Limits: <strong class="warn-text">ON</strong>
                    </button>
                </div>
            </div>
            <div style="height: 320px; position: relative;">
                <canvas id="tempChart"></canvas>
            </div>
        </div>

        <div class="chart-wrapper" style="margin-bottom: 24px; padding: 20px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; flex-wrap: wrap; gap: 12px;">
                <div>
                    <h3 style="font-size: 16px; font-weight: 700; margin-bottom: 2px;">💧 Relative Humidity Trends (% RH)</h3>
                    <div style="font-size: 11px; color: var(--text-muted);">Solid line: Telemetry &bull; Dashed lines: User Defined Threshold Limits</div>
                </div>
                <!-- Interactive Threshold Selector & Buttons -->
                <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                    <span style="font-size: 11px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Thresholds:</span>
                    <button type="button" class="btn small" id="humToggleCritBtn" onclick="toggleLimitVisibility('critical')" style="padding: 5px 12px; font-size: 11px; font-weight: 700; border-radius: 20px; border: 1px solid #ff4757; background: rgba(255, 71, 87, 0.2); color: #ff4757; cursor: pointer; transition: all 0.2s;" title="Show or Hide 🔴 Critical Limits">
                        <span class="crit-icon">🔴</span> Critical Limits: <strong class="crit-text">ON</strong>
                    </button>
                    <button type="button" class="btn small" id="humToggleWarnBtn" onclick="toggleLimitVisibility('warning')" style="padding: 5px 12px; font-size: 11px; font-weight: 700; border-radius: 20px; border: 1px solid #ffa502; background: rgba(255, 165, 2, 0.2); color: #ffa502; cursor: pointer; transition: all 0.2s;" title="Show or Hide 🟡 Warning Thresholds">
                        <span class="warn-icon">🟡</span> Warning Limits: <strong class="warn-text">ON</strong>
                    </button>
                </div>
            </div>
            <div style="height: 320px; position: relative;">
                <canvas id="humChart"></canvas>
            </div>
        </div>
    </section>

    <!-- VIEW 3: INCIDENTS & 2-LEVEL ALARMS -->
    <section id="view-alarms" class="view-section">
        <h3 style="font-size: 17px; font-weight: 700; margin-bottom: 14px;">⚠️ Active Unacknowledged Incidents (Escalation Queue)</h3>
        <table class="data-table" style="margin-bottom: 28px;">
            <thead>
                <tr>
                    <th>Device</th>
                    <th>Location</th>
                    <th>Alarm Condition</th>
                    <th>Breach Value</th>
                    <th>Threshold Limit</th>
                    <th>Escalation Stage</th>
                    <th>Triggered At</th>
                    <th>Action</th>
                </tr>
            </thead>
            <tbody id="activeAlarmsBody">
                <tr><td colspan="8" style="text-align: center; color: var(--accent-green); padding: 24px;">✓ No unacknowledged alarms. All incidents handled.</td></tr>
            </tbody>
        </table>

        <h3 style="font-size: 17px; font-weight: 700; margin-bottom: 14px;">✓ Acknowledged Incidents in Progress (Awaiting Normal Recovery)</h3>
        <table class="data-table" style="margin-bottom: 28px;">
            <thead>
                <tr>
                    <th>Device</th>
                    <th>Location</th>
                    <th>Alarm Condition</th>
                    <th>Breach Value</th>
                    <th>Threshold Limit</th>
                    <th>Acknowledged At</th>
                    <th>Current Status</th>
                </tr>
            </thead>
            <tbody id="acknowledgedAlarmsBody">
                <tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 24px;">No acknowledged alarms in progress.</td></tr>
            </tbody>
        </table>

        <h3 style="font-size: 17px; font-weight: 700; margin-bottom: 14px;">Historical Incident Log (Resolved)</h3>
        <table class="data-table">
            <thead>
                <tr>
                    <th>Device</th>
                    <th>Condition</th>
                    <th>Breach</th>
                    <th>Threshold</th>
                    <th>Final Status</th>
                    <th>Created</th>
                    <th>Resolved</th>
                </tr>
            </thead>
            <tbody id="alarmHistoryBody">
                <tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 24px;">Loading incident history...</td></tr>
            </tbody>
        </table>
    </section>

    <!-- VIEW 4: DEVICE MANAGER & THRESHOLD LIMITS -->
    <section id="view-devices" class="view-section">
        <div class="controls-bar" style="flex-wrap: wrap; gap: 10px;">
            <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap; flex: 1;">
                <input type="text" id="deviceManagerSearch" placeholder="🔍 Search device name, IP, zone..." oninput="filterDeviceManagerTable()" style="max-width: 240px; padding: 7px 12px; font-size: 12px;">
                <select id="deviceManagerStatusFilter" onchange="filterDeviceManagerTable()" style="max-width: 200px; padding: 7px 10px; font-size: 12px;">
                    <option value="all">⚡ All Statuses</option>
                    <option value="ONLINE">🟢 All Online Devices</option>
                    <option value="OFFLINE">⚪ Offline / Disconnected Only</option>
                    <option value="OUT_OF_LIMIT">🔴 Out-of-Limit Only</option>
                    <option value="WARNING">🟡 Warning Range Only</option>
                    <option value="INACTIVE">❌ Inactive / Erroneous Only</option>
                </select>
            </div>
            <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                <button class="btn danger small" id="btnDeleteSelectedDevs" onclick="batchDeleteSelectedDevices()" style="display: none; padding: 7px 14px; font-size: 12px;">🗑️ Delete Selected (<span id="selectedDevCount">0</span>)</button>
                <button class="btn secondary small" onclick="cleanupInactiveDevices()" title="Remove all offline, unreachable, or decommissioned devices" style="padding: 7px 14px; font-size: 12px;">🧹 Clean Up Inactive Devices</button>
                <button class="btn small" onclick="openAddDeviceModal()" style="padding: 7px 14px; font-size: 12px;">+ Add New Device</button>
            </div>
        </div>

        <div class="chart-wrapper" style="padding: 0; overflow-x: auto;">
            <table class="data-table">
                <thead>
                    <tr>
                        <th style="width: 36px; text-align: center;"><input type="checkbox" id="selectAllDevCheckbox" onchange="toggleSelectAllDevices(this.checked)"></th>
                        <th>Device Name</th>
                        <th>Connected Wi-Fi</th>
                        <th>IP Address</th>
                        <th>Location / Zone</th>
                        <th>Protocol</th>
                        <th>Last Seen</th>
                        <th>Temp Limits</th>
                        <th>Humidity Limits</th>
                        <th>Status</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody id="deviceManagerBody"></tbody>
            </table>
        </div>
    </section>

    <!-- VIEW 5: 2-LEVEL ESCALATION & SMTP CONFIGURATION -->
    <section id="view-escalation" class="view-section">
        <div style="max-width: 700px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px; padding: 28px;">
            <h2 style="font-size: 18px; font-weight: 800; margin-bottom: 6px;">📧 2-Level Email Escalation & SMTP Service</h2>
            <p style="font-size: 13px; color: var(--text-muted); margin-bottom: 20px;">Configure recipient tiers, escalation timeouts, and outgoing mail server authentication.</p>

            <div class="form-row">
                <label>Alarm Dispatch Status:</label>
                <select id="smtpEnabled">
                    <option value="1">Enabled (Active 2-Level Automated Dispatch)</option>
                    <option value="0">Disabled (Pause All Email Alerts)</option>
                </select>
            </div>

            <div class="form-grid-2">
                <div class="form-row">
                    <label>Level 1 Operators (Immediate Alert):</label>
                    <input type="text" id="level1Emails" placeholder="operator1@plant.com, tech@plant.com">
                    <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">Comma-separated emails for primary alert</div>
                </div>
                <div class="form-row">
                    <label>Level 2 Escalation (Supervisors):</label>
                    <input type="text" id="level2Emails" placeholder="supervisor@plant.com, manager@plant.com">
                    <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">Dispatched if Level 1 is unacknowledged</div>
                </div>
            </div>

            <div class="form-row">
                <label>Escalation Delay Timeout (Minutes):</label>
                <input type="number" id="escalationDelay" min="1" max="120" value="5">
                <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">Time before unacknowledged alarm escalates from Level 1 to Level 2</div>
            </div>

            <hr style="border: 0; border-top: 1px solid var(--border); margin: 20px 0;">

            <div class="form-grid-2">
                <div class="form-row">
                    <label>SMTP Server Host:</label>
                    <input type="text" id="smtpServer" placeholder="smtp.gmail.com">
                </div>
                <div class="form-row">
                    <label>SMTP Port:</label>
                    <input type="number" id="smtpPort" placeholder="587" value="587">
                </div>
            </div>

            <div class="form-grid-2">
                <div class="form-row">
                    <label>SMTP Username / Email:</label>
                    <input type="text" id="smtpUser" placeholder="alerts@company.com">
                </div>
                <div class="form-row">
                    <label>SMTP App Password:</label>
                    <input type="password" id="smtpPassword" placeholder="App password / Auth key">
                </div>
            </div>

            <div class="form-row">
                <label>Sender Address:</label>
                <input type="text" id="senderEmail" placeholder="iot-alerts@company.com">
            </div>

            <div style="display: flex; gap: 10px; margin-top: 20px;">
                <button class="btn" style="flex: 2;" onclick="saveEscalationSettings()">💾 Save Escalation Configuration</button>
                <button class="btn secondary" style="flex: 1;" onclick="sendTestAlertEmail()">🧪 Test Email</button>
            </div>
        </div>
    </section>

    <!-- VIEW 6: ROUTER CONFIGURATION & MULTI-SUBNET MANAGER -->
    <section id="view-routers" class="view-section">
        <div class="controls-bar">
            <div style="display: flex; gap: 10px; flex-wrap: wrap;">
                <button class="btn" onclick="openAddRouterModal()">+ Save Wi-Fi Network</button>
                <button class="btn secondary" onclick="openRenameWifiModal()" style="border-color: var(--accent-cyan); color: var(--accent-cyan);">🏷️ Rename Wi-Fi</button>
                <button class="btn secondary" onclick="scanAllRouterSubnets()" id="btnScanAllRouters">🔍 Scan All Wi-Fi Subnets</button>
            </div>
            <div style="font-size: 12px; color: var(--text-muted);" id="routerScanStatus">
                Configure all Wi-Fi networks in your facility for cross-router discovery.
            </div>
        </div>

        <!-- Discovered Devices on Router Subnets Panel -->
        <div id="routerScanResultsBox" style="display: none; margin-bottom: 24px; background: rgba(0, 206, 201, 0.08); border: 1px dashed var(--accent-cyan); border-radius: 16px; padding: 20px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px;">
                <h3 style="font-size: 15px; font-weight: 800; color: var(--accent-cyan);">⚡ Discovered Devices Across Wi-Fi Networks</h3>
                <button class="btn small secondary" onclick="document.getElementById('routerScanResultsBox').style.display='none'">✕ Close</button>
            </div>
            <div id="routerScanResultsList" style="display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px;"></div>
        </div>

        <div class="chart-wrapper" style="padding: 0; overflow-x: auto;">
            <table class="data-table" style="min-width: 780px;">
                <thead>
                    <tr>
                        <th>Custom Wi-Fi Name (Alias)</th>
                        <th>Physical Wi-Fi SSID</th>
                        <th>Subnet Range</th>
                        <th>Default Gateway</th>
                        <th>Area / Notes</th>
                        <th style="text-align: right; min-width: 220px;">Actions</th>
                    </tr>
                </thead>
                <tbody id="routerTableBody"></tbody>
            </table>
        </div>
    </section>

    <!-- VIEW 7: DATA BACKUPS & WEEKLY REPORTING FACILITY -->
    <section id="view-backups" class="view-section">
        <!-- Telemetry Record / Logging Frequency Control Bar -->
        <div style="background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px; padding: 20px 24px; margin-bottom: 20px; display: flex; align-items: center; justify-content: space-between; gap: 20px; flex-wrap: wrap;">
            <div style="display: flex; align-items: center; gap: 14px;">
                <div style="background: rgba(108, 92, 231, 0.2); width: 44px; height: 44px; border-radius: 12px; display: flex; align-items: center; justify-content: center; font-size: 24px; color: var(--accent-cyan);">⏱️</div>
                <div>
                    <div style="display: flex; align-items: center; gap: 8px;">
                        <h3 style="font-size: 16px; font-weight: 800; margin-bottom: 2px;">Telemetry Recording Frequency</h3>
                        <span id="activeRecordFreqBadge" class="badge within_limits" style="font-size: 11px; padding: 3px 8px;">Active: 5 seconds</span>
                    </div>
                    <div style="font-size: 12px; color: var(--text-muted);">Set the interval for which sensor telemetry records are logged into the database and exported files.</div>
                </div>
            </div>

            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                <div style="display: flex; align-items: center; gap: 6px; background: var(--bg-input); padding: 4px 8px; border-radius: 10px; border: 1px solid var(--border);">
                    <input type="number" id="recFreqVal" min="1" max="3600" step="1" value="5" style="width: 70px; padding: 6px 10px; font-size: 13px; font-weight: 700; text-align: center;">
                    <select id="recFreqUnit" style="padding: 6px 10px; font-size: 13px; font-weight: 600;">
                        <option value="seconds">Seconds (s)</option>
                        <option value="minutes">Minutes (min)</option>
                    </select>
                </div>

                <button class="btn small" onclick="saveRecordFrequency()" style="padding: 8px 16px; font-size: 12px; font-weight: 700;">💾 Save Frequency</button>

                <!-- Quick Presets -->
                <div style="display: flex; gap: 4px; flex-wrap: wrap;">
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(1, 'seconds')" style="padding: 4px 8px; font-size: 11px;">1s</button>
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(5, 'seconds')" style="padding: 4px 8px; font-size: 11px;">5s</button>
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(10, 'seconds')" style="padding: 4px 8px; font-size: 11px;">10s</button>
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(30, 'seconds')" style="padding: 4px 8px; font-size: 11px;">30s</button>
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(1, 'minutes')" style="padding: 4px 8px; font-size: 11px;">1m</button>
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(5, 'minutes')" style="padding: 4px 8px; font-size: 11px;">5m</button>
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(15, 'minutes')" style="padding: 4px 8px; font-size: 11px;">15m</button>
                    <button type="button" class="btn small secondary" onclick="setQuickFreq(60, 'minutes')" style="padding: 4px 8px; font-size: 11px;">60m</button>
                </div>
            </div>
        </div>

        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 24px; align-items: stretch;">
            
            <!-- Backup Card 1: Online / Cloud Path Export -->
            <div style="background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px; padding: 24px; display: flex; flex-direction: column; min-width: 0; box-sizing: border-box;">
                <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 14px;">
                    <div style="background: rgba(108, 92, 231, 0.2); width: 40px; height: 40px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: 22px;">🌐</div>
                    <div>
                        <h3 style="font-size: 16px; font-weight: 800;">1. Online / Cloud Path Backup</h3>
                        <div style="font-size: 11px; color: var(--text-muted);">Copy system backup files to an online/network path</div>
                    </div>
                </div>

                <div class="form-row" style="margin-top: 6px;">
                    <label>Online / Network / Cloud Directory Path:</label>
                    <input type="text" id="backupOnlinePath" placeholder="e.g. /Volumes/CloudDrive/Backups or D:\Backups\IoT">
                    <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">Target directory where automated backup files will be saved.</div>
                </div>

                <div style="background: var(--bg-input); padding: 12px 14px; border-radius: 10px; border: 1px solid var(--border); margin-bottom: 16px;">
                    <label style="display: flex; align-items: center; gap: 10px; cursor: pointer; text-transform: none; margin: 0; color: var(--text-main); font-weight: 600; font-size: 13px;">
                        <input type="checkbox" id="backupAutoPathToggle" style="width: 18px; height: 18px; accent-color: var(--accent-cyan); cursor: pointer; flex-shrink: 0;">
                        <span>Automated Daily Backup Copy to this path</span>
                    </label>
                </div>

                <div style="margin-top: auto; padding-top: 16px; display: flex; gap: 10px; flex-wrap: wrap;">
                    <button class="btn" style="flex: 1; min-width: 140px;" onclick="saveOnlinePathBackupNow()">🚀 Save to Path Now</button>
                    <button class="btn secondary" style="flex: 1; min-width: 140px;" onclick="downloadFullBackupFile()">📥 Download .JSON</button>
                </div>

                <div style="font-size: 11px; color: var(--text-muted); margin-top: 12px; border-top: 1px solid var(--border); padding-top: 8px;">
                    Last Path Backup: <strong id="lastPathBackupTime" style="color: var(--accent-cyan);">--</strong>
                </div>
            </div>

            <!-- Backup Card 2: Weekly CSV & PDF Email Report -->
            <div style="background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px; padding: 24px; display: flex; flex-direction: column; min-width: 0; box-sizing: border-box;">
                <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 14px;">
                    <div style="background: rgba(0, 184, 148, 0.2); width: 40px; height: 40px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: 22px;">📧</div>
                    <div>
                        <h3 style="font-size: 16px; font-weight: 800;">2. Weekly Automated Backup & Reports</h3>
                        <div style="font-size: 11px; color: var(--text-muted);">Generate .CSV & .PDF with highlighted limits & email dispatch</div>
                    </div>
                </div>

                <div class="form-row" style="margin-top: 6px;">
                    <label>Recipient Email Addresses (Comma-Separated):</label>
                    <input type="text" id="backupWeeklyRecipients" placeholder="manager@plant.com, compliance@plant.com">
                </div>

                <div class="form-grid-2">
                    <div class="form-row">
                        <label>Weekly Schedule Day:</label>
                        <select id="backupWeeklyDay">
                            <option value="Monday">Every Monday</option>
                            <option value="Tuesday">Every Tuesday</option>
                            <option value="Wednesday">Every Wednesday</option>
                            <option value="Thursday">Every Thursday</option>
                            <option value="Friday">Every Friday</option>
                            <option value="Saturday">Every Saturday</option>
                            <option value="Sunday">Every Sunday</option>
                        </select>
                    </div>
                    <div class="form-row">
                        <label>Dispatch Time (24h):</label>
                        <input type="text" id="backupWeeklyTime" value="00:00" placeholder="00:00">
                    </div>
                </div>

                <div style="background: var(--bg-input); padding: 10px 14px; border-radius: 10px; border: 1px solid var(--border); margin-bottom: 16px;">
                    <div style="display: flex; gap: 14px; flex-wrap: wrap; align-items: center;">
                        <label style="display: flex; align-items: center; gap: 6px; font-size: 12px; cursor: pointer; text-transform: none; margin: 0; color: var(--text-main);">
                            <input type="checkbox" id="backupIncludeCsv" checked style="width: 16px; height: 16px; accent-color: var(--accent-cyan); cursor: pointer; flex-shrink: 0;"> <span>Include .CSV</span>
                        </label>
                        <label style="display: flex; align-items: center; gap: 6px; font-size: 12px; cursor: pointer; text-transform: none; margin: 0; color: var(--text-main);">
                            <input type="checkbox" id="backupIncludePdf" checked style="width: 16px; height: 16px; accent-color: var(--accent-cyan); cursor: pointer; flex-shrink: 0;"> <span>Include .PDF</span>
                        </label>
                        <label style="display: flex; align-items: center; gap: 6px; font-size: 12px; cursor: pointer; color: var(--accent-danger); text-transform: none; margin: 0;">
                            <input type="checkbox" id="backupHighlightLimits" checked style="width: 16px; height: 16px; accent-color: var(--accent-danger); cursor: pointer; flex-shrink: 0;"> <span>🔴 Highlight Out-of-Limits</span>
                        </label>
                    </div>
                </div>

                <div style="margin-top: auto; padding-top: 16px; display: flex; gap: 8px; flex-wrap: wrap;">
                    <button class="btn" style="flex: 2; min-width: 140px;" onclick="saveBackupSettings()">💾 Save Weekly Schedule</button>
                    <button class="btn secondary" style="flex: 1; min-width: 120px;" onclick="sendWeeklyBackupEmailNow()">⚡ Send Email Now</button>
                </div>

                <div style="display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap;">
                    <button class="btn secondary small" style="flex: 1; min-width: 130px;" onclick="downloadWeeklyPdfReport()">📄 Download .PDF</button>
                    <button class="btn secondary small" style="flex: 1; min-width: 130px;" onclick="downloadWeeklyCsvData()">📊 Download .CSV</button>
                </div>

                <div style="font-size: 11px; color: var(--text-muted); margin-top: 12px; border-top: 1px solid var(--border); padding-top: 8px;">
                    Last Weekly Email Sent: <strong id="lastWeeklyEmailTime" style="color: var(--accent-green);">--</strong>
                </div>
            </div>

            <!-- Backup Card 3: In-App Backup Restore & Historical Trend Visualizer -->
            <div style="background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px; padding: 24px; display: flex; flex-direction: column; min-width: 0; box-sizing: border-box;">
                <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 12px;">
                    <div style="background: rgba(245, 158, 11, 0.2); width: 38px; height: 38px; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: 20px;">📈</div>
                    <div>
                        <h3 style="font-size: 16px; font-weight: 800;">3. Update Backup in App & Historical Trends</h3>
                        <div style="font-size: 11px; color: var(--text-muted);">Restore backup datasets to design and inspect historical graphs</div>
                    </div>
                </div>

                <!-- Drag & Drop Upload Container -->
                <div id="backupDropZone" style="border: 2px dashed var(--border-highlight); border-radius: 12px; padding: 24px 16px; text-align: center; background: var(--bg-input); margin-top: 10px; cursor: pointer;" onclick="document.getElementById('backupFileInput').click()">
                    <div style="font-size: 28px; margin-bottom: 6px;">📁</div>
                    <div style="font-weight: 700; font-size: 13px; color: var(--text-main);">Click or Drag & Drop Backup File (.json / .csv)</div>
                    <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">Supports system JSON exports and telemetry CSV logs</div>
                    <input type="file" id="backupFileInput" accept=".json,.csv" style="display: none;" onchange="handleBackupFileSelect(event)">
                </div>

                <div id="backupFileSelectedInfo" style="display: none; margin-top: 10px; padding: 8px 12px; background: rgba(0, 206, 201, 0.1); border: 1px solid var(--accent-cyan); border-radius: 8px; font-size: 12px; color: var(--accent-cyan);">
                    Selected: <strong id="backupSelectedFileName">--</strong>
                </div>

                <div class="form-row" style="margin-top: 12px;">
                    <label>Import / Restore Mode:</label>
                    <select id="backupRestoreMode">
                        <option value="merge">Merge & Append Historical Data (Keep Existing Devices)</option>
                        <option value="replace">Full System Replace (Clean Database & Restore)</option>
                    </select>
                </div>

                <div style="margin-top: auto; padding-top: 16px; display: flex; gap: 10px;">
                    <button class="btn" style="flex: 2;" id="btnExecuteRestore" onclick="executeBackupRestore()" disabled>🔄 Update App from Backup</button>
                    <button class="btn secondary" style="flex: 1;" onclick="switchView('analytics')">📈 View Trends</button>
                </div>

                <div id="backupRestoreStatusBox" style="font-size: 11px; color: var(--text-muted); margin-top: 12px; border-top: 1px solid var(--border); padding-top: 8px;">
                    Ready to load historical records for comparative trend visualization.
                </div>
            </div>
        </div>
    </section>
</main>

<!-- MODAL 1: ADD / EDIT DEVICE & THRESHOLDS -->
<div id="deviceModal" class="modal-overlay">
    <div class="modal-card">
        <div class="modal-header">
            <h2 id="deviceModalTitle">Add New IoT Device</h2>
            <button class="close-btn" onclick="closeDeviceModal()">✕</button>
        </div>
        <input type="hidden" id="editDeviceId" value="">
        <div class="form-grid-2">
            <div class="form-row">
                <label>Device Name:</label>
                <input type="text" id="modalDevName" placeholder="e.g. Server Room B Logger">
            </div>
            <div class="form-row">
                <label>Device IP Address:</label>
                <input type="text" id="modalDevIp" placeholder="e.g. 192.168.0.120">
            </div>
        </div>

        <div class="form-grid-2">
            <div class="form-row">
                <label>Assigned Wi-Fi Router / Subnet:</label>
                <select id="modalDevRouterSelect" onchange="onDeviceModalRouterChange()">
                    <option value="">-- Custom / Direct IP --</option>
                </select>
            </div>
            <div class="form-row">
                <label>Location / Room / Zone:</label>
                <input type="text" id="modalDevLocation" placeholder="e.g. Cold Storage 2">
            </div>
        </div>

        <div class="form-row">
            <label>Communication Protocol:</label>
            <select id="modalDevProtocol">
                <option value="modbus">Modbus TCP (Port 502)</option>
                <option value="http">HTTP REST API</option>
            </select>
        </div>

        <hr style="border: 0; border-top: 1px solid var(--border); margin: 16px 0;">
        <h3 style="font-size: 14px; font-weight: 700; margin-bottom: 6px; color: var(--accent-cyan);">🌡️ Temperature Thresholds (°C)</h3>
        <p style="font-size: 11px; color: var(--text-muted); margin-bottom: 12px;">🟢 Safe: Low Warn to High Warn &bull; 🟡 Warn: Buffer Zones &bull; 🔴 Out of Limit: Beyond Min/Max</p>

        <div class="form-grid-2">
            <div class="form-row">
                <label style="color: var(--accent-danger);">🔴 Critical Min Limit (°C):</label>
                <input type="number" id="modalTempMin" step="0.1" value="15.0">
            </div>
            <div class="form-row">
                <label style="color: var(--accent-warn);">🟡 Warning Low Min (°C):</label>
                <input type="number" id="modalTempWarnMin" step="0.1" value="18.0">
            </div>
        </div>

        <div class="form-grid-2">
            <div class="form-row">
                <label style="color: var(--accent-warn);">🟡 Warning High Max (°C):</label>
                <input type="number" id="modalTempWarnMax" step="0.1" value="30.0">
            </div>
            <div class="form-row">
                <label style="color: var(--accent-danger);">🔴 Critical Max Limit (°C):</label>
                <input type="number" id="modalTempMax" step="0.1" value="35.0">
            </div>
        </div>

        <hr style="border: 0; border-top: 1px solid var(--border); margin: 16px 0;">
        <h3 style="font-size: 14px; font-weight: 700; margin-bottom: 6px; color: var(--accent-cyan);">💧 Humidity Thresholds (% RH)</h3>
        <p style="font-size: 11px; color: var(--text-muted); margin-bottom: 12px;">🟢 Safe: Low Warn to High Warn &bull; 🟡 Warn: Buffer Zones &bull; 🔴 Out of Limit: Beyond Min/Max</p>

        <div class="form-grid-2">
            <div class="form-row">
                <label style="color: var(--accent-danger);">🔴 Critical Min Limit (%):</label>
                <input type="number" id="modalHumMin" step="0.1" value="20.0">
            </div>
            <div class="form-row">
                <label style="color: var(--accent-warn);">🟡 Warning Low Min (%):</label>
                <input type="number" id="modalHumWarnMin" step="0.1" value="35.0">
            </div>
        </div>

        <div class="form-grid-2">
            <div class="form-row">
                <label style="color: var(--accent-warn);">🟡 Warning High Max (%):</label>
                <input type="number" id="modalHumWarnMax" step="0.1" value="65.0">
            </div>
            <div class="form-row">
                <label style="color: var(--accent-danger);">🔴 Critical Max Limit (%):</label>
                <input type="number" id="modalHumMax" step="0.1" value="75.0">
            </div>
        </div>

        <div style="display: flex; gap: 10px; margin-top: 20px;">
            <button class="btn" style="flex: 2;" onclick="saveDeviceModal()">Save Device</button>
            <button class="btn secondary" style="flex: 1;" onclick="closeDeviceModal()">Cancel</button>
        </div>
    </div>
</div>

<!-- MODAL 2: BOTTOM-SIDEBAR WI-FI PROVISIONING (SMARTCONFIG) -->
<div id="wifiModal" class="modal-overlay">
    <div class="modal-card">
        <div class="modal-header">
            <h2>⚡ Wi-Fi Provisioning (ESP-Touch)</h2>
            <button class="close-btn" onclick="closeWifiModal()">✕</button>
        </div>
        <p style="font-size: 13px; color: var(--text-muted); margin-bottom: 14px;">Provision unconfigured ESP devices with your 2.4 GHz Wi-Fi credentials via SmartConfig UDP broadcast.</p>

        <!-- Reconfiguration Tip Callout -->
        <div style="background: rgba(245, 158, 11, 0.08); border: 1px solid rgba(245, 158, 11, 0.35); border-radius: 10px; padding: 10px 14px; margin-bottom: 16px; font-size: 12px; line-height: 1.5; color: #fbbf24;">
            <div style="display: flex; align-items: center; gap: 6px; font-weight: 700;">
                <span>⚠️</span> <span>Reconfiguring a Device Previously Paired to Another Wi-Fi:</span>
            </div>
            <div style="margin-top: 6px; color: var(--text-main); font-size: 11.5px; opacity: 0.95;">
                ESP hardware ignores SmartConfig broadcasts while connected to an old Wi-Fi router. To switch to a new network:
                <ol style="margin: 6px 0 0 18px; padding: 0; display: flex; flex-direction: column; gap: 3px;">
                    <li><strong>Hold Setup Button:</strong> Press & hold the physical <strong>"CONFIG" / "BOOT" / "PRG"</strong> button on the sensor for <strong>5–7 seconds</strong> until the LED begins blinking rapidly.</li>
                    <li><strong>Power-Cycle at New Site:</strong> If the old Wi-Fi is unavailable, unplug the sensor's power for 5 seconds and power it back on.</li>
                    <li><strong>Broadcast Credentials:</strong> Click <strong>"🚀 Start Wi-Fi Provisioning"</strong> below while the sensor LED is blinking.</li>
                </ol>
            </div>
        </div>

        <div class="form-row">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                <label style="margin-bottom: 0;">Discovered Area Wi-Fi Networks:</label>
                <button class="btn secondary small" id="btnScanNearbyWifi" onclick="scanNearbyWifiNetworks()" style="padding: 3px 10px; font-size: 11px;">📡 Scan Area Wi-Fi</button>
            </div>
            <select id="nearbyWifiSelect" onchange="onNearbyWifiSelected()">
                <option value="">-- Click 'Scan Area Wi-Fi' to detect SSIDs in area --</option>
            </select>
        </div>

        <div class="form-row">
            <label>Select Saved Wi-Fi Profile (Auto-Fill):</label>
            <select id="wifiRouterPresetSelect" onchange="applyRouterPreset()">
                <option value="">-- Choose from Defined Wi-Fi Networks --</option>
            </select>
        </div>

        <div class="form-row">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                <label style="margin-bottom: 0;">Wi-Fi SSID (2.4 GHz):</label>
                <button class="btn secondary small" onclick="openRenameWifiModalFromCurrent()" style="padding: 3px 8px; font-size: 11px; color: var(--accent-cyan); border-color: var(--accent-cyan);">🏷️ Rename / Set Alias</button>
            </div>
            <input type="text" id="wifiSsidInput" placeholder="Enter Wi-Fi Network Name">
        </div>

        <div class="form-row">
            <label>Wi-Fi Password:</label>
            <input type="password" id="wifiPwdInput" placeholder="Enter Wi-Fi Password">
        </div>

        <div class="form-row">
            <label>Host Network Adapter IP:</label>
            <input type="text" id="wifiHostIpInput" readonly>
        </div>

        <div style="display: flex; gap: 10px; margin-top: 16px;">
            <button id="wifiToggleBtn" class="btn" style="flex: 2;" onclick="toggleWifiConfig()">🚀 Start Wi-Fi Provisioning</button>
            <button id="wifiScanLanBtn" class="btn secondary" style="flex: 1;" onclick="triggerLanScan()">🔍 Scan LAN</button>
        </div>

        <!-- Live Provisioning Progress & Diagnostics Section -->
        <div id="wifiProgressSection" style="margin-top: 18px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px; padding: 16px;">
            <!-- Progress Header & Status Badge -->
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
                <div style="display: flex; align-items: center; gap: 8px;">
                    <div id="wifiLiveDot" style="width: 10px; height: 10px; border-radius: 50%; background: var(--text-muted);"></div>
                    <span style="font-size: 13px; font-weight: 700;" id="wifiStatusText">Ready / Idle</span>
                </div>
                <span id="wifiTimeBadge" style="font-size: 12px; font-weight: 700; color: var(--accent-cyan);">0s / 120s (0%)</span>
            </div>

            <!-- Animated Dynamic Progress Bar -->
            <div style="width: 100%; height: 14px; background: var(--bg-input); border-radius: 7px; overflow: hidden; position: relative; margin-bottom: 14px; border: 1px solid var(--border);">
                <div id="wifiProgressBarFill" style="height: 100%; width: 0%; background: linear-gradient(90deg, #6c5ce7, #00cec9); border-radius: 7px; transition: width 0.35s ease;"></div>
            </div>

            <!-- Real-time Stats Grid -->
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(115px, 1fr)); gap: 8px; margin-bottom: 14px;">
                <div style="background: var(--bg-input); padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Packets Sent</div>
                    <div id="wifiPacketsSentVal" style="font-size: 16px; font-weight: 800; color: var(--accent-cyan);">0</div>
                </div>
                <div style="background: var(--bg-input); padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Target SSID</div>
                    <div id="wifiTargetSsidVal" style="font-size: 12px; font-weight: 700; color: var(--text-main); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">--</div>
                </div>
                <div style="background: var(--bg-input); padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Remaining</div>
                    <div id="wifiRemainingVal" style="font-size: 16px; font-weight: 800; color: var(--accent-warn);">--</div>
                </div>
                <div style="background: var(--bg-input); padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Devices Joined</div>
                    <div id="wifiDevicesJoinedVal" style="font-size: 16px; font-weight: 800; color: var(--accent-green);">0</div>
                </div>
            </div>

            <!-- Newly Discovered Devices Callout Box -->
            <div id="wifiSuccessBox" style="display: none; background: rgba(0, 184, 148, 0.15); border: 1px solid var(--accent-green); border-radius: 10px; padding: 10px 14px; margin-bottom: 12px; font-size: 12px; color: var(--accent-green);">
                <strong id="wifiSuccessMsg">🎉 Device Connected!</strong>
            </div>

            <!-- Live Streaming Terminal Logs with Auto-Scroll -->
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                <span style="font-size: 11px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Activity & Diagnostic Log</span>
                <button class="btn secondary small" onclick="clearWifiLogs()" style="padding: 2px 8px; font-size: 10px;">Clear</button>
            </div>
            <div id="wifiLogBox" style="background: var(--bg-input); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; height: 110px; overflow-y: auto; font-family: 'JetBrains Mono', monospace; font-size: 11px; line-height: 1.5; color: #a4b0be;">
                Ready to provision or scan network.
            </div>
        </div>
    </div>
</div>

<!-- MODAL 3: ADD / EDIT WI-FI PROFILE -->
<div id="routerModal" class="modal-overlay">
    <div class="modal-card">
        <div class="modal-header">
            <h2 id="routerModalTitle">Save Wi-Fi Network Profile</h2>
            <button class="close-btn" onclick="closeRouterModal()">✕</button>
        </div>
        <input type="hidden" id="editRouterId" value="">
        
        <div class="form-row">
            <label>Custom Wi-Fi Name / Alias (Your Friendly Name):</label>
            <input type="text" id="modalRouterName" placeholder="e.g. Zenaca Healthcare 2G">
            <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">Give this Wi-Fi network an easy-to-remember name of your choice (e.g. <em>Zenaca Healthcare 2G</em>).</div>
        </div>

        <div class="form-row">
            <label>Actual Physical Wi-Fi SSID (Router Broadcast Name):</label>
            <input type="text" id="modalRouterSsid" placeholder="e.g. Airtel_9686683783">
            <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">The real Wi-Fi SSID that sensors and PC connect to for SmartConfig provisioning.</div>
        </div>

        <div class="form-grid-2">
            <div class="form-row">
                <label>Wi-Fi Password (Optional):</label>
                <input type="password" id="modalRouterPassword" placeholder="Saved for SmartConfig auto-fill">
            </div>
            <div class="form-row">
                <label>Subnet Prefix (/24):</label>
                <input type="text" id="modalRouterSubnet" placeholder="e.g. 192.168.1 or 192.168.0">
            </div>
        </div>

        <div class="form-grid-2">
            <div class="form-row">
                <label>Default Gateway IP:</label>
                <input type="text" id="modalRouterGateway" placeholder="e.g. 192.168.1.1">
            </div>
            <div class="form-row">
                <label>Plant / Area Notes:</label>
                <input type="text" id="modalRouterNotes" placeholder="e.g. SMT Line 1 / Zenaca Healthcare Plant">
            </div>
        </div>

        <div class="card-footer">
            <button class="btn" style="flex: 2;" onclick="saveRouterModal()">Save Router Profile</button>
            <button class="btn secondary" style="flex: 1;" onclick="closeRouterModal()">Cancel</button>
        </div>
    </div>
</div>

<!-- MODAL 4: DEVICE DETAIL INTERACTIVE GRAPH MODAL -->
<div id="deviceGraphModal" class="modal-overlay">
    <div class="modal-card" style="max-width: 860px; width: 95%;">
        <div class="modal-header">
            <div>
                <h2 id="graphModalTitle">Device Telemetry Trends</h2>
                <div id="graphModalMeta" style="font-size: 12px; color: var(--text-muted); margin-top: 2px;"></div>
            </div>
            <button class="close-btn" onclick="closeDeviceGraphModal()">✕</button>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; flex-wrap: wrap; gap: 10px;">
            <div class="time-range-pills" id="modalTimePills">
                <button class="time-pill" data-hours="0.25" onclick="setModalTimeRange(0.25)">15m</button>
                <button class="time-pill" data-hours="1" onclick="setModalTimeRange(1)">1h</button>
                <button class="time-pill" data-hours="4" onclick="setModalTimeRange(4)">4h</button>
                <button class="time-pill" data-hours="8" onclick="setModalTimeRange(8)">8h</button>
                <button class="time-pill" data-hours="12" onclick="setModalTimeRange(12)">12h</button>
                <button class="time-pill active" data-hours="24" onclick="setModalTimeRange(24)">24h</button>
                <button class="time-pill" data-hours="168" onclick="setModalTimeRange(168)">7d</button>
            </div>
            <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                <button type="button" class="btn small" id="modalToggleCritBtn" onclick="toggleLimitVisibility('critical')" style="padding: 5px 10px; font-size: 11px; font-weight: 700; border: 1px solid #ff4757; background: rgba(255, 71, 87, 0.2); color: #ff4757; cursor: pointer; transition: all 0.2s ease;" title="Click to show or hide 🔴 Critical Limit Lines">
                    <span id="modalCritIcon">🔴</span> Critical: <strong id="modalCritStatus">ON</strong>
                </button>
                <button type="button" class="btn small" id="modalToggleWarnBtn" onclick="toggleLimitVisibility('warning')" style="padding: 5px 10px; font-size: 11px; font-weight: 700; border: 1px solid #ffa502; background: rgba(255, 165, 2, 0.2); color: #ffa502; cursor: pointer; transition: all 0.2s ease;" title="Click to show or hide 🟡 Warning Limit Lines">
                    <span id="modalWarnIcon">🟡</span> Warning: <strong id="modalWarnStatus">ON</strong>
                </button>
                <button class="btn secondary small" onclick="exportModalDeviceCSV()">📥 Export CSV</button>
            </div>
        </div>

        <div class="chart-wrapper" style="padding: 16px; margin-bottom: 16px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; flex-wrap: wrap; gap: 6px;">
                <div style="font-size: 13px; font-weight: 700; color: #ff7675;">🌡️ Temperature History (°C)</div>
                <span style="font-size: 11px; color: var(--text-muted);"><span style="color: #ff4757; font-weight: 700;">🔴 Critical</span> &bull; <span style="color: #ffa502; font-weight: 700;">🟡 Warning</span> Limit Lines</span>
            </div>
            <div style="height: 200px; position: relative;">
                <canvas id="modalTempChart"></canvas>
            </div>
        </div>

        <div class="chart-wrapper" style="padding: 16px; margin-bottom: 0;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; flex-wrap: wrap; gap: 6px;">
                <div style="font-size: 13px; font-weight: 700; color: #00cec9;">💧 Relative Humidity History (% RH)</div>
                <span style="font-size: 11px; color: var(--text-muted);"><span style="color: #ff4757; font-weight: 700;">🔴 Critical</span> &bull; <span style="color: #ffa502; font-weight: 700;">🟡 Warning</span> Limit Lines</span>
            </div>
            <div style="height: 200px; position: relative;">
                <canvas id="modalHumChart"></canvas>
            </div>
        </div>
    </div>
</div>

<!-- MODAL 5: CUSTOMER NETWORK AUTO-DISCOVERY & ADOPTION WIZARD -->
<div id="customerDiscoveryModal" class="modal-overlay">
    <div class="modal-card" style="max-width: 860px; width: 95%;">
        <div class="modal-header">
            <div>
                <h2>🔍 Customer Network Auto-Discovery & Sensor Adoption</h2>
                <div style="font-size: 12px; color: var(--text-muted); margin-top: 2px;">
                    Scan the connected customer Wi-Fi subnet to instantly discover, test, and adopt all online IoT loggers.
                </div>
            </div>
            <button class="close-btn" onclick="closeCustomerDiscoveryModal()">✕</button>
        </div>

        <div style="background: var(--bg-input); border: 1px solid var(--border); border-radius: 12px; padding: 14px 18px; margin-bottom: 18px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
            <div>
                <div style="font-size: 11px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">Active Connected Subnet</div>
                <div style="font-size: 16px; font-weight: 800; color: var(--accent-cyan);" id="discActiveSubnetText">Subnet detecting...</div>
            </div>
            <div style="display: flex; gap: 8px; align-items: center;">
                <input type="text" id="discCustomSubnetInput" placeholder="Subnet Prefix" style="width: 140px; padding: 6px 10px; font-size: 12px;">
                <button class="btn small" id="btnRunCustomerScan" onclick="runActiveCustomerScan()">🔍 Scan Subnet (1-254)</button>
            </div>
        </div>

        <div id="customerScanProgressBox" style="display: none; margin-bottom: 14px; font-size: 12px; color: var(--accent-warn);">
            ⏳ Probing subnet hosts across Modbus TCP (Port 502) & HTTP and testing telemetry... Please wait ~2 seconds.
        </div>

        <!-- Discovered Devices Table -->
        <div style="max-height: 280px; overflow-y: auto; margin-bottom: 18px;">
            <table class="data-table">
                <thead>
                    <tr>
                        <th>Device IP</th>
                        <th>Protocol</th>
                        <th>Status</th>
                        <th>Live Sensor Reading</th>
                        <th>Action</th>
                    </tr>
                </thead>
                <tbody id="customerDiscoveredBody">
                    <tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 24px;">Click "Scan Subnet" to search for all active IoT sensors on this customer network.</td></tr>
                </tbody>
            </table>
        </div>

        <div class="card-footer" style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
            <div id="customerScanSummary" style="font-size: 12px; color: var(--text-muted);">0 devices ready for adoption.</div>
            <div style="display: flex; gap: 10px;">
                <button class="btn secondary" id="btnRebindOffline" onclick="autoRebindOfflineDevices()" disabled>🔄 Rebind Offline Devices to Found IPs</button>
                <button class="btn" id="btnAdoptAllFound" onclick="adoptAllFoundDevices()" disabled>✓ Adopt All & Start Live Polling</button>
            </div>
        </div>
    </div>
</div>

<!-- MODAL 6: RENAME WI-FI NETWORK WINDOW -->
<div id="renameWifiModal" class="modal-overlay">
    <div class="modal-card" style="max-width: 580px;">
        <div class="modal-header">
            <div>
                <h2>🏷️ Rename Wi-Fi Network & Set Friendly Name</h2>
                <div style="font-size: 12px; color: var(--text-muted); margin-top: 2px;">Assign an intuitive plant/room alias to any physical Wi-Fi SSID.</div>
            </div>
            <button class="close-btn" onclick="closeRenameWifiModal()">✕</button>
        </div>
        <input type="hidden" id="modalRenameRouterId" value="">

        <div class="form-row">
            <label>Physical Broadcast SSID (Network Name):</label>
            <input type="text" id="modalRenamePhysicalSsid" placeholder="e.g. TP-Link_5G_ZoneA or Airtel_9686683783">
            <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">The actual SSID transmitted by the wireless access point.</div>
        </div>

        <div class="form-row">
            <label style="color: var(--accent-cyan);">Custom Friendly Name / Alias (Your Custom Name):</label>
            <input type="text" id="modalRenameFriendlyName" placeholder="e.g. Zenaca Healthcare 2G or SMT Floor Primary">
            <div style="font-size: 11px; color: var(--accent-cyan); margin-top: 4px;">This custom name will appear throughout the dashboard and reports.</div>
        </div>

        <div class="form-grid-2">
            <div class="form-row">
                <label>Wi-Fi Password (Optional):</label>
                <input type="password" id="modalRenamePassword" placeholder="Saved for 1-click auto-fill">
            </div>
            <div class="form-row">
                <label>Subnet Prefix (/24):</label>
                <input type="text" id="modalRenameSubnet" placeholder="e.g. 192.168.0">
            </div>
        </div>

        <div class="form-grid-2">
            <div class="form-row">
                <label>Default Gateway IP:</label>
                <input type="text" id="modalRenameGateway" placeholder="e.g. 192.168.0.1">
            </div>
            <div class="form-row">
                <label>Plant / Area Notes:</label>
                <input type="text" id="modalRenameNotes" placeholder="e.g. Main Production Line">
            </div>
        </div>

        <div class="card-footer" style="display: flex; gap: 10px; margin-top: 16px;">
            <button class="btn" style="flex: 2;" onclick="saveRenameWifiModal()">💾 Save Custom Wi-Fi Name</button>
            <button class="btn secondary" style="flex: 1;" onclick="closeRenameWifiModal()">Cancel</button>
        </div>
    </div>
</div>

<!-- MODAL 7: DEVICE HARDWARE CONNECTION & DIAGNOSTICS -->
<div id="deviceDiagnosticsModal" class="modal-overlay">
    <div class="modal-card" style="max-width: 580px;">
        <div class="modal-header">
            <div>
                <h2>🧪 Hardware Connection & Diagnostics</h2>
                <div style="font-size: 12px; color: var(--text-muted); margin-top: 2px;">Real-time socket ping & sensor register test.</div>
            </div>
            <button class="close-btn" onclick="closeDiagnosticsModal()">✕</button>
        </div>

        <div style="background: var(--bg-input); border: 1px solid var(--border); border-radius: 12px; padding: 18px; margin-bottom: 16px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                <div>
                    <h3 id="diagDevName" style="font-size: 15px; font-weight: 800;">Device Name</h3>
                    <div id="diagDevIp" style="font-size: 12px; color: var(--text-muted); font-family: 'JetBrains Mono';">IP: --</div>
                </div>
                <span id="diagStatusBadge" class="badge normal">TESTING...</span>
            </div>

            <div id="diagProgressBox" style="font-size: 12px; color: var(--accent-warn); margin-bottom: 10px;">
                ⏳ Opening TCP connection and querying sensor registers...
            </div>

            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 12px;">
                <div style="background: var(--bg-card); padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <div style="font-size: 10px; font-weight: 700; color: var(--text-muted);">Latency</div>
                    <div id="diagLatencyVal" style="font-size: 14px; font-weight: 800; color: var(--accent-cyan);">-- ms</div>
                </div>
                <div style="background: var(--bg-card); padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <div style="font-size: 10px; font-weight: 700; color: var(--text-muted);">Temperature</div>
                    <div id="diagTempVal" style="font-size: 14px; font-weight: 800; color: #ff7675;">--.- °C</div>
                </div>
                <div style="background: var(--bg-card); padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <div style="font-size: 10px; font-weight: 700; color: var(--text-muted);">Humidity</div>
                    <div id="diagHumVal" style="font-size: 14px; font-weight: 800; color: #00cec9;">--.- %</div>
                </div>
            </div>

            <div style="font-size: 11px; font-weight: 700; color: var(--text-muted); text-transform: uppercase; margin-bottom: 4px;">Diagnostic Result:</div>
            <div id="diagResultLog" style="font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--text-main); line-height: 1.5; background: var(--bg-card); border: 1px solid var(--border); border-radius: 8px; padding: 10px;">
                Probing...
            </div>
        </div>

        <div style="display: flex; justify-content: flex-end;">
            <button class="btn secondary" onclick="closeDiagnosticsModal()">Close</button>
        </div>
    </div>
</div>

<!-- MODAL 8: ORGANIZATION & LOGO BRANDING SETTINGS -->
<div id="orgBrandingModal" class="modal-overlay">
    <div class="modal-card" style="max-width: 560px;">
        <div class="modal-header">
            <div>
                <h2>🏢 Organization & Logo Branding</h2>
                <div style="font-size: 12px; color: var(--text-muted); margin-top: 2px;">Customize company name, subtitle, and branding logo across the dashboard and PDF reports.</div>
            </div>
            <button class="close-btn" onclick="closeOrgBrandingModal()">✕</button>
        </div>

        <div class="form-row">
            <label>Organization / Company Name:</label>
            <input type="text" id="orgNameInput" placeholder="e.g. Zenaca Healthcare Labs or Acme Production Floor" oninput="updateBrandingPreview()">
            <div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">Appears on top headers, sidebar branding, email alerts, and audit reports.</div>
        </div>

        <div class="form-row">
            <label>Platform Subtitle / Tagline:</label>
            <input type="text" id="orgSubtitleInput" placeholder="e.g. Environmental Telemetry & Compliance Platform" oninput="updateBrandingPreview()">
        </div>

        <div class="form-row">
            <label>Organization Logo Source:</label>
            <div style="display: flex; gap: 8px; margin-bottom: 10px;">
                <button type="button" class="btn small" id="btnLogoTabUpload" onclick="setLogoTab('upload')">📁 Upload Image</button>
                <button type="button" class="btn small secondary" id="btnLogoTabEmoji" onclick="setLogoTab('emoji')">✨ Preset Icon</button>
                <button type="button" class="btn small secondary" id="btnLogoTabUrl" onclick="setLogoTab('url')">🔗 Image URL</button>
            </div>

            <!-- Upload Section -->
            <div id="logoSectionUpload" style="background: var(--bg-input); border: 2px dashed var(--border); border-radius: 10px; padding: 16px; text-align: center;">
                <input type="file" id="orgLogoFileInput" accept="image/png, image/jpeg, image/svg+xml, image/webp" style="display: none;" onchange="handleLogoFileSelect(event)">
                <div style="font-size: 28px; margin-bottom: 6px;">🖼️</div>
                <div style="font-size: 13px; font-weight: 700; margin-bottom: 4px;">Select PNG, JPG, or SVG Logo</div>
                <div style="font-size: 11px; color: var(--text-muted); margin-bottom: 12px;">Saved locally in database (100% offline standalone)</div>
                <button type="button" class="btn small" onclick="document.getElementById('orgLogoFileInput').click()">Choose Image File</button>
            </div>

            <!-- Emoji Section -->
            <div id="logoSectionEmoji" style="display: none; background: var(--bg-input); border: 1px solid var(--border); border-radius: 10px; padding: 12px;">
                <div style="font-size: 11px; color: var(--text-muted); margin-bottom: 8px;">Pick an industrial / corporate icon:</div>
                <div style="display: flex; gap: 8px; flex-wrap: wrap;">
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('⚙️')" style="font-size: 16px; padding: 6px 12px;">⚙️</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('🌡️')" style="font-size: 16px; padding: 6px 12px;">🌡️</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('🏥')" style="font-size: 16px; padding: 6px 12px;">🏥</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('🏭')" style="font-size: 16px; padding: 6px 12px;">🏭</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('🔬')" style="font-size: 16px; padding: 6px 12px;">🔬</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('🏢')" style="font-size: 16px; padding: 6px 12px;">🏢</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('🧪')" style="font-size: 16px; padding: 6px 12px;">🧪</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('❄️')" style="font-size: 16px; padding: 6px 12px;">❄️</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('⚡')" style="font-size: 16px; padding: 6px 12px;">⚡</button>
                    <button type="button" class="btn small secondary" onclick="selectPresetEmoji('💊')" style="font-size: 16px; padding: 6px 12px;">💊</button>
                </div>
            </div>

            <!-- URL Section -->
            <div id="logoSectionUrl" style="display: none; background: var(--bg-input); border: 1px solid var(--border); border-radius: 10px; padding: 12px;">
                <input type="text" id="orgLogoUrlInput" placeholder="https://example.com/logo.png or data:image/..." oninput="onLogoUrlInput(this.value)" style="width: 100%;">
            </div>
        </div>

        <!-- Live Branding Preview Card -->
        <div style="background: var(--bg-card); border: 1px solid var(--border); border-radius: 12px; padding: 14px; margin-top: 14px;">
            <div style="font-size: 11px; font-weight: 700; color: var(--text-muted); text-transform: uppercase; margin-bottom: 8px; letter-spacing: 0.5px;">Live Preview</div>
            <div style="display: flex; align-items: center; gap: 12px; background: var(--bg-body); padding: 12px; border-radius: 10px; border: 1px solid var(--border);">
                <div id="previewLogoBox" style="width: 44px; height: 44px; border-radius: 10px; background: linear-gradient(135deg, #f59e0b, #d97706); display: flex; align-items: center; justify-content: center; font-size: 22px; overflow: hidden; flex-shrink: 0;">⚙️</div>
                <div style="flex: 1; min-width: 0;">
                    <div id="previewOrgName" style="font-size: 16px; font-weight: 900; color: var(--text-main); letter-spacing: 0.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">BRASSWORK IoT</div>
                    <div id="previewOrgSubtitle" style="font-size: 11px; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">Enterprise Telemetry & Monitoring</div>
                </div>
            </div>
        </div>

        <div class="card-footer" style="display: flex; gap: 10px; margin-top: 18px;">
            <button class="btn" style="flex: 2;" onclick="saveOrgBranding()">💾 Save & Apply Branding</button>
            <button class="btn secondary" style="flex: 1;" onclick="resetOrgBrandingDefault()">↺ Reset</button>
            <button class="btn secondary" style="flex: 1;" onclick="closeOrgBrandingModal()">Cancel</button>
        </div>
    </div>
</div>

<script>
    let allDevices = [];
    let allRouters = [];
    let currentTheme = 'cyberpunk';
    let daylightEnabled = false;

    // Navigation Switcher
    function switchView(viewName) {
        document.querySelectorAll('.view-section').forEach(el => el.classList.remove('active'));
        document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));

        const target = document.getElementById(`view-${viewName}`);
        if (target) target.classList.add('active');

        // Highlight nav item
        const navMap = {'dashboard': 0, 'analytics': 1, 'alarms': 2, 'devices': 3, 'routers': 4, 'escalation': 5, 'backups': 6};
        const items = document.querySelectorAll('.nav-item');
        if (items[navMap[viewName]]) items[navMap[viewName]].classList.add('active');

        if (viewName === 'analytics') loadAnalyticsData();
        if (viewName === 'alarms') loadAlarmsData();
        if (viewName === 'devices') loadDeviceManager();
        if (viewName === 'routers') loadRouterConfigs();
        if (viewName === 'escalation') loadEscalationSettings();
        if (viewName === 'backups') loadBackupSettings();
    }

    // Theme Management & Daylight Auto-Switch
    function setTheme(theme) {
        currentTheme = theme;
        document.body.setAttribute('data-theme', theme);
        document.querySelectorAll('.theme-btn').forEach(btn => btn.classList.remove('active'));
        if (theme === 'cyberpunk') {
            const b1 = document.getElementById('btnCyberpunk'); if (b1) b1.classList.add('active');
            const h1 = document.getElementById('hdrBtnCyberpunk'); if (h1) h1.classList.add('active');
        }
        if (theme === 'slate') {
            const b2 = document.getElementById('btnSlate'); if (b2) b2.classList.add('active');
            const h2 = document.getElementById('hdrBtnSlate'); if (h2) h2.classList.add('active');
        }
        if (theme === 'light') {
            const b3 = document.getElementById('btnLight'); if (b3) b3.classList.add('active');
            const h3 = document.getElementById('hdrBtnLight'); if (h3) h3.classList.add('active');
        }
        fetch('/api/settings', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ theme: currentTheme, daylight_mode: daylightEnabled ? 1 : 0 })
        });
    }

    function toggleDaylightMode() {
        daylightEnabled = !daylightEnabled;
        document.getElementById('daylightStatus').innerText = daylightEnabled ? 'ON' : 'OFF';
        document.getElementById('daylightStatus').style.color = daylightEnabled ? 'var(--accent-green)' : 'var(--accent-cyan)';
        checkDaylightTheme();
    }

    function checkDaylightTheme() {
        if (!daylightEnabled) return;
        const hour = new Date().getHours();
        // Daytime: 06:00 to 18:30 -> Clean Light; Nighttime: Cyberpunk / Slate
        if (hour >= 6 && hour < 19) {
            setTheme('light');
        } else {
            setTheme('cyberpunk');
        }
    }

    // Live Clock
    setInterval(() => {
        const now = new Date();
        document.getElementById('liveClock').innerText = now.toTimeString().split(' ')[0];
        if (daylightEnabled && now.getSeconds() === 0) checkDaylightTheme();
    }, 1000);

    // Live Telemetry Poller (Every 1 second)
    async function pollLiveTelemetry() {
        try {
            const res = await fetch('/api/telemetry/live');
            if (res.ok) {
                allDevices = await res.json();
                renderDashboard(allDevices);
                updateKPISummaries(allDevices);
            }
        } catch(e) {}
    }

    function renderDashboard(devices) {
        const grid = document.getElementById('devicesGrid');
        const search = document.getElementById('deviceSearchInput').value.trim().toLowerCase();
        const routerSubnet = document.getElementById('routerFilter') ? document.getElementById('routerFilter').value : 'all';
        const loc = document.getElementById('locationFilter').value;
        const status = document.getElementById('statusFilter').value;

        // Populate location filter dropdown dynamically without clobbering active user selection
        const locSet = new Set(['all']);
        devices.forEach(d => { if (d.location) locSet.add(d.location); });
        const locSelect = document.getElementById('locationFilter');
        const currentLoc = locSelect.value;
        const locArray = Array.from(locSet);
        if (locSelect.options.length !== locArray.length) {
            locSelect.innerHTML = locArray.map(l => `<option value="${l}">${l === 'all' ? 'All Locations' : l}</option>`).join('');
            if (locSet.has(currentLoc)) locSelect.value = currentLoc;
        }

        const filtered = devices.filter(d => {
            const dName = (d.name || '').toLowerCase();
            const dIp = (d.ip || '').toLowerCase();
            const dLoc = (d.location || '').toLowerCase();
            const dStatus = (d.status || '').toLowerCase().replace(/_/g, ' ');

            let matchSearch = true;
            if (search) {
                matchSearch = dName.includes(search) ||
                              dIp.includes(search) ||
                              dLoc.includes(search) ||
                              dStatus.includes(search) ||
                              (search === 'out of limit' && (d.status === 'OUT_OF_LIMIT' || d.status === 'CRITICAL')) ||
                              (search === 'warning' && d.status === 'WARNING') ||
                              ((search === 'within limits' || search === 'normal') && (d.status === 'WITHIN_LIMITS' || d.status === 'NORMAL')) ||
                              (search === 'offline' && (d.status === 'OFFLINE' || !d.is_online));
            }

            const matchRouter = (routerSubnet === 'all') || (d.ip && d.ip.startsWith(routerSubnet + '.'));
            const matchLoc = loc === 'all' || d.location === loc;

            let matchStatus = false;
            if (status === 'all') {
                matchStatus = true;
            } else if (status === 'ONLINE') {
                matchStatus = Boolean(d.is_online && d.status !== 'OFFLINE');
            } else if (status === 'WITHIN_LIMITS') {
                matchStatus = (d.status === 'WITHIN_LIMITS' || d.status === 'NORMAL');
            } else if (status === 'WARNING') {
                matchStatus = (d.status === 'WARNING');
            } else if (status === 'OUT_OF_LIMIT') {
                matchStatus = (d.status === 'OUT_OF_LIMIT' || d.status === 'CRITICAL');
            } else if (status === 'OFFLINE') {
                matchStatus = (d.status === 'OFFLINE' || !d.is_online);
            } else {
                matchStatus = (d.status === status);
            }

            return matchSearch && matchRouter && matchLoc && matchStatus;
        });

        if (filtered.length === 0) {
            grid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 48px; color: var(--text-muted); font-size: 15px;">
                No configured devices match your search or filter. Try selecting "All Statuses" or click "+ Add Device".
            </div>`;
            return;
        }

        grid.innerHTML = filtered.map(d => {
            const tVal = d.temp_c;
            const hVal = d.hum_pct;

            // Temp Status Evaluation
            const isTempOut = tVal !== null && (tVal < d.temp_min || tVal > d.temp_max);
            const isTempWarn = tVal !== null && ((tVal >= d.temp_min && tVal < d.temp_warn_min) || (tVal > d.temp_warn_max && tVal <= d.temp_max));
            const tempBoxClass = isTempOut ? 'breach' : (isTempWarn ? 'warning' : 'within-limits');

            // Humidity Status Evaluation
            const isHumOut = hVal !== null && (hVal < d.hum_min || hVal > d.hum_max);
            const isHumWarn = hVal !== null && ((hVal >= d.hum_min && hVal < d.hum_warn_min) || (hVal > d.hum_warn_max && hVal <= d.hum_max));
            const humBoxClass = isHumOut ? 'breach' : (isHumWarn ? 'warning' : 'within-limits');

            // Card & Badge Class & Label
            let cardClass = 'device-card';
            let badgeClass = 'normal';
            let badgeText = 'WITHIN LIMITS';

            if (!d.is_online || d.status === 'OFFLINE') {
                cardClass = 'device-card offline';
                badgeClass = 'offline';
                badgeText = 'OFFLINE';
            } else if (d.status === 'OUT_OF_LIMIT' || d.status === 'CRITICAL' || isTempOut || isHumOut) {
                cardClass = 'device-card critical';
                badgeClass = 'out_of_limit';
                badgeText = 'OUT OF LIMIT';
            } else if (d.status === 'WARNING' || isTempWarn || isHumWarn) {
                cardClass = 'device-card warning';
                badgeClass = 'warning';
                badgeText = 'WARNING';
            } else {
                cardClass = 'device-card within-limits';
                badgeClass = 'within_limits';
                badgeText = 'WITHIN LIMITS';
            }

            const ackBadge = d.is_acknowledged ? `<span class="badge" style="background: rgba(0, 184, 148, 0.15); color: var(--accent-green); border: 1px solid var(--accent-green); font-size: 10px;">✓ Acknowledged</span>` : '';
            const unackActionBtn = (d.active_alarm && !d.is_acknowledged) ? `<button class="btn small" style="background: var(--accent-warn); color: #000; font-weight: 700;" onclick="acknowledgeAlarm(${d.active_alarm.id})">⚠️ Acknowledge</button>` : '';

            return `
            <div class="${cardClass}">
                <div class="card-top">
                    <div>
                        <div class="device-title">${d.name}</div>
                        <div class="device-meta"><strong style="color: var(--accent-cyan);">📶 ${d.wifi_name || 'Wi-Fi'}</strong> &bull; ${d.ip} &bull; ${d.location}</div>
                    </div>
                    <div style="display: flex; gap: 6px; align-items: center;">
                        <div class="badge ${badgeClass}">${badgeText}</div>
                        ${ackBadge}
                    </div>
                </div>

                <div class="gauges-row">
                    <div class="gauge-box ${tempBoxClass}">
                        <div class="gauge-label" style="color: #ff7675;">🌡 Temperature</div>
                        <div class="gauge-val">${tVal !== null ? tVal.toFixed(1) + ' °C' : '--.-'}</div>
                        <div class="gauge-limit">Limit: ${d.temp_min}°–${d.temp_max}° <span style="opacity:0.8;">(Warn: ${d.temp_warn_min}°–${d.temp_warn_max}°)</span></div>
                    </div>
                    <div class="gauge-box ${humBoxClass}">
                        <div class="gauge-label" style="color: #74b9ff;">💧 Humidity</div>
                        <div class="gauge-val">${hVal !== null ? hVal.toFixed(1) + ' %' : '--.-'}</div>
                        <div class="gauge-limit">Limit: ${d.hum_min}%–${d.hum_max}% <span style="opacity:0.8;">(Warn: ${d.hum_warn_min}%–${d.hum_warn_max}%)</span></div>
                    </div>
                </div>

                <div class="sparkline-container">
                    <svg class="sparkline-svg" viewBox="0 0 100 25" preserveAspectRatio="none">
                        ${renderSparklinePath(d.sparkline_temp || [], '#ff7675')}
                        ${renderSparklinePath(d.sparkline_hum || [], '#74b9ff')}
                    </svg>
                </div>

                <div class="card-footer">
                    <div>Last update: ${d.last_seen ? d.last_seen.split(' ')[1] : '--'}</div>
                    <div class="card-actions">
                        ${unackActionBtn}
                        <button class="btn secondary small" onclick="openDeviceGraphModal(${d.id})">📈 Graph</button>
                        <button class="btn secondary small" onclick="openEditDeviceModal(${d.id})">⚙️ Limits</button>
                    </div>
                </div>
            </div>`;
        }).join('');
    }

    function renderSparklinePath(points, color) {
        if (!points || points.length < 2) return '';
        const min = Math.min(...points);
        const max = Math.max(...points);
        const range = max - min || 1;
        const coords = points.map((p, i) => {
            const x = (i / (points.length - 1)) * 100;
            const y = 22 - ((p - min) / range) * 18;
            return `${x},${y}`;
        }).join(' ');
        return `<polyline fill="none" stroke="${color}" stroke-width="2" points="${coords}" stroke-linecap="round" stroke-linejoin="round"/>`;
    }

    function updateKPISummaries(devices) {
        const total = devices.length;
        const online = devices.filter(d => d.is_online).length;
        const outOfLimits = devices.filter(d => d.is_online && (d.status === 'OUT_OF_LIMIT' || d.status === 'CRITICAL')).length;
        const warnings = devices.filter(d => d.is_online && d.status === 'WARNING').length;
        const withinLimits = devices.filter(d => d.is_online && (d.status === 'WITHIN_LIMITS' || d.status === 'NORMAL')).length;

        document.getElementById('kpiTotalDevices').innerText = total;
        document.getElementById('kpiOnlineDevices').innerText = `${online} Online`;
        document.getElementById('kpiCriticalAlarms').innerText = outOfLimits;
        document.getElementById('kpiWarningAlarms').innerText = warnings;
        if (document.getElementById('kpiWithinLimits')) {
            document.getElementById('kpiWithinLimits').innerText = withinLimits;
        }

        // Badge on sidebar shows UNACKNOWLEDGED alarms
        const badge = document.getElementById('alarmCountBadge');
        const unackAlarmsCount = devices.filter(d => d.active_alarm && (d.active_alarm.stage === 'LEVEL1' || d.active_alarm.stage === 'LEVEL2')).length;
        if (unackAlarmsCount > 0) {
            badge.style.display = 'inline-block';
            badge.innerText = unackAlarmsCount;
        } else {
            badge.style.display = 'none';
        }

        const validTemps = devices.filter(d => d.temp_c !== null).map(d => d.temp_c);
        const validHums = devices.filter(d => d.hum_pct !== null).map(d => d.hum_pct);

        if (validTemps.length > 0) {
            const avgT = (validTemps.reduce((a, b) => a + b, 0) / validTemps.length).toFixed(1);
            document.getElementById('kpiAvgTemp').innerText = `${avgT} °C`;
        }
        if (validHums.length > 0) {
            const avgH = (validHums.reduce((a, b) => a + b, 0) / validHums.length).toFixed(1);
            document.getElementById('kpiAvgHum').innerText = `${avgH} %`;
        }
    }

    function setStatusFilter(statusVal) {
        document.getElementById('statusFilter').value = statusVal;
        filterDevices();
    }

    function filterDevices() {
        renderDashboard(allDevices);
    }

    // --- VIEW 2: ANALYTICS & TRENDS JAVASCRIPT (WITH DISCONNECT CONTINUITY & GAP DETECTION) ---
    let tempChartInstance = null;
    let humChartInstance = null;
    let modalTempChartInstance = null;
    let modalHumChartInstance = null;
    let currentAnalyticsHours = 24.0;
    let currentModalHours = 24.0;
    let currentModalDeviceId = null;
    let showCriticalLimits = true;
    let showWarningLimits = true;

    function toggleLimitVisibility(type) {
        if (type === 'critical') {
            showCriticalLimits = !showCriticalLimits;
        } else if (type === 'warning') {
            showWarningLimits = !showWarningLimits;
        }
        updateLimitToggleButtonsUI();

        // Refresh active chart views immediately
        if (document.getElementById('view-analytics').classList.contains('active')) {
            loadAnalyticsData();
        }
        if (currentModalDeviceId && document.getElementById('deviceGraphModal').classList.contains('active')) {
            setModalTimeRange(currentModalHours || 24.0);
        }
    }

    function updateLimitToggleButtonsUI() {
        const critBtns = [
            document.getElementById('toggleCritLimitsBtn'),
            document.getElementById('tempToggleCritBtn'),
            document.getElementById('humToggleCritBtn'),
            document.getElementById('modalToggleCritBtn')
        ];
        const warnBtns = [
            document.getElementById('toggleWarnLimitsBtn'),
            document.getElementById('tempToggleWarnBtn'),
            document.getElementById('humToggleWarnBtn'),
            document.getElementById('modalToggleWarnBtn')
        ];

        critBtns.forEach(btn => {
            if (!btn) return;
            btn.style.background = showCriticalLimits ? 'rgba(255, 71, 87, 0.2)' : 'var(--bg-input)';
            btn.style.opacity = showCriticalLimits ? '1' : '0.55';
            btn.style.borderColor = showCriticalLimits ? '#ff4757' : 'var(--border)';
            const txt = btn.querySelector('.crit-text') || btn.querySelector('strong');
            const icon = btn.querySelector('.crit-icon') || btn.querySelector('span');
            if (txt) txt.innerText = showCriticalLimits ? 'ON' : 'OFF';
            if (icon) icon.innerText = showCriticalLimits ? '🔴' : '⚪';
        });

        warnBtns.forEach(btn => {
            if (!btn) return;
            btn.style.background = showWarningLimits ? 'rgba(255, 165, 2, 0.2)' : 'var(--bg-input)';
            btn.style.opacity = showWarningLimits ? '1' : '0.55';
            btn.style.borderColor = showWarningLimits ? '#ffa502' : 'var(--border)';
            const txt = btn.querySelector('.warn-text') || btn.querySelector('strong');
            const icon = btn.querySelector('.warn-icon') || btn.querySelector('span');
            if (txt) txt.innerText = showWarningLimits ? 'ON' : 'OFF';
            if (icon) icon.innerText = showWarningLimits ? '🟡' : '⚪';
        });
    }

    /**
     * Processes time-series telemetry records and detects disconnect gaps.
     * When consecutive samples are separated by > 180 seconds (e.g. laptop or sensor offline for 8 hours),
     * a null gap point is inserted with spanGaps: false.
     * This cleanly displays the earlier data (8h back), shows an offline gap break, and resumes continuation smoothly upon reconnect!
     */
    function processTelemetryForChart(history, hours) {
        const labels = [];
        const tempData = [];
        const humData = [];
        let lastEpoch = null;
        let gapCount = 0;

        history.forEach((h) => {
            const ep = h.epoch_sec || (h.timestamp ? new Date(h.timestamp.replace(' ', 'T')).getTime() / 1000 : null);
            const timeLabel = h.timestamp ? (hours <= 24 ? h.timestamp.split(' ')[1] : h.timestamp.slice(5, 16)) : '';

            if (lastEpoch !== null && ep !== null) {
                const diffSec = ep - lastEpoch;
                if (diffSec > 180) { // Disconnect gap > 3 minutes (e.g. 8 hours)
                    gapCount++;
                    const gapMins = Math.round(diffSec / 60);
                    const gapLabel = gapMins >= 60 ? `[Offline ${(gapMins/60).toFixed(1)}h]` : `[Offline ${gapMins}m]`;
                    labels.push(gapLabel);
                    tempData.push(null);
                    humData.push(null);
                }
            }

            labels.push(timeLabel);
            tempData.push(h.temp_c);
            humData.push(h.hum_pct);
            lastEpoch = ep;
        });

        return { labels, tempData, humData, gapCount };
    }

    function createOrUpdateChart(canvasId, existingChart, labels, dataPoints, labelText, strokeColor, fillColor, unit, limits = null) {
        const el = document.getElementById(canvasId);
        if (!el) return null;
        const ctx = el.getContext('2d');
        if (existingChart) existingChart.destroy();

        const isLight = document.body.getAttribute('data-theme') === 'light';
        const gridColor = isLight ? 'rgba(0,0,0,0.06)' : 'rgba(255,255,255,0.06)';
        const textColor = isLight ? '#64748b' : '#8e9bb2';

        // If no data points exist, create placeholder labels so limit lines still render
        const chartLabels = labels.length > 0 ? labels : ['--:--', '--:--'];
        const chartData = labels.length > 0 ? dataPoints : [null, null];

        const datasets = [{
            label: `${labelText} (${unit})`,
            data: chartData,
            borderColor: strokeColor,
            backgroundColor: fillColor,
            borderWidth: 2.2,
            fill: true,
            tension: 0.3,
            spanGaps: false, // Prevents false interpolation across disconnected offline periods
            pointRadius: chartLabels.length > 80 ? 0 : 2,
            pointHoverRadius: 5
        }];

        // Add Limit Lines (Thresholds) with clean, crisp styling
        if (limits) {
            // 1. Critical Max Limit (Red dashed line)
            if (showCriticalLimits && limits.critMax !== undefined && limits.critMax !== null) {
                const cMax = parseFloat(limits.critMax);
                datasets.push({
                    label: `🔴 Crit Max (${cMax.toFixed(1)} ${unit})`,
                    data: new Array(chartLabels.length).fill(cMax),
                    borderColor: '#ff4757',
                    backgroundColor: 'transparent',
                    borderDash: [6, 4],
                    borderWidth: 1.5,
                    pointRadius: 0,
                    pointHoverRadius: 0,
                    fill: false,
                    tension: 0
                });
            }
            // 2. High Warning Limit (Amber/Yellow dashed line)
            if (showWarningLimits && limits.warnMax !== undefined && limits.warnMax !== null) {
                const wMax = parseFloat(limits.warnMax);
                datasets.push({
                    label: `🟡 High Warn (${wMax.toFixed(1)} ${unit})`,
                    data: new Array(chartLabels.length).fill(wMax),
                    borderColor: '#ffa502',
                    backgroundColor: 'transparent',
                    borderDash: [4, 4],
                    borderWidth: 1.3,
                    pointRadius: 0,
                    pointHoverRadius: 0,
                    fill: false,
                    tension: 0
                });
            }
            // 3. Low Warning Limit (Amber/Yellow dashed line)
            if (showWarningLimits && limits.warnMin !== undefined && limits.warnMin !== null) {
                const wMin = parseFloat(limits.warnMin);
                datasets.push({
                    label: `🟡 Low Warn (${wMin.toFixed(1)} ${unit})`,
                    data: new Array(chartLabels.length).fill(wMin),
                    borderColor: '#ffa502',
                    backgroundColor: 'transparent',
                    borderDash: [4, 4],
                    borderWidth: 1.3,
                    pointRadius: 0,
                    pointHoverRadius: 0,
                    fill: false,
                    tension: 0
                });
            }
            // 4. Critical Min Limit (Red dashed line)
            if (showCriticalLimits && limits.critMin !== undefined && limits.critMin !== null) {
                const cMin = parseFloat(limits.critMin);
                datasets.push({
                    label: `🔴 Crit Min (${cMin.toFixed(1)} ${unit})`,
                    data: new Array(chartLabels.length).fill(cMin),
                    borderColor: '#ff4757',
                    backgroundColor: 'transparent',
                    borderDash: [6, 4],
                    borderWidth: 1.5,
                    pointRadius: 0,
                    pointHoverRadius: 0,
                    fill: false,
                    tension: 0
                });
            }
        }

        let ySugMin = undefined;
        let ySugMax = undefined;
        if (limits) {
            let candidateMins = [];
            let candidateMaxs = [];
            if (showCriticalLimits) {
                if (limits.critMin !== undefined && limits.critMin !== null) candidateMins.push(parseFloat(limits.critMin));
                if (limits.critMax !== undefined && limits.critMax !== null) candidateMaxs.push(parseFloat(limits.critMax));
            }
            if (showWarningLimits) {
                if (limits.warnMin !== undefined && limits.warnMin !== null) candidateMins.push(parseFloat(limits.warnMin));
                if (limits.warnMax !== undefined && limits.warnMax !== null) candidateMaxs.push(parseFloat(limits.warnMax));
            }
            if (candidateMins.length > 0) ySugMin = Math.floor(Math.min(...candidateMins) - (unit === '°C' ? 1.5 : 3));
            if (candidateMaxs.length > 0) ySugMax = Math.ceil(Math.max(...candidateMaxs) + (unit === '°C' ? 1.5 : 3));
        }

        return new Chart(ctx, {
            type: 'line',
            data: {
                labels: chartLabels,
                datasets: datasets
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: {
                        display: true,
                        position: 'top',
                        labels: {
                            color: textColor,
                            font: { family: 'Outfit', weight: 600, size: 11 },
                            boxWidth: 16,
                            usePointStyle: false
                        }
                    },
                    tooltip: {
                        backgroundColor: 'rgba(15, 23, 42, 0.9)',
                        titleColor: '#fff',
                        bodyColor: '#fff',
                        borderColor: 'rgba(255,255,255,0.1)',
                        borderWidth: 1,
                        padding: 10,
                        callbacks: {
                            label: function(ctx) {
                                if (ctx.parsed.y === null) return ' ⚠️ Disconnected / Offline Window';
                                if (ctx.datasetIndex === 0) {
                                    return ` ${labelText}: ${ctx.parsed.y} ${unit}`;
                                } else {
                                    return ` ${ctx.dataset.label}`;
                                }
                            }
                        }
                    }
                },
                scales: {
                    x: {
                        grid: { color: gridColor },
                        ticks: { color: textColor, font: { family: 'JetBrains Mono', size: 10 }, maxTicksLimit: 14 }
                    },
                    y: {
                        grid: { color: gridColor },
                        ticks: { color: textColor, font: { family: 'JetBrains Mono', size: 10 } },
                        suggestedMin: ySugMin,
                        suggestedMax: ySugMax
                    }
                }
            }
        });
    }

    async function loadAnalyticsData() {
        // Ensure devices list is available for limits calculation
        if (!allDevices || allDevices.length === 0) {
            try {
                const devRes = await fetch('/api/devices');
                if (devRes.ok) {
                    allDevices = await devRes.json();
                }
            } catch(e) {}
        }

        const devSelect = document.getElementById('analyticsDeviceSelect');
        if (devSelect && allDevices.length > 0) {
            const savedVal = devSelect.value;
            if (devSelect.options.length <= 1) {
                devSelect.innerHTML = '<option value="all">All Devices (Aggregate & System Limits)</option>';
                allDevices.forEach(d => {
                    const opt = document.createElement('option');
                    opt.value = d.id;
                    opt.innerText = `${d.name} (${d.ip})`;
                    devSelect.appendChild(opt);
                });
                if (savedVal && savedVal !== 'all') {
                    devSelect.value = savedVal;
                }
            }
        }

        const devId = (devSelect && devSelect.value !== 'all' && devSelect.value) ? parseInt(devSelect.value) : null;
        const hours = parseFloat(document.getElementById('analyticsTimeRange').value) || currentAnalyticsHours;
        currentAnalyticsHours = hours;

        // Determine Limit Lines for selected device or active aggregate devices
        let tempLimits = null;
        let humLimits = null;

        if (devId) {
            const d = (allDevices || []).find(x => x.id === devId);
            if (d) {
                tempLimits = {
                    critMin: (d.temp_min !== undefined && d.temp_min !== null) ? parseFloat(d.temp_min) : 15.0,
                    warnMin: (d.temp_warn_min !== undefined && d.temp_warn_min !== null) ? parseFloat(d.temp_warn_min) : 18.0,
                    warnMax: (d.temp_warn_max !== undefined && d.temp_warn_max !== null) ? parseFloat(d.temp_warn_max) : 30.0,
                    critMax: (d.temp_max !== undefined && d.temp_max !== null) ? parseFloat(d.temp_max) : 35.0
                };
                humLimits = {
                    critMin: (d.hum_min !== undefined && d.hum_min !== null) ? parseFloat(d.hum_min) : 20.0,
                    warnMin: (d.hum_warn_min !== undefined && d.hum_warn_min !== null) ? parseFloat(d.hum_warn_min) : 35.0,
                    warnMax: (d.hum_warn_max !== undefined && d.hum_warn_max !== null) ? parseFloat(d.hum_warn_max) : 65.0,
                    critMax: (d.hum_max !== undefined && d.hum_max !== null) ? parseFloat(d.hum_max) : 75.0
                };
            }
        }

        // If viewing all devices aggregate or if device didn't specify limits, compute aggregate or fallback standard limits
        if (!tempLimits) {
            const validDevs = (allDevices || []).filter(d => d.temp_min !== undefined && d.temp_min !== null);
            if (validDevs.length > 0) {
                tempLimits = {
                    critMin: Math.min(...validDevs.map(d => parseFloat(d.temp_min))),
                    warnMin: Math.min(...validDevs.map(d => parseFloat(d.temp_warn_min !== undefined ? d.temp_warn_min : d.temp_min))),
                    warnMax: Math.max(...validDevs.map(d => parseFloat(d.temp_warn_max !== undefined ? d.temp_warn_max : d.temp_max))),
                    critMax: Math.max(...validDevs.map(d => parseFloat(d.temp_max)))
                };
                humLimits = {
                    critMin: Math.min(...validDevs.map(d => parseFloat(d.hum_min !== undefined ? d.hum_min : 20.0))),
                    warnMin: Math.min(...validDevs.map(d => parseFloat(d.hum_warn_min !== undefined ? d.hum_warn_min : 35.0))),
                    warnMax: Math.max(...validDevs.map(d => parseFloat(d.hum_warn_max !== undefined ? d.hum_warn_max : 65.0))),
                    critMax: Math.max(...validDevs.map(d => parseFloat(d.hum_max !== undefined ? d.hum_max : 75.0)))
                };
            } else {
                tempLimits = { critMin: 15.0, warnMin: 18.0, warnMax: 30.0, critMax: 35.0 };
                humLimits = { critMin: 20.0, warnMin: 35.0, warnMax: 65.0, critMax: 75.0 };
            }
        }

        const url = devId ? `/api/telemetry/history?device_id=${devId}&hours=${hours}` : `/api/telemetry/history?hours=${hours}`;
        const res = await fetch(url);
        if (res.ok) {
            const history = await res.json();
            
            // Compute statistics
            const temps = history.filter(h => h.temp_c !== null).map(h => h.temp_c);
            const hums = history.filter(h => h.hum_pct !== null).map(h => h.hum_pct);

            const minT = temps.length ? Math.min(...temps).toFixed(1) : '--.-';
            const maxT = temps.length ? Math.max(...temps).toFixed(1) : '--.-';
            const avgT = temps.length ? (temps.reduce((a,b)=>a+b,0)/temps.length).toFixed(1) : '--.-';

            const minH = hums.length ? Math.min(...hums).toFixed(1) : '--.-';
            const maxH = hums.length ? Math.max(...hums).toFixed(1) : '--.-';
            const avgH = hums.length ? (hums.reduce((a,b)=>a+b,0)/hums.length).toFixed(1) : '--.-';

            document.getElementById('statMinTemp').innerText = `${minT} °C`;
            document.getElementById('statMaxTemp').innerText = `${maxT} °C`;
            document.getElementById('statAvgTemp').innerText = `${avgT} °C`;
            document.getElementById('statMinHum').innerText = `${minH} %`;
            document.getElementById('statMaxHum').innerText = `${maxH} %`;
            document.getElementById('statAvgHum').innerText = `${avgH} %`;
            document.getElementById('statDataPoints').innerText = history.length;

            // Process gap continuity
            const { labels, tempData, humData } = processTelemetryForChart(history, hours);

            tempChartInstance = createOrUpdateChart('tempChart', tempChartInstance, labels, tempData, 'Temperature', '#ff7675', 'rgba(255, 118, 117, 0.15)', '°C', tempLimits);
            humChartInstance = createOrUpdateChart('humChart', humChartInstance, labels, humData, 'Relative Humidity', '#00cec9', 'rgba(0, 206, 201, 0.15)', '% RH', humLimits);
            updateLimitToggleButtonsUI();
        }
    }

    function setTimeRange(hours) {
        currentAnalyticsHours = hours;
        document.getElementById('analyticsTimeRange').value = hours.toString();
        document.querySelectorAll('#analyticsPills .time-pill').forEach(btn => {
            btn.classList.toggle('active', btn.getAttribute('data-hours') === hours.toString());
        });
        loadAnalyticsData();
    }

    function onTimeRangeSelectChange() {
        const val = parseFloat(document.getElementById('analyticsTimeRange').value);
        setTimeRange(val);
    }

    function exportAnalyticsCSV() {
        const devSelect = document.getElementById('analyticsDeviceSelect');
        const devId = devSelect.value;
        window.location.href = `/api/telemetry/export-csv?device_id=${devId}&hours=${currentAnalyticsHours}`;
    }

    // --- DEVICE GRAPH MODAL (INTERACTIVE INDIVIDUAL ZOOM WITH LIMIT LINES & GAP DETECTION) ---
    function openDeviceGraphModal(id) {
        const d = allDevices.find(x => x.id === id);
        if (!d) return;
        currentModalDeviceId = id;
        document.getElementById('graphModalTitle').innerText = `${d.name} Trends`;
        document.getElementById('graphModalMeta').innerText = `IP: ${d.ip} • ${d.location} • Status: ${d.status.replace(/_/g, ' ')}`;
        document.getElementById('deviceGraphModal').classList.add('active');
        setModalTimeRange(currentModalHours || 24.0);
    }

    function closeDeviceGraphModal() {
        document.getElementById('deviceGraphModal').classList.remove('active');
        currentModalDeviceId = null;
        if (modalTempChartInstance) { modalTempChartInstance.destroy(); modalTempChartInstance = null; }
        if (modalHumChartInstance) { modalHumChartInstance.destroy(); modalHumChartInstance = null; }
    }

    async function setModalTimeRange(hours) {
        currentModalHours = hours;
        document.querySelectorAll('#modalTimePills .time-pill').forEach(btn => {
            btn.classList.toggle('active', btn.getAttribute('data-hours') === hours.toString());
        });
        if (!currentModalDeviceId) return;

        // Ensure devices list is available
        if (!allDevices || allDevices.length === 0) {
            try {
                const devRes = await fetch('/api/devices');
                if (devRes.ok) allDevices = await devRes.json();
            } catch(e) {}
        }

        const d = (allDevices || []).find(x => x.id === currentModalDeviceId);
        let tempLimits = null;
        let humLimits = null;
        if (d) {
            tempLimits = {
                critMin: (d.temp_min !== undefined && d.temp_min !== null) ? parseFloat(d.temp_min) : 15.0,
                warnMin: (d.temp_warn_min !== undefined && d.temp_warn_min !== null) ? parseFloat(d.temp_warn_min) : 18.0,
                warnMax: (d.temp_warn_max !== undefined && d.temp_warn_max !== null) ? parseFloat(d.temp_warn_max) : 30.0,
                critMax: (d.temp_max !== undefined && d.temp_max !== null) ? parseFloat(d.temp_max) : 35.0
            };
            humLimits = {
                critMin: (d.hum_min !== undefined && d.hum_min !== null) ? parseFloat(d.hum_min) : 20.0,
                warnMin: (d.hum_warn_min !== undefined && d.hum_warn_min !== null) ? parseFloat(d.hum_warn_min) : 35.0,
                warnMax: (d.hum_warn_max !== undefined && d.hum_warn_max !== null) ? parseFloat(d.hum_warn_max) : 65.0,
                critMax: (d.hum_max !== undefined && d.hum_max !== null) ? parseFloat(d.hum_max) : 75.0
            };
        } else {
            tempLimits = { critMin: 15.0, warnMin: 18.0, warnMax: 30.0, critMax: 35.0 };
            humLimits = { critMin: 20.0, warnMin: 35.0, warnMax: 65.0, critMax: 75.0 };
        }

        const res = await fetch(`/api/telemetry/history?device_id=${currentModalDeviceId}&hours=${hours}`);
        if (res.ok) {
            const history = await res.json();
            const { labels, tempData, humData } = processTelemetryForChart(history, hours);

            modalTempChartInstance = createOrUpdateChart('modalTempChart', modalTempChartInstance, labels, tempData, 'Temperature', '#ff7675', 'rgba(255, 118, 117, 0.15)', '°C', tempLimits);
            modalHumChartInstance = createOrUpdateChart('modalHumChart', modalHumChartInstance, labels, humData, 'Relative Humidity', '#00cec9', 'rgba(0, 206, 201, 0.15)', '% RH', humLimits);
            updateLimitToggleButtonsUI();
        }
    }

    function exportModalDeviceCSV() {
        if (currentModalDeviceId) {
            window.location.href = `/api/telemetry/export-csv?device_id=${currentModalDeviceId}&hours=${currentModalHours}`;
        }
    }

    // --- VIEW 3: INCIDENTS & ALARMS ---
    async function loadAlarmsData() {
        const res = await fetch('/api/alarms');
        if (res.ok) {
            const data = await res.json();
            
            // 1. Unacknowledged Active Alarms
            const activeBody = document.getElementById('activeAlarmsBody');
            const unack = data.unacknowledged || data.active || [];
            if (unack.length === 0) {
                activeBody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--accent-green); padding: 24px;">✓ No unacknowledged alarms. All incidents handled.</td></tr>`;
            } else {
                activeBody.innerHTML = unack.map(a => {
                    const isCrit = a.alarm_type.includes('LIMIT') || a.stage === 'LEVEL2';
                    const badgeClass = isCrit ? 'out_of_limit' : 'warning';
                    const labelColor = isCrit ? 'var(--accent-danger)' : 'var(--accent-warn)';
                    return `
                    <tr>
                        <td><strong>${a.device_name}</strong></td>
                        <td>${a.location}</td>
                        <td style="color: ${labelColor}; font-weight: bold;">${a.alarm_type.replace(/_/g, ' ')}</td>
                        <td style="font-weight: bold;">${a.breach_value}</td>
                        <td>${a.threshold_value}</td>
                        <td><span class="badge ${badgeClass}">${a.stage}</span></td>
                        <td>${a.created_at}</td>
                        <td><button class="btn small" style="background: var(--accent-warn); color: #000; font-weight:700;" onclick="acknowledgeAlarm(${a.id})">Acknowledge</button></td>
                    </tr>`;
                }).join('');
            }

            // 2. Acknowledged Incidents in Progress
            const ackBody = document.getElementById('acknowledgedAlarmsBody');
            const ack = data.acknowledged || [];
            if (ackBody) {
                if (ack.length === 0) {
                    ackBody.innerHTML = `<tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 24px;">No acknowledged alarms in progress.</td></tr>`;
                } else {
                    ackBody.innerHTML = ack.map(a => `
                        <tr>
                            <td><strong>${a.device_name}</strong></td>
                            <td>${a.location}</td>
                            <td>${a.alarm_type.replace(/_/g, ' ')}</td>
                            <td>${a.breach_value}</td>
                            <td>${a.threshold_value}</td>
                            <td><code>${a.acknowledged_at || '--'}</code></td>
                            <td><span class="badge within_limits">✓ Acknowledged (In Progress)</span></td>
                        </tr>
                    `).join('');
                }
            }

            // 3. Historical Resolved Log
            const histBody = document.getElementById('alarmHistoryBody');
            histBody.innerHTML = (data.history || []).map(h => `
                <tr>
                    <td><strong>${h.device_name}</strong></td>
                    <td>${h.alarm_type.replace(/_/g, ' ')}</td>
                    <td>${h.breach_value}</td>
                    <td>${h.threshold_value}</td>
                    <td><span class="badge ${h.stage === 'RESOLVED' ? 'within_limits' : 'normal'}">${h.stage}</span></td>
                    <td>${h.created_at}</td>
                    <td>${h.resolved_at || '--'}</td>
                </tr>
            `).join('');
        }
    }

    async function acknowledgeAlarm(alarmId) {
        await fetch(`/api/alarms/ack?id=${alarmId}`, { method: 'POST' });
        loadAlarmsData();
        pollLiveTelemetry();
    }

    // --- VIEW 4: DEVICE MANAGER (ENHANCED WITH BATCH ACTIONS, INACTIVE CLEANUP & DIAGNOSTICS) ---
    let selectedDeviceIds = new Set();

    function filterDeviceManagerTable() {
        loadDeviceManager();
    }

    function toggleSelectAllDevices(checked) {
        selectedDeviceIds.clear();
        if (checked) {
            allDevices.forEach(d => selectedDeviceIds.add(d.id));
        }
        updateSelectedDeviceCount();
        loadDeviceManager();
    }

    function onDeviceCheckboxChange(id, checked) {
        if (checked) {
            selectedDeviceIds.add(id);
        } else {
            selectedDeviceIds.delete(id);
        }
        updateSelectedDeviceCount();
    }

    function updateSelectedDeviceCount() {
        const count = selectedDeviceIds.size;
        const btn = document.getElementById('btnDeleteSelectedDevs');
        const countSpan = document.getElementById('selectedDevCount');
        if (countSpan) countSpan.innerText = count;
        if (btn) btn.style.display = count > 0 ? 'inline-block' : 'none';
        const selectAll = document.getElementById('selectAllDevCheckbox');
        if (selectAll) selectAll.checked = (allDevices.length > 0 && selectedDeviceIds.size === allDevices.length);
    }

    function loadDeviceManager() {
        const tbody = document.getElementById('deviceManagerBody');
        if (!tbody) return;

        const search = (document.getElementById('deviceManagerSearch') ? document.getElementById('deviceManagerSearch').value : '').trim().toLowerCase();
        const statusFilter = document.getElementById('deviceManagerStatusFilter') ? document.getElementById('deviceManagerStatusFilter').value : 'all';

        const filtered = allDevices.filter(d => {
            const dName = (d.name || '').toLowerCase();
            const dIp = (d.ip || '').toLowerCase();
            const dLoc = (d.location || '').toLowerCase();
            const dStatus = (d.status || '').toLowerCase();

            let matchSearch = true;
            if (search) {
                matchSearch = dName.includes(search) || dIp.includes(search) || dLoc.includes(search) || dStatus.includes(search);
            }

            let matchStatus = true;
            if (statusFilter === 'ONLINE') {
                matchStatus = Boolean(d.is_online && d.status !== 'OFFLINE');
            } else if (statusFilter === 'OFFLINE') {
                matchStatus = !d.is_online || d.status === 'OFFLINE';
            } else if (statusFilter === 'OUT_OF_LIMIT') {
                matchStatus = d.status === 'OUT_OF_LIMIT' || d.status === 'CRITICAL';
            } else if (statusFilter === 'WARNING') {
                matchStatus = d.status === 'WARNING';
            } else if (statusFilter === 'INACTIVE') {
                matchStatus = !d.is_online || d.status === 'OFFLINE' || d.status === 'ERROR';
            }

            return matchSearch && matchStatus;
        });

        if (filtered.length === 0) {
            tbody.innerHTML = `<tr><td colspan="11" style="text-align: center; color: var(--text-muted); padding: 32px;">No devices match your search or filter.</td></tr>`;
            return;
        }

        tbody.innerHTML = filtered.map(d => {
            const isChecked = selectedDeviceIds.has(d.id) ? 'checked' : '';
            const isOffline = !d.is_online || d.status === 'OFFLINE';
            const badgeClass = isOffline ? 'offline' : ((d.status === 'OUT_OF_LIMIT' || d.status === 'CRITICAL') ? 'out_of_limit' : (d.status === 'WARNING' ? 'warning' : 'within_limits'));
            const badgeText = isOffline ? 'OFFLINE' : ((d.status === 'OUT_OF_LIMIT' || d.status === 'CRITICAL') ? 'OUT OF LIMIT' : (d.status === 'WARNING' ? 'WARNING' : 'WITHIN LIMITS'));
            const lastSeenStr = d.last_seen ? d.last_seen : '<span style="color:var(--text-muted);">Never / Offline</span>';

            return `
            <tr>
                <td style="text-align: center;">
                    <input type="checkbox" ${isChecked} onchange="onDeviceCheckboxChange(${d.id}, this.checked)">
                </td>
                <td><strong>${d.name}</strong></td>
                <td><strong style="color: var(--accent-cyan);">📶 ${d.wifi_name || 'Wi-Fi'}</strong></td>
                <td><code>${d.ip}</code></td>
                <td>${d.location}</td>
                <td><span class="badge normal">${d.protocol.toUpperCase()} (${d.port})</span></td>
                <td style="font-size: 11px;">${lastSeenStr}</td>
                <td>${d.temp_min}°–${d.temp_max}°C <span style="font-size:11px; color:var(--text-muted);">(Warn: ${d.temp_warn_min}°–${d.temp_warn_max}°)</span></td>
                <td>${d.hum_min}%–${d.hum_max}% <span style="font-size:11px; color:var(--text-muted);">(Warn: ${d.hum_warn_min}%–${d.hum_warn_max}%)</span></td>
                <td><span class="badge ${badgeClass}">${badgeText}</span></td>
                <td>
                    <div style="display: flex; gap: 4px; align-items: center;">
                        <button class="btn secondary small" onclick="openEditDeviceModal(${d.id})" title="Edit thresholds and network properties">Limits</button>
                        <button class="btn secondary small" onclick="testDeviceConnection(${d.id})" style="border-color: var(--accent-cyan); color: var(--accent-cyan);" title="Test live socket and registers">🧪 Test</button>
                        <button class="btn danger small" onclick="deleteDevice(${d.id})" title="Delete this device">Delete</button>
                    </div>
                </td>
            </tr>`;
        }).join('');
    }

    async function batchDeleteSelectedDevices() {
        const ids = Array.from(selectedDeviceIds);
        if (ids.length === 0) return;
        if (!confirm(`Are you sure you want to delete ${ids.length} selected device(s) and their historical telemetry/alarms?`)) return;

        const res = await fetch('/api/devices/batch-delete', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ device_ids: ids })
        });
        if (res.ok) {
            selectedDeviceIds.clear();
            updateSelectedDeviceCount();
            pollLiveTelemetry();
            loadDeviceManager();
        }
    }

    async function cleanupInactiveDevices() {
        const offlineDevs = allDevices.filter(d => !d.is_online || d.status === 'OFFLINE');
        if (offlineDevs.length === 0) {
            alert('No offline or inactive devices found. All configured devices are active.');
            return;
        }
        if (!confirm(`Found ${offlineDevs.length} offline/inactive device(s). Clean them up and remove from the system?`)) return;

        const res = await fetch('/api/devices/cleanup-inactive', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ device_ids: offlineDevs.map(d => d.id) })
        });
        if (res.ok) {
            selectedDeviceIds.clear();
            updateSelectedDeviceCount();
            pollLiveTelemetry();
            loadDeviceManager();
            alert(`Cleaned up ${offlineDevs.length} inactive device(s).`);
        }
    }

    async function testDeviceConnection(id) {
        const d = allDevices.find(x => x.id === id);
        if (!d) return;

        document.getElementById('diagDevName').innerText = d.name;
        document.getElementById('diagDevIp').innerText = `IP: ${d.ip} • Port: ${d.port} • Protocol: ${d.protocol.toUpperCase()}`;
        document.getElementById('diagStatusBadge').className = 'badge normal';
        document.getElementById('diagStatusBadge').innerText = 'PROBING...';
        document.getElementById('diagProgressBox').style.display = 'block';
        document.getElementById('diagLatencyVal').innerText = '-- ms';
        document.getElementById('diagTempVal').innerText = '--.- °C';
        document.getElementById('diagHumVal').innerText = '--.- %';
        document.getElementById('diagResultLog').innerText = 'Opening socket connection...';
        document.getElementById('deviceDiagnosticsModal').classList.add('active');

        try {
            const res = await fetch(`/api/devices/test-connection?id=${id}`);
            const data = await res.json();
            document.getElementById('diagProgressBox').style.display = 'none';

            if (data.online) {
                document.getElementById('diagStatusBadge').className = 'badge within_limits';
                document.getElementById('diagStatusBadge').innerText = 'SUCCESS / ONLINE';
                document.getElementById('diagLatencyVal').innerText = `${data.latency_ms} ms`;
                document.getElementById('diagTempVal').innerText = `${data.temp_c !== null ? data.temp_c.toFixed(1) + ' °C' : '--'}`;
                document.getElementById('diagHumVal').innerText = `${data.hum_pct !== null ? data.hum_pct.toFixed(1) + ' %' : '--'}`;
                document.getElementById('diagResultLog').innerHTML = `<strong>Status:</strong> Connected in ${data.latency_ms} ms.<br><strong>Response:</strong> ${data.message || 'Sensor registers read successfully.'}`;
            } else {
                document.getElementById('diagStatusBadge').className = 'badge offline';
                document.getElementById('diagStatusBadge').innerText = 'FAILED / UNREACHABLE';
                document.getElementById('diagResultLog').innerHTML = `<strong>Error:</strong> ${data.error || data.message || 'Host did not respond or connection refused.'}<br><span style="color:var(--text-muted);">Ensure the sensor is powered on and your PC is connected to the same Wi-Fi router.</span>`;
            }
        } catch(e) {
            document.getElementById('diagProgressBox').style.display = 'none';
            document.getElementById('diagStatusBadge').className = 'badge offline';
            document.getElementById('diagStatusBadge').innerText = 'TEST ERROR';
            document.getElementById('diagResultLog').innerText = `Error running diagnostic test: ${e.message}`;
        }
    }

    function closeDiagnosticsModal() {
        document.getElementById('deviceDiagnosticsModal').classList.remove('active');
    }

    function openAddDeviceModal() {
        document.getElementById('deviceModalTitle').innerText = 'Add New IoT Device';
        document.getElementById('editDeviceId').value = '';
        document.getElementById('modalDevName').value = '';
        document.getElementById('modalDevIp').value = '';
        document.getElementById('modalDevLocation').value = 'Main Area';
        document.getElementById('modalDevProtocol').value = 'modbus';
        if (document.getElementById('modalDevRouterSelect')) document.getElementById('modalDevRouterSelect').value = '';
        document.getElementById('modalTempMin').value = '15.0';
        document.getElementById('modalTempWarnMin').value = '18.0';
        document.getElementById('modalTempWarnMax').value = '30.0';
        document.getElementById('modalTempMax').value = '35.0';
        document.getElementById('modalHumMin').value = '20.0';
        document.getElementById('modalHumWarnMin').value = '35.0';
        document.getElementById('modalHumWarnMax').value = '65.0';
        document.getElementById('modalHumMax').value = '75.0';
        updateAllRouterDropdowns();
        document.getElementById('deviceModal').classList.add('active');
    }

    function openEditDeviceModal(id) {
        const d = allDevices.find(x => x.id === id);
        if (!d) return;
        document.getElementById('deviceModalTitle').innerText = `Edit ${d.name} Limits`;
        document.getElementById('editDeviceId').value = d.id;
        document.getElementById('modalDevName').value = d.name;
        document.getElementById('modalDevIp').value = d.ip;
        document.getElementById('modalDevLocation').value = d.location;
        document.getElementById('modalDevProtocol').value = d.protocol;
        
        updateAllRouterDropdowns();
        const devRouterSelect = document.getElementById('modalDevRouterSelect');
        if (devRouterSelect && d.ip) {
            const matched = allRouters.find(r => d.ip.startsWith(r.subnet_prefix + '.'));
            devRouterSelect.value = matched ? matched.subnet_prefix : '';
        }

        document.getElementById('modalTempMin').value = d.temp_min !== undefined ? d.temp_min : 15.0;
        document.getElementById('modalTempWarnMin').value = d.temp_warn_min !== undefined ? d.temp_warn_min : 18.0;
        document.getElementById('modalTempWarnMax').value = d.temp_warn_max !== undefined ? d.temp_warn_max : 30.0;
        document.getElementById('modalTempMax').value = d.temp_max !== undefined ? d.temp_max : 35.0;
        document.getElementById('modalHumMin').value = d.hum_min !== undefined ? d.hum_min : 20.0;
        document.getElementById('modalHumWarnMin').value = d.hum_warn_min !== undefined ? d.hum_warn_min : 35.0;
        document.getElementById('modalHumWarnMax').value = d.hum_warn_max !== undefined ? d.hum_warn_max : 65.0;
        document.getElementById('modalHumMax').value = d.hum_max !== undefined ? d.hum_max : 75.0;
        document.getElementById('deviceModal').classList.add('active');
    }

    function onDeviceModalRouterChange() {
        const subnet = document.getElementById('modalDevRouterSelect').value;
        const ipInput = document.getElementById('modalDevIp');
        if (subnet) {
            const currentIp = ipInput.value.trim();
            if (!currentIp || !currentIp.startsWith(subnet + '.')) {
                ipInput.value = `${subnet}.`;
                ipInput.focus();
            }
            const r = allRouters.find(x => x.subnet_prefix === subnet);
            if (r && r.notes && (!document.getElementById('modalDevLocation').value || document.getElementById('modalDevLocation').value === 'Main Area')) {
                document.getElementById('modalDevLocation').value = r.notes;
            }
        }
    }

    function closeDeviceModal() {
        document.getElementById('deviceModal').classList.remove('active');
    }

    async function saveDeviceModal() {
        const id = document.getElementById('editDeviceId').value;
        const name = document.getElementById('modalDevName').value.trim();
        const ip = document.getElementById('modalDevIp').value.trim();
        const location = document.getElementById('modalDevLocation').value.trim();
        const protocol = document.getElementById('modalDevProtocol').value;
        const temp_min = parseFloat(document.getElementById('modalTempMin').value) || 15.0;
        const temp_warn_min = parseFloat(document.getElementById('modalTempWarnMin').value) || 18.0;
        const temp_warn_max = parseFloat(document.getElementById('modalTempWarnMax').value) || 30.0;
        const temp_max = parseFloat(document.getElementById('modalTempMax').value) || 35.0;
        const hum_min = parseFloat(document.getElementById('modalHumMin').value) || 20.0;
        const hum_warn_min = parseFloat(document.getElementById('modalHumWarnMin').value) || 35.0;
        const hum_warn_max = parseFloat(document.getElementById('modalHumWarnMax').value) || 65.0;
        const hum_max = parseFloat(document.getElementById('modalHumMax').value) || 75.0;

        if (!name || !ip) {
            alert('Name and IP address are required.');
            return;
        }

        const payload = {
            id: id ? parseInt(id) : null,
            name, ip, location, protocol,
            temp_min, temp_warn_min, temp_warn_max, temp_max,
            hum_min, hum_warn_min, hum_warn_max, hum_max
        };

        await fetch('/api/devices/save', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });

        closeDeviceModal();
        pollLiveTelemetry();
        if (document.getElementById('view-devices').classList.contains('active')) loadDeviceManager();
    }

    async function deleteDevice(id) {
        if (!confirm('Are you sure you want to remove this device?')) return;
        await fetch(`/api/devices/delete?id=${id}`, { method: 'POST' });
        selectedDeviceIds.delete(id);
        updateSelectedDeviceCount();
        pollLiveTelemetry();
        loadDeviceManager();
    }

    // --- VIEW 5: ESCALATION & SMTP ---
    async function loadEscalationSettings() {
        const res = await fetch('/api/escalation/config');
        if (res.ok) {
            const data = await res.json();
            document.getElementById('smtpEnabled').value = data.is_enabled ? '1' : '0';
            document.getElementById('level1Emails').value = data.level1_emails || '';
            document.getElementById('level2Emails').value = data.level2_emails || '';
            document.getElementById('escalationDelay').value = data.escalation_delay_minutes || 5;
            document.getElementById('smtpServer').value = data.smtp_server || '';
            document.getElementById('smtpPort').value = data.smtp_port || 587;
            document.getElementById('smtpUser').value = data.smtp_user || '';
            document.getElementById('smtpPassword').value = data.smtp_password || '';
            document.getElementById('senderEmail').value = data.sender_email || '';
        }
    }

    async function saveEscalationSettings() {
        const payload = {
            is_enabled: parseInt(document.getElementById('smtpEnabled').value),
            level1_emails: document.getElementById('level1Emails').value.trim(),
            level2_emails: document.getElementById('level2Emails').value.trim(),
            escalation_delay_minutes: parseInt(document.getElementById('escalationDelay').value),
            smtp_server: document.getElementById('smtpServer').value.trim(),
            smtp_port: parseInt(document.getElementById('smtpPort').value),
            smtp_user: document.getElementById('smtpUser').value.trim(),
            smtp_password: document.getElementById('smtpPassword').value,
            sender_email: document.getElementById('senderEmail').value.trim(),
            smtp_use_tls: 1
        };

        const res = await fetch('/api/escalation/save', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });
        if (res.ok) alert('Escalation & SMTP settings saved successfully.');
    }

    async function sendTestAlertEmail() {
        const res = await fetch('/api/escalation/test-email', { method: 'POST' });
        const data = await res.json();
        alert(data.message || (data.success ? 'Test email sent successfully!' : 'Failed to send test email.'));
    }

    // --- WI-FI MODAL & SMARTCONFIG ---
    function openWifiModal() {
        document.getElementById('wifiModal').classList.add('active');
        fetchWifiNetworkInfo();
    }

    // --- VIEW 6: ROUTER & MULTI-SUBNET MANAGER (WITH WI-FI RENAMING) ---
    function updateAllRouterDropdowns() {
        const wifiSelect = document.getElementById('wifiRouterPresetSelect');
        if (wifiSelect) {
            const curVal = wifiSelect.value;
            wifiSelect.innerHTML = '<option value="">-- Choose from Saved Wi-Fi Networks --</option>' +
                allRouters.map(r => {
                    const aliasInfo = (r.name && r.ssid && r.name !== r.ssid) ? `${r.name} (SSID: ${r.ssid})` : (r.name || r.ssid);
                    return `<option value="${r.id}">📶 ${aliasInfo} &bull; ${r.subnet_prefix}.x</option>`;
                }).join('');
            if (curVal) wifiSelect.value = curVal;
        }

        const routerFilter = document.getElementById('routerFilter');
        if (routerFilter) {
            const curFilter = routerFilter.value;
            routerFilter.innerHTML = '<option value="all">📶 All Wi-Fi Networks</option>' +
                allRouters.map(r => {
                    const label = (r.name && r.ssid && r.name !== r.ssid) ? `${r.name} (${r.ssid})` : (r.name || r.ssid);
                    return `<option value="${r.subnet_prefix}">📶 ${label}</option>`;
                }).join('');
            if (curFilter) routerFilter.value = curFilter;
        }

        const devModalSelect = document.getElementById('modalDevRouterSelect');
        if (devModalSelect) {
            const curDevVal = devModalSelect.value;
            devModalSelect.innerHTML = '<option value="">-- Select Connected Wi-Fi Network --</option>' +
                allRouters.map(r => {
                    const label = (r.name && r.ssid && r.name !== r.ssid) ? `${r.name} (${r.ssid})` : (r.name || r.ssid);
                    return `<option value="${r.subnet_prefix}">📶 ${label} (${r.subnet_prefix}.x)</option>`;
                }).join('');
            if (curDevVal) devModalSelect.value = curDevVal;
        }
    }

    async function loadRouterConfigs() {
        const res = await fetch('/api/routers');
        if (res.ok) {
            allRouters = await res.json();
            const tbody = document.getElementById('routerTableBody');
            if (tbody) {
                if (allRouters.length === 0) {
                    tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 24px;">No Wi-Fi networks saved. Click "+ Save Wi-Fi Network" to register.</td></tr>`;
                } else {
                    tbody.innerHTML = allRouters.map(r => `
                        <tr>
                            <td><strong style="color: var(--accent-cyan); white-space: nowrap;">📶 ${r.name}</strong></td>
                            <td><code>${r.ssid || '--'}</code></td>
                            <td><span class="badge normal">${r.subnet_prefix}.0/24</span></td>
                            <td><code>${r.gateway_ip || '--'}</code></td>
                            <td>${r.notes || '--'}</td>
                            <td style="text-align: right; white-space: nowrap;">
                                <div style="display: flex; gap: 6px; justify-content: flex-end; align-items: center;">
                                    <button class="btn secondary small" onclick="openRenameWifiModal(${r.id}, '${r.ssid || ''}', '${r.name || ''}')" style="color: var(--accent-cyan); border-color: var(--accent-cyan); padding: 4px 8px; font-size: 11px;">🏷️ Rename</button>
                                    <button class="btn secondary small" onclick="openEditRouterModal(${r.id})" style="padding: 4px 8px; font-size: 11px;">✏️ Edit</button>
                                    <button class="btn danger small" onclick="deleteRouter(${r.id})" style="padding: 4px 8px; font-size: 11px;">🗑️ Delete</button>
                                </div>
                            </td>
                        </tr>
                    `).join('');
                }
            }

            updateAllRouterDropdowns();
        }
    }

    function openAddRouterModal() {
        document.getElementById('routerModalTitle').innerText = 'Save Wi-Fi Network Profile';
        document.getElementById('editRouterId').value = '';
        document.getElementById('modalRouterName').value = '';
        document.getElementById('modalRouterSubnet').value = '192.168.1';
        document.getElementById('modalRouterSsid').value = '';
        document.getElementById('modalRouterPassword').value = '';
        document.getElementById('modalRouterGateway').value = '192.168.1.1';
        document.getElementById('modalRouterNotes').value = '';
        document.getElementById('routerModal').classList.add('active');
    }

    function openEditRouterModal(id) {
        const r = allRouters.find(x => x.id === id);
        if (!r) return;
        document.getElementById('routerModalTitle').innerText = `Edit ${r.name}`;
        document.getElementById('editRouterId').value = r.id;
        document.getElementById('modalRouterName').value = r.name || '';
        document.getElementById('modalRouterSubnet').value = r.subnet_prefix;
        document.getElementById('modalRouterSsid').value = r.ssid || '';
        document.getElementById('modalRouterPassword').value = r.password || '';
        document.getElementById('modalRouterGateway').value = r.gateway_ip || '';
        document.getElementById('modalRouterNotes').value = r.notes || '';
        document.getElementById('routerModal').classList.add('active');
    }

    function closeRouterModal() {
        document.getElementById('routerModal').classList.remove('active');
    }

    async function saveRouterModal() {
        const id = document.getElementById('editRouterId').value;
        const name = document.getElementById('modalRouterName').value.trim();
        const subnet_prefix = document.getElementById('modalRouterSubnet').value.trim();
        const ssid = document.getElementById('modalRouterSsid').value.trim();
        const password = document.getElementById('modalRouterPassword').value;
        const gateway_ip = document.getElementById('modalRouterGateway').value.trim();
        const notes = document.getElementById('modalRouterNotes').value.trim();

        if (!name || !subnet_prefix) {
            alert('Router Name and Subnet Prefix are required.');
            return;
        }

        const payload = { id: id ? parseInt(id) : null, name, subnet_prefix, ssid, password, gateway_ip, notes };
        await fetch('/api/routers/save', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });

        closeRouterModal();
        loadRouterConfigs();
        fetchNetworkStatus();
    }

    // --- WI-FI RENAMING WINDOW MODAL HANDLERS ---
    function openRenameWifiModal(routerId = null, defaultSsid = '', defaultName = '') {
        document.getElementById('modalRenameRouterId').value = routerId || '';
        document.getElementById('modalRenamePhysicalSsid').value = defaultSsid || '';
        document.getElementById('modalRenameFriendlyName').value = defaultName || '';
        
        if (routerId) {
            const r = allRouters.find(x => x.id === routerId);
            if (r) {
                document.getElementById('modalRenamePassword').value = r.password || '';
                document.getElementById('modalRenameSubnet').value = r.subnet_prefix || '';
                document.getElementById('modalRenameGateway').value = r.gateway_ip || '';
                document.getElementById('modalRenameNotes').value = r.notes || '';
            }
        } else {
            document.getElementById('modalRenamePassword').value = '';
            document.getElementById('modalRenameSubnet').value = '';
            document.getElementById('modalRenameGateway').value = '';
            document.getElementById('modalRenameNotes').value = '';
        }

        document.getElementById('renameWifiModal').classList.add('active');
    }

    function openRenameWifiModalFromCurrent() {
        const currentSsid = document.getElementById('wifiSsidInput').value.trim();
        const presetId = document.getElementById('wifiRouterPresetSelect') ? parseInt(document.getElementById('wifiRouterPresetSelect').value) : null;
        let defaultName = currentSsid;
        if (presetId) {
            const matched = allRouters.find(r => r.id === presetId);
            if (matched) defaultName = matched.name;
        }
        openRenameWifiModal(presetId, currentSsid, defaultName);
    }

    function closeRenameWifiModal() {
        document.getElementById('renameWifiModal').classList.remove('active');
    }

    async function saveRenameWifiModal() {
        const routerId = document.getElementById('modalRenameRouterId').value;
        const ssid = document.getElementById('modalRenamePhysicalSsid').value.trim();
        const friendlyName = document.getElementById('modalRenameFriendlyName').value.trim();
        const password = document.getElementById('modalRenamePassword').value;
        const subnet = document.getElementById('modalRenameSubnet').value.trim();
        const gateway = document.getElementById('modalRenameGateway').value.trim();
        const notes = document.getElementById('modalRenameNotes').value.trim();

        if (!ssid || !friendlyName) {
            alert('Both Physical Wi-Fi SSID and Custom Friendly Name are required.');
            return;
        }

        const payload = {
            router_id: routerId ? parseInt(routerId) : null,
            ssid: ssid,
            name: friendlyName,
            password: password,
            subnet_prefix: subnet,
            gateway_ip: gateway,
            notes: notes
        };

        const res = await fetch('/api/wifi/rename', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });

        if (res.ok) {
            closeRenameWifiModal();
            loadRouterConfigs();
            pollLiveTelemetry();
            // If the provisioning modal is open, auto-select this new name
            if (document.getElementById('wifiSsidInput')) {
                document.getElementById('wifiSsidInput').value = ssid;
            }
        }
    }

    // --- VIEW 7: DATA BACKUPS & REPORTING FACILITY HANDLERS ---
    let stagedBackupFileContent = null;
    let stagedBackupFileName = null;

    // --- TELEMETRY RECORD / LOGGING FREQUENCY ---
    async function loadRecordFrequency() {
        try {
            const res = await fetch('/api/settings/record-frequency');
            if (res.ok) {
                const data = await res.json();
                const val = data.record_interval_val !== undefined ? data.record_interval_val : 5;
                const unit = data.record_interval_unit || 'seconds';
                const elVal = document.getElementById('recFreqVal');
                const elUnit = document.getElementById('recFreqUnit');
                const elBadge = document.getElementById('activeRecordFreqBadge');
                if (elVal) elVal.value = val;
                if (elUnit) elUnit.value = unit;
                if (elBadge) elBadge.innerText = `Active: ${val} ${unit}`;
            }
        } catch(e) {}
    }

    async function saveRecordFrequency() {
        const val = parseFloat(document.getElementById('recFreqVal').value) || 5;
        const unit = document.getElementById('recFreqUnit').value;

        if (val <= 0) {
            alert('Please enter a positive record interval (e.g. 5 seconds or 1 minute).');
            return;
        }

        const res = await fetch('/api/settings/record-frequency', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ interval_val: val, interval_unit: unit })
        });

        if (res.ok) {
            const elBadge = document.getElementById('activeRecordFreqBadge');
            if (elBadge) elBadge.innerText = `Active: ${val} ${unit}`;
            alert(`✓ Telemetry recording frequency set to ${val} ${unit}.`);
        } else {
            alert('Failed to save record frequency.');
        }
    }

    function setQuickFreq(val, unit) {
        document.getElementById('recFreqVal').value = val;
        document.getElementById('recFreqUnit').value = unit;
        saveRecordFrequency();
    }

    async function loadBackupSettings() {
        loadRecordFrequency();
        try {
            const res = await fetch('/api/backup/config');
            if (res.ok) {
                const data = await res.json();
                document.getElementById('backupOnlinePath').value = data.online_path || '';
                document.getElementById('backupAutoPathToggle').checked = !!data.auto_path_backup;
                document.getElementById('backupWeeklyRecipients').value = data.weekly_email_recipients || '';
                document.getElementById('backupWeeklyDay').value = data.weekly_schedule_day || 'Monday';
                document.getElementById('backupWeeklyTime').value = data.weekly_schedule_time || '00:00';
                document.getElementById('backupIncludeCsv').checked = !!data.weekly_include_csv;
                document.getElementById('backupIncludePdf').checked = !!data.weekly_include_pdf;
                document.getElementById('backupHighlightLimits').checked = !!data.highlight_out_of_limits;
                document.getElementById('lastPathBackupTime').innerText = data.last_path_backup || 'Never';
                document.getElementById('lastWeeklyEmailTime').innerText = data.last_weekly_email || 'Never';
            }
        } catch(e) {}
    }

    async function saveBackupSettings() {
        const payload = {
            online_path: document.getElementById('backupOnlinePath').value.trim(),
            auto_path_backup: document.getElementById('backupAutoPathToggle').checked ? 1 : 0,
            weekly_email_recipients: document.getElementById('backupWeeklyRecipients').value.trim(),
            weekly_schedule_day: document.getElementById('backupWeeklyDay').value,
            weekly_schedule_time: document.getElementById('backupWeeklyTime').value.trim(),
            weekly_include_csv: document.getElementById('backupIncludeCsv').checked ? 1 : 0,
            weekly_include_pdf: document.getElementById('backupIncludePdf').checked ? 1 : 0,
            highlight_out_of_limits: document.getElementById('backupHighlightLimits').checked ? 1 : 0
        };

        const res = await fetch('/api/backup/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });
        if (res.ok) {
            alert('Backup and weekly report settings saved successfully.');
            loadBackupSettings();
        }
    }

    function downloadFullBackupFile() {
        window.location.href = '/api/backup/export-file';
    }

    async function saveOnlinePathBackupNow() {
        const targetPath = document.getElementById('backupOnlinePath').value.trim();
        if (!targetPath) {
            alert('Please specify an online or directory path where the backup should be saved.');
            return;
        }

        const res = await fetch('/api/backup/export-online-path', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ target_path: targetPath })
        });
        const data = await res.json();
        if (data.success) {
            alert(`Backup successfully saved to online path:\n${data.file_path}`);
            loadBackupSettings();
        } else {
            alert(`Failed to save backup: ${data.error}`);
        }
    }

    async function sendWeeklyBackupEmailNow() {
        const res = await fetch('/api/backup/send-weekly-email', { method: 'POST' });
        const data = await res.json();
        if (data.success) {
            alert(`Weekly backup email sent successfully!\nSent to: ${data.recipients}`);
            loadBackupSettings();
        } else {
            alert(`Failed to send weekly email: ${data.error}`);
        }
    }

    function downloadWeeklyPdfReport() {
        window.location.href = '/api/backup/download-weekly-pdf?days=7';
    }

    function downloadWeeklyCsvData() {
        window.location.href = '/api/backup/download-weekly-csv?days=7';
    }

    function handleBackupFileSelect(event) {
        const file = event.target.files[0];
        if (!file) return;
        stagedBackupFileName = file.name;
        document.getElementById('backupSelectedFileName').innerText = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
        document.getElementById('backupFileSelectedInfo').style.display = 'block';

        const reader = new FileReader();
        reader.onload = function(e) {
            stagedBackupFileContent = e.target.result;
            document.getElementById('btnExecuteRestore').disabled = false;
            document.getElementById('backupRestoreStatusBox').innerHTML = `<span style="color:var(--accent-green);">✓ File ready for import: ${file.name}</span>`;
        };
        reader.readAsText(file);
    }

    async function executeBackupRestore() {
        if (!stagedBackupFileContent) {
            alert('Please choose or drop a backup file (.json or .csv) first.');
            return;
        }

        const mode = document.getElementById('backupRestoreMode').value;
        const btn = document.getElementById('btnExecuteRestore');
        btn.innerText = '⏳ Updating App Database...';
        btn.disabled = true;

        try {
            const res = await fetch('/api/backup/restore', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    file_name: stagedBackupFileName,
                    content: stagedBackupFileContent,
                    mode: mode
                })
            });

            const data = await res.json();
            if (data.success) {
                document.getElementById('backupRestoreStatusBox').innerHTML = `<span style="color:var(--accent-green); font-weight:700;">🎉 ${data.message}</span>`;
                alert(data.message);
                pollLiveTelemetry();
                loadDeviceManager();
                loadRouterConfigs();
                if (confirm('Historical backup records loaded! Would you like to view the restored trends in Analytics now?')) {
                    switchView('analytics');
                }
            } else {
                document.getElementById('backupRestoreStatusBox').innerHTML = `<span style="color:var(--accent-danger);">Restore error: ${data.error}</span>`;
                alert(`Restore error: ${data.error}`);
            }
        } catch(e) {
            alert(`Error restoring backup: ${e.message}`);
        } finally {
            btn.innerText = '🔄 Update App from Backup';
            btn.disabled = false;
        }
    }

    async function deleteRouter(id) {
        if (!confirm('Are you sure you want to remove this router profile?')) return;
        await fetch(`/api/routers/delete?id=${id}`, { method: 'POST' });
        loadRouterConfigs();
    }

    async function scanAllRouterSubnets() {
        const btn = document.getElementById('btnScanAllRouters');
        const statusEl = document.getElementById('routerScanStatus');
        btn.innerText = '⏳ Scanning All Subnets...';
        btn.disabled = true;
        statusEl.innerText = 'Scanning all defined router subnets for Modbus TCP (Port 502) & HTTP sensor devices...';

        try {
            const res = await fetch('/api/routers/scan-all', { method: 'POST' });
            if (res.ok) {
                const found = await res.json();
                const box = document.getElementById('routerScanResultsBox');
                const list = document.getElementById('routerScanResultsList');
                box.style.display = 'block';

                if (found.length === 0) {
                    list.innerHTML = `<div style="grid-column: 1/-1; color: var(--text-muted); font-size: 13px;">No responsive devices found on the scanned subnets. Ensure your laptop has network routes to these subnets or is on the same Wi-Fi.</div>`;
                } else {
                    list.innerHTML = found.map(d => `
                        <div style="background: var(--bg-card); border: 1px solid var(--border); border-radius: 12px; padding: 14px; display: flex; justify-content: space-between; align-items: center;">
                            <div>
                                <div style="font-weight: 700; font-size: 13px;">${d.label}</div>
                                <div style="font-size: 11px; color: var(--text-muted); font-family: 'JetBrains Mono', monospace;">IP: ${d.ip} &bull; Subnet: ${d.subnet}.x</div>
                            </div>
                            <button class="btn small" onclick="quickAddDiscoveredDevice('${d.ip}', ${d.port}, '${d.protocol}')">+ Register</button>
                        </div>
                    `).join('');
                }
                statusEl.innerText = `Scan completed. Found ${found.length} active device(s).`;
            }
        } catch(e) {
            statusEl.innerText = 'Scan error. Check server log.';
        } finally {
            btn.innerText = '🔍 Scan All Router Subnets';
            btn.disabled = false;
        }
    }

    function quickAddDiscoveredDevice(ip, port, protocol) {
        openAddDeviceModal();
        document.getElementById('modalDevIp').value = ip;
        document.getElementById('modalDevName').value = `ESP ${protocol.toUpperCase()} Logger (${ip.split('.').slice(-1)[0]})`;
        document.getElementById('modalDevProtocol').value = protocol;
    }

    function applyRouterPreset() {
        const id = parseInt(document.getElementById('wifiRouterPresetSelect').value);
        if (!id) return;
        const r = allRouters.find(x => x.id === id);
        if (r) {
            if (r.ssid) document.getElementById('wifiSsidInput').value = r.ssid;
            if (r.password) document.getElementById('wifiPwdInput').value = r.password;
        }
    }

    // Live Network & Subnet Mismatch Monitor
    async function fetchNetworkStatus() {
        try {
            const res = await fetch('/api/network-status');
            if (res.ok) {
                const data = await res.json();
                if (data.ssid) {
                    document.getElementById('liveWifiSsid').innerText = data.ssid;
                } else {
                    document.getElementById('liveWifiSsid').innerText = `Subnet ${data.host_subnet}.x`;
                }
                document.getElementById('liveHostIp').innerText = data.host_ip || '--';

                const banner = document.getElementById('subnetMismatchBanner');
                currentHostSubnet = data.host_subnet || '192.168.1';
                if (data.has_mismatch && banner.getAttribute('data-dismissed') !== 'true') {
                    banner.style.display = 'flex';
                    document.getElementById('bannerHostIp').innerText = `${data.host_ip} (${data.host_subnet}.x)`;
                    const devSubnets = Array.from(new Set(data.mismatched_devices.map(d => d.device_subnet + '.x'))).join(', ');
                    document.getElementById('subnetMismatchMsg').innerHTML = `Your PC is connected to <strong>${data.ssid ? data.ssid + ' • ' : ''}${data.host_ip}</strong> (${data.host_subnet}.x), while registered devices are on <strong>${devSubnets}</strong>. Auto-discover to detect your sensors on this customer network.`;
                } else if (!data.has_mismatch) {
                    banner.style.display = 'none';
                }
            }
        } catch(e) {}
    }

    function dismissSubnetBanner() {
        const banner = document.getElementById('subnetMismatchBanner');
        banner.style.display = 'none';
        banner.setAttribute('data-dismissed', 'true');
    }

    function closeWifiModal() {
        document.getElementById('wifiModal').classList.remove('active');
    }

    async function fetchWifiNetworkInfo() {
        loadRouterConfigs();
        const res = await fetch('/api/network-info');
        const data = await res.json();
        if (data.ssid) document.getElementById('wifiSsidInput').value = data.ssid;
        if (data.ip) document.getElementById('wifiHostIpInput').value = data.ip;
    }

    async function scanNearbyWifiNetworks() {
        const btn = document.getElementById('btnScanNearbyWifi');
        const select = document.getElementById('nearbyWifiSelect');
        btn.innerText = '⏳ Scanning...';
        btn.disabled = true;
        select.innerHTML = '<option value="">Searching area for Wi-Fi networks...</option>';

        try {
            const res = await fetch('/api/network/scan-wifi-networks');
            if (res.ok) {
                const networks = await res.json();
                if (networks.length === 0) {
                    select.innerHTML = '<option value="">No Wi-Fi SSIDs detected in area</option>';
                } else {
                    select.innerHTML = '<option value="">-- Select Discovered Wi-Fi Network --</option>' +
                        networks.map(n => `<option value="${n.ssid}" data-pwd="${n.password || ''}">📶 ${n.ssid} (${n.signal} &bull; ${n.band || '2.4 GHz'} &bull; ${n.auth})</option>`).join('');
                }
            }
        } catch(e) {
            select.innerHTML = '<option value="">Error scanning area Wi-Fi</option>';
        } finally {
            btn.innerText = '📡 Scan Area Wi-Fi';
            btn.disabled = false;
        }
    }

    function onNearbyWifiSelected() {
        const select = document.getElementById('nearbyWifiSelect');
        const opt = select.options[select.selectedIndex];
        if (opt && opt.value) {
            document.getElementById('wifiSsidInput').value = opt.value;
            const pwd = opt.getAttribute('data-pwd');
            if (pwd) document.getElementById('wifiPwdInput').value = pwd;
        }
    }

    // --- CUSTOMER NETWORK AUTO-DISCOVERY & ADOPTION WIZARD ---
    let customerDiscoveredDevices = [];
    let currentHostSubnet = '192.168.1';

    function openCustomerDiscoveryModal() {
        document.getElementById('customerDiscoveryModal').classList.add('active');
        document.getElementById('discActiveSubnetText').innerText = `${currentHostSubnet}.0/24 (Subnet ${currentHostSubnet}.x)`;
        document.getElementById('discCustomSubnetInput').value = currentHostSubnet;
        runActiveCustomerScan();
    }

    function closeCustomerDiscoveryModal() {
        document.getElementById('customerDiscoveryModal').classList.remove('active');
    }

    async function runActiveCustomerScan() {
        const prefix = document.getElementById('discCustomSubnetInput').value.trim() || currentHostSubnet;
        const btn = document.getElementById('btnRunCustomerScan');
        const progress = document.getElementById('customerScanProgressBox');
        const tbody = document.getElementById('customerDiscoveredBody');
        const summary = document.getElementById('customerScanSummary');
        const adoptBtn = document.getElementById('btnAdoptAllFound');
        const rebindBtn = document.getElementById('btnRebindOffline');

        btn.innerText = '⏳ Scanning...';
        btn.disabled = true;
        progress.style.display = 'block';
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--accent-cyan); padding: 24px;">🔍 Scanning ${prefix}.1 through ${prefix}.254 for active IoT sensors...</td></tr>`;

        try {
            const res = await fetch('/api/network/scan-active-subnet', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ subnet_prefix: prefix })
            });

            if (res.ok) {
                customerDiscoveredDevices = await res.json();
                if (customerDiscoveredDevices.length === 0) {
                    tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 24px;">No responsive devices found on subnet ${prefix}.x. Ensure devices are powered on and joined to the customer Wi-Fi.</td></tr>`;
                    summary.innerText = '0 devices found.';
                    adoptBtn.disabled = true;
                    rebindBtn.disabled = true;
                } else {
                    tbody.innerHTML = customerDiscoveredDevices.map(d => {
                        const readingStr = (d.temp_c !== null && d.hum_pct !== null) 
                            ? `<strong style="color:#ff7675;">${d.temp_c} °C</strong> &bull; <strong style="color:#00cec9;">${d.hum_pct} % RH</strong>`
                            : `<span style="color:var(--text-muted);">Port Open (${d.protocol.toUpperCase()})</span>`;
                        return `
                        <tr>
                            <td><strong><code>${d.ip}</code></strong></td>
                            <td><span class="badge normal">${d.protocol.toUpperCase()} (Port ${d.port})</span></td>
                            <td><span class="badge within_limits">ONLINE</span></td>
                            <td>${readingStr}</td>
                            <td><button class="btn small" onclick="quickAdoptSingle('${d.ip}', ${d.port}, '${d.protocol}')">+ Adopt</button></td>
                        </tr>`;
                    }).join('');

                    summary.innerText = `Found ${customerDiscoveredDevices.length} active device(s) on ${prefix}.x ready for connection.`;
                    adoptBtn.disabled = false;
                    rebindBtn.disabled = false;
                }
            }
        } catch(e) {
            tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--accent-danger); padding: 24px;">Scan error: ${e.message}</td></tr>`;
        } finally {
            btn.innerText = '🔍 Scan Subnet (1-254)';
            btn.disabled = false;
            progress.style.display = 'none';
        }
    }

    async function adoptAllFoundDevices() {
        if (customerDiscoveredDevices.length === 0) return;
        const btn = document.getElementById('btnAdoptAllFound');
        btn.innerText = '⏳ Adopting & Connecting...';
        btn.disabled = true;

        await fetch('/api/network/adopt-devices', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ devices: customerDiscoveredDevices, rebind_offline: false })
        });

        closeCustomerDiscoveryModal();
        pollLiveTelemetry();
        loadDeviceManager();
        alert(`Successfully adopted ${customerDiscoveredDevices.length} device(s)! Live data polling started.`);
    }

    async function autoRebindOfflineDevices() {
        if (customerDiscoveredDevices.length === 0) return;
        const btn = document.getElementById('btnRebindOffline');
        btn.innerText = '⏳ Rebinding...';
        btn.disabled = true;

        await fetch('/api/network/adopt-devices', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ devices: customerDiscoveredDevices, rebind_offline: true })
        });

        closeCustomerDiscoveryModal();
        pollLiveTelemetry();
        loadDeviceManager();
        alert(`Offline devices rebound to found customer IPs! Live data transmission active.`);
    }

    function quickAdoptSingle(ip, port, protocol) {
        quickAddDiscoveredDevice(ip, port, protocol);
        closeCustomerDiscoveryModal();
    }

    let isWifiProvisioningRunning = false;

    function clearWifiLogs() {
        document.getElementById('wifiLogBox').innerHTML = '<div style="color:var(--text-muted);">Logs cleared.</div>';
    }

    async function pollWifiProvisioningStatus() {
        try {
            const res = await fetch('/api/wifi/status');
            if (res.ok) {
                const data = await res.json();
                isWifiProvisioningRunning = data.is_configuring;

                const toggleBtn = document.getElementById('wifiToggleBtn');
                const statusText = document.getElementById('wifiStatusText');
                const liveDot = document.getElementById('wifiLiveDot');
                const timeBadge = document.getElementById('wifiTimeBadge');
                const barFill = document.getElementById('wifiProgressBarFill');
                const packetsVal = document.getElementById('wifiPacketsSentVal');
                const targetSsidVal = document.getElementById('wifiTargetSsidVal');
                const remainingVal = document.getElementById('wifiRemainingVal');
                const devicesJoinedVal = document.getElementById('wifiDevicesJoinedVal');
                const successBox = document.getElementById('wifiSuccessBox');
                const successMsg = document.getElementById('wifiSuccessMsg');
                const logBox = document.getElementById('wifiLogBox');
                const hdrBadge = document.getElementById('headerProvisioningBadge');
                const hdrSec = document.getElementById('hdrProvSec');

                if (data.is_configuring) {
                    toggleBtn.innerText = '⏹️ Stop Wi-Fi Provisioning';
                    toggleBtn.style.background = 'var(--accent-danger)';
                    toggleBtn.style.color = '#ffffff';

                    statusText.innerText = 'BROADCASTING WI-FI CREDENTIALS (ACTIVE)';
                    statusText.style.color = 'var(--accent-cyan)';
                    liveDot.style.background = 'var(--accent-green)';
                    liveDot.className = 'pulse-dot';

                    barFill.style.width = `${Math.max(5, data.progress_pct)}%`;
                    barFill.className = 'progress-animated';
                    barFill.style.background = 'linear-gradient(90deg, #6c5ce7, #00cec9)';

                    timeBadge.innerText = `${data.elapsed_seconds}s / ${data.timeout_seconds}s (${data.progress_pct}%)`;
                    packetsVal.innerText = data.packets_sent;
                    targetSsidVal.innerText = data.target_ssid || document.getElementById('wifiSsidInput').value || '--';
                    remainingVal.innerText = `${data.remaining_seconds}s`;
                    devicesJoinedVal.innerText = data.discovered_devices ? data.discovered_devices.length : 0;

                    if (hdrBadge) {
                        hdrBadge.style.display = 'inline-flex';
                        if (hdrSec) hdrSec.innerText = data.remaining_seconds;
                    }
                } else if (data.is_scanning) {
                    toggleBtn.innerText = '🚀 Start Wi-Fi Provisioning';
                    toggleBtn.style.background = '';
                    toggleBtn.style.color = '';

                    statusText.innerText = 'SCANNING LOCAL SUBNET...';
                    statusText.style.color = 'var(--accent-warn)';
                    liveDot.style.background = 'var(--accent-warn)';
                    liveDot.className = 'pulse-dot';

                    barFill.className = 'progress-animated';
                    barFill.style.width = '100%';
                    barFill.style.background = 'linear-gradient(90deg, #f59e0b, #fdcb6e)';
                    if (hdrBadge) hdrBadge.style.display = 'none';
                } else {
                    toggleBtn.innerText = '🚀 Start Wi-Fi Provisioning';
                    toggleBtn.style.background = '';
                    toggleBtn.style.color = '';

                    statusText.innerText = data.elapsed_seconds > 0 ? 'Provisioning Completed / Idle' : 'Ready / Idle';
                    statusText.style.color = 'var(--text-muted)';
                    liveDot.style.background = data.elapsed_seconds > 0 ? 'var(--accent-green)' : 'var(--text-muted)';
                    liveDot.className = '';

                    barFill.className = '';
                    barFill.style.width = data.elapsed_seconds > 0 ? '100%' : '0%';
                    barFill.style.background = 'linear-gradient(90deg, #6c5ce7, #00cec9)';

                    if (data.elapsed_seconds > 0) {
                        timeBadge.innerText = `Completed (${data.elapsed_seconds}s)`;
                    } else {
                        timeBadge.innerText = `0s / ${data.timeout_seconds}s (0%)`;
                    }

                    packetsVal.innerText = data.packets_sent || 0;
                    targetSsidVal.innerText = data.target_ssid || '--';
                    remainingVal.innerText = '--';
                    devicesJoinedVal.innerText = data.discovered_devices ? data.discovered_devices.length : 0;
                    if (hdrBadge) hdrBadge.style.display = 'none';
                }

                // Discovered Devices Highlight
                if (data.discovered_devices && data.discovered_devices.length > 0) {
                    successBox.style.display = 'block';
                    successMsg.innerHTML = `🎉 ${data.discovered_devices.length} Device(s) Joined: ` + 
                        data.discovered_devices.map(d => `<strong>${d.ip}</strong> (${d.bssid || 'ESP Logger'})`).join(', ');
                } else {
                    successBox.style.display = 'none';
                }

                // Render live logs
                if (data.logs && data.logs.length > 0) {
                    const isScrolledToBottom = logBox.scrollHeight - logBox.clientHeight <= logBox.scrollTop + 30;
                    logBox.innerHTML = data.logs.map(log => {
                        let color = '#a4b0be';
                        if (log.includes('🎉') || log.includes('SUCCESS') || log.includes('Joined')) color = '#00b894';
                        else if (log.includes('📡') || log.includes('Broadcasting') || log.includes('🚀')) color = '#00cec9';
                        else if (log.includes('timeout') || log.includes('⏱️') || log.includes('⚠️')) color = '#fdcb6e';
                        else if (log.includes('Error') || log.includes('Failed')) color = '#ff4757';
                        return `<div style="color: ${color}; padding: 1px 0;">${log}</div>`;
                    }).join('');
                    if (isScrolledToBottom) {
                        logBox.scrollTop = logBox.scrollHeight;
                    }
                }
            }
        } catch(e) {}
    }

    async function toggleWifiConfig() {
        if (isWifiProvisioningRunning) {
            await fetch('/api/wifi/stop', { method: 'POST' });
            pollWifiProvisioningStatus();
            return;
        }

        const ssid = document.getElementById('wifiSsidInput').value.trim();
        const password = document.getElementById('wifiPwdInput').value;
        const host_ip = document.getElementById('wifiHostIpInput').value;

        if (!ssid) {
            alert('Please enter or select a 2.4 GHz Wi-Fi SSID to provision your devices.');
            return;
        }

        await fetch('/api/wifi/start', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ ssid, password, host_ip })
        });

        pollWifiProvisioningStatus();
    }

    async function triggerLanScan() {
        document.getElementById('wifiScanLanBtn').innerText = '🔍 Scanning...';
        await fetch('/api/wifi/scan-lan', { method: 'POST' });
        setTimeout(() => { document.getElementById('wifiScanLanBtn').innerText = '🔍 Scan LAN'; }, 3000);
        pollWifiProvisioningStatus();
    }

    async function exportCSV() {
        window.location.href = '/api/telemetry/export-csv';
    }

    // --- ORGANIZATION & LOGO BRANDING SETTINGS ---
    let currentBranding = {
        org_name: 'Zenaca',
        org_subtitle: 'AW5145W Smart Monitor',
        org_logo_data: ''
    };
    let activeLogoTab = 'upload';
    let tempLogoData = '';

    async function fetchBrandingSettings() {
        try {
            const res = await fetch('/api/settings/branding');
            if (res.ok) {
                const data = await res.json();
                currentBranding = data;
                applyBrandingToDOM(data);
            }
        } catch(e) {}
    }

    function applyBrandingToDOM(data) {
        const orgName = data.org_name || 'Zenaca';
        const orgSub = data.org_subtitle || 'AW5145W Smart Monitor';
        const logoData = data.org_logo_data || '';

        // Update document title
        document.title = `${orgName} • AW5145W Smart Monitor`;

        // Update sidebar organization name
        const sideNameEl = document.getElementById('sidebarOrgName');
        if (sideNameEl) {
            sideNameEl.innerText = orgName;
            sideNameEl.style.color = 'var(--accent-cyan)';
        }

        // Update sidebar organization subtitle
        const sideSubEl = document.getElementById('sidebarOrgSubtitle');
        if (sideSubEl) {
            sideSubEl.innerText = orgSub;
        }

        // Update top header title
        const pageHdrEl = document.getElementById('pageHeading');
        if (pageHdrEl) {
            pageHdrEl.innerText = `${orgSub}`;
        }

        // Update sidebar logo container
        const logoBox = document.getElementById('sidebarLogoContainer');
        if (logoBox) {
            if (logoData && (logoData.startsWith('data:image/') || logoData.startsWith('http://') || logoData.startsWith('https://'))) {
                logoBox.innerHTML = `<img src="${logoData}" style="width: 100%; height: 100%; object-fit: contain; border-radius: 10px;" alt="Logo">`;
            } else if (logoData) {
                logoBox.innerHTML = logoData;
            } else {
                logoBox.innerHTML = '🌐';
            }
        }
    }

    function openOrgBrandingModal() {
        document.getElementById('orgNameInput').value = currentBranding.org_name || 'Zenaca';
        document.getElementById('orgSubtitleInput').value = currentBranding.org_subtitle || 'AW5145W Smart Monitor';
        tempLogoData = currentBranding.org_logo_data || '';
        document.getElementById('orgLogoUrlInput').value = (tempLogoData.startsWith('http') || tempLogoData.startsWith('data:')) ? tempLogoData : '';
        setLogoTab('upload');
        updateBrandingPreview();
        document.getElementById('orgBrandingModal').classList.add('active');
    }

    function closeOrgBrandingModal() {
        document.getElementById('orgBrandingModal').classList.remove('active');
    }

    function setLogoTab(tab) {
        activeLogoTab = tab;
        document.getElementById('btnLogoTabUpload').className = tab === 'upload' ? 'btn small' : 'btn small secondary';
        document.getElementById('btnLogoTabEmoji').className = tab === 'emoji' ? 'btn small' : 'btn small secondary';
        document.getElementById('btnLogoTabUrl').className = tab === 'url' ? 'btn small' : 'btn small secondary';

        document.getElementById('logoSectionUpload').style.display = tab === 'upload' ? 'block' : 'none';
        document.getElementById('logoSectionEmoji').style.display = tab === 'emoji' ? 'block' : 'none';
        document.getElementById('logoSectionUrl').style.display = tab === 'url' ? 'block' : 'none';
    }

    function handleLogoFileSelect(event) {
        const file = event.target.files[0];
        if (!file) return;
        if (file.size > 2 * 1024 * 1024) {
            alert('Please select an image smaller than 2MB.');
            return;
        }
        const reader = new FileReader();
        reader.onload = function(e) {
            tempLogoData = e.target.result;
            updateBrandingPreview();
        };
        reader.readAsDataURL(file);
    }

    function selectPresetEmoji(emoji) {
        tempLogoData = emoji;
        updateBrandingPreview();
    }

    function onLogoUrlInput(val) {
        tempLogoData = val.trim();
        updateBrandingPreview();
    }

    function updateBrandingPreview() {
        const name = document.getElementById('orgNameInput').value.trim() || 'Zenaca';
        const sub = document.getElementById('orgSubtitleInput').value.trim() || 'AW5145W Smart Monitor';
        document.getElementById('previewOrgName').innerText = name;
        document.getElementById('previewOrgSubtitle').innerText = sub;

        const pLogoBox = document.getElementById('previewLogoBox');
        if (tempLogoData && (tempLogoData.startsWith('data:image/') || tempLogoData.startsWith('http://') || tempLogoData.startsWith('https://'))) {
            pLogoBox.innerHTML = `<img src="${tempLogoData}" style="width: 100%; height: 100%; object-fit: contain; border-radius: 8px;" alt="Logo">`;
        } else if (tempLogoData) {
            pLogoBox.innerHTML = tempLogoData;
        } else {
            pLogoBox.innerHTML = '🌐';
        }
    }

    async function saveOrgBranding() {
        const orgName = document.getElementById('orgNameInput').value.trim() || 'Zenaca';
        const orgSubtitle = document.getElementById('orgSubtitleInput').value.trim() || 'AW5145W Smart Monitor';

        const payload = {
            org_name: orgName,
            org_subtitle: orgSubtitle,
            org_logo_data: tempLogoData
        };

        const res = await fetch('/api/settings/branding', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });

        if (res.ok) {
            currentBranding = payload;
            applyBrandingToDOM(payload);
            closeOrgBrandingModal();
            alert('✓ Organization Name and Logo updated successfully!');
        } else {
            alert('Failed to save organization branding.');
        }
    }

    async function resetOrgBrandingDefault() {
        if (!confirm('Reset organization name and logo to system defaults?')) return;
        document.getElementById('orgNameInput').value = 'Zenaca';
        document.getElementById('orgSubtitleInput').value = 'AW5145W Smart Monitor';
        tempLogoData = '';
        document.getElementById('orgLogoUrlInput').value = '';
        updateBrandingPreview();
        await saveOrgBranding();
    }

    // Polling intervals
    setInterval(pollLiveTelemetry, 1000);
    setInterval(fetchNetworkStatus, 5000);
    setInterval(pollWifiProvisioningStatus, 500);
    fetchBrandingSettings();
    loadRecordFrequency();
    pollLiveTelemetry();
    fetchNetworkStatus();
    loadRouterConfigs();
    pollWifiProvisioningStatus();
</script>
</body>
</html>
"""


class WebRequestHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, data: Any, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_SPA_DASHBOARD.encode("utf-8"))

        elif path == "/api/telemetry/live":
            status_list = poller.get_live_status()
            self._send_json(status_list)

        elif path == "/api/devices":
            devices = storage_db.get_all_devices()
            self._send_json(devices)

        elif path == "/api/alarms":
            unack = storage_db.get_unacknowledged_alarms()
            ack = storage_db.get_acknowledged_alarms()
            history = storage_db.get_all_alarms(limit=30)
            self._send_json({"unacknowledged": unack, "acknowledged": ack, "active": unack, "history": history})

        elif path == "/api/escalation/config":
            settings = storage_db.get_alarm_settings()
            self._send_json(settings)

        elif path == "/api/network-info":
            info = network_utils.get_connected_wifi_info()
            self._send_json(info)

        elif path == "/api/network-status":
            info = network_utils.get_connected_wifi_info()
            devices = storage_db.get_all_devices()
            device_ips = [d["ip"] for d in devices if d.get("is_active", 1)]
            mismatch_data = network_utils.detect_subnet_mismatch(device_ips, info.get("ip", "127.0.0.1"))
            combined = {**info, **mismatch_data}
            self._send_json(combined)

        elif path == "/api/wifi/status":
            status_data = get_wifi_status_data()
            self._send_json(status_data)

        elif path == "/api/network/scan-wifi-networks":
            networks = network_utils.scan_nearby_wifi_networks()
            self._send_json(networks)

        elif path == "/api/routers":
            routers = storage_db.get_all_router_configs()
            self._send_json(routers)

        elif path == "/api/devices/test-connection":
            dev_id = int(query.get("id", [0])[0])
            devices = storage_db.get_all_devices()
            target_dev = next((d for d in devices if d["id"] == dev_id), None)
            if not target_dev:
                self._send_json({"online": False, "error": "Device not found in registry."}, status=404)
                return

            # Live probe test
            import time
            start_t = time.time()
            ip = target_dev["ip"]
            port = int(target_dev.get("port", 502))
            protocol = target_dev.get("protocol", "modbus")

            is_open = network_utils.test_tcp_port(ip, port, timeout=1.2)
            latency_ms = int((time.time() - start_t) * 1000)

            if is_open:
                # Query reading
                t_val, h_val = poller.poll_single_device(target_dev)
                self._send_json({
                    "online": True,
                    "latency_ms": max(1, latency_ms),
                    "temp_c": t_val,
                    "hum_pct": h_val,
                    "message": f"Successfully communicated with {protocol.upper()} device at {ip}:{port}."
                })
            else:
                self._send_json({
                    "online": False,
                    "latency_ms": latency_ms,
                    "temp_c": None,
                    "hum_pct": None,
                    "error": f"Connection refused or timed out connecting to {ip}:{port} ({protocol.upper()})."
                })

        elif path == "/api/backup/config":
            cfg = storage_db.get_backup_settings()
            self._send_json(cfg)

        elif path == "/api/backup/export-file":
            backup_dict = storage_db.export_full_backup_dict()
            json_bytes = json.dumps(backup_dict, indent=2).encode("utf-8")
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Disposition", f"attachment; filename=zenaca_backup_{ts}.json")
            self.send_header("Content-Length", str(len(json_bytes)))
            self.end_headers()
            self.wfile.write(json_bytes)

        elif path == "/api/backup/download-weekly-pdf":
            days = int(query.get("days", [7])[0])
            pdf_bytes = backup_engine.generate_weekly_pdf(days=days)
            ts = datetime.now().strftime("%Y%m%d")
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", f"attachment; filename=zenaca_aw5145w_report_{ts}.pdf")
            self.send_header("Content-Length", str(len(pdf_bytes)))
            self.end_headers()
            self.wfile.write(pdf_bytes)

        elif path == "/api/backup/download-weekly-csv":
            days = int(query.get("days", [7])[0])
            csv_text = backup_engine.generate_weekly_csv(days=days)
            csv_bytes = csv_text.encode("utf-8")
            ts = datetime.now().strftime("%Y%m%d")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f"attachment; filename=zenaca_aw5145w_data_{ts}.csv")
            self.send_header("Content-Length", str(len(csv_bytes)))
            self.end_headers()
            self.wfile.write(csv_bytes)

        elif path == "/api/telemetry/history":
            dev_id = int(query.get("device_id", [0])[0]) if "device_id" in query and query["device_id"][0] not in ("all", "0", "") else None
            hours = float(query.get("hours", [24])[0])
            start_epoch = float(query.get("start_epoch", [0])[0]) if "start_epoch" in query else None
            end_epoch = float(query.get("end_epoch", [0])[0]) if "end_epoch" in query else None

            if start_epoch and end_epoch:
                history = storage_db.get_telemetry_history_range(device_id=dev_id, start_epoch=start_epoch, end_epoch=end_epoch)
            else:
                history = storage_db.get_telemetry_history(device_id=dev_id, hours=hours)
            self._send_json(history)

        elif path == "/api/telemetry/export-csv":
            dev_id = int(query.get("device_id", [0])[0]) if "device_id" in query and query["device_id"][0] not in ("all", "0", "") else None
            hours = float(query.get("hours", [24])[0])
            history = storage_db.get_telemetry_history(device_id=dev_id, hours=hours)
            csv_data = "Timestamp,Device Name,Location,Temperature (°C),Humidity (% RH)\n"
            for h in history:
                csv_data += f"{h['timestamp']},{h['device_name']},{h['location']},{h['temp_c']},{h['hum_pct']}\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", f"attachment; filename=zenaca_aw5145w_telemetry_{int(hours)}h.csv")
            self.end_headers()
            self.wfile.write(csv_data.encode("utf-8"))

        elif path == "/api/settings/branding":
            app_settings = storage_db.get_app_settings()
            self._send_json({
                "org_name": app_settings.get("org_name", "Zenaca"),
                "org_subtitle": app_settings.get("org_subtitle", "AW5145W Smart Monitor"),
                "org_logo_data": app_settings.get("org_logo_data", ""),
                "theme": app_settings.get("theme", "cyberpunk")
            })

        elif path == "/api/settings/record-frequency":
            app_settings = storage_db.get_app_settings()
            self._send_json({
                "record_interval_val": app_settings.get("record_interval_val", 5.0),
                "record_interval_unit": app_settings.get("record_interval_unit", "seconds"),
                "record_interval_sec": app_settings.get("record_interval_sec", 5.0)
            })

        else:
            self.send_error(404, "Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        content_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_len).decode("utf-8", errors="ignore") if content_len > 0 else "{}"

        try:
            data = json.loads(body) if body else {}
        except Exception:
            data = {}

        if path == "/api/devices/save":
            dev_id = data.get("id")
            name = data.get("name", "ESP Device")
            ip = data.get("ip", "")
            location = data.get("location", "Main Area")
            protocol = data.get("protocol", "modbus")
            port = int(data.get("port", 502))
            unit_id = int(data.get("unit_id", 1))
            temp_min = float(data.get("temp_min", 15.0))
            temp_warn_min = float(data.get("temp_warn_min", 18.0))
            temp_warn_max = float(data.get("temp_warn_max", 30.0))
            temp_max = float(data.get("temp_max", 35.0))
            hum_min = float(data.get("hum_min", 20.0))
            hum_warn_min = float(data.get("hum_warn_min", 35.0))
            hum_warn_max = float(data.get("hum_warn_max", 65.0))
            hum_max = float(data.get("hum_max", 75.0))

            if dev_id:
                storage_db.update_device(dev_id, name, ip, location, protocol, port, unit_id, 1,
                                         temp_min, temp_warn_min, temp_warn_max, temp_max,
                                         hum_min, hum_warn_min, hum_warn_max, hum_max, 1)
            else:
                storage_db.add_device(name, ip, location, protocol, port, unit_id,
                                      temp_min, temp_warn_min, temp_warn_max, temp_max,
                                      hum_min, hum_warn_min, hum_warn_max, hum_max)

            self._send_json({"status": "saved"})

        elif path == "/api/devices/delete":
            dev_id = int(query.get("id", [0])[0])
            if dev_id:
                storage_db.delete_device(dev_id)
            self._send_json({"status": "deleted"})

        elif path == "/api/devices/batch-delete":
            dev_ids = data.get("device_ids", [])
            count = storage_db.batch_delete_devices(dev_ids)
            self._send_json({"status": "deleted", "count": count})

        elif path == "/api/devices/cleanup-inactive":
            dev_ids = data.get("device_ids", [])
            count = storage_db.cleanup_inactive_devices(dev_ids)
            self._send_json({"status": "cleaned", "count": count})

        elif path == "/api/alarms/ack":
            alarm_id = int(query.get("id", [0])[0])
            if alarm_id:
                storage_db.acknowledge_alarm(alarm_id)
            self._send_json({"status": "acknowledged"})

        elif path == "/api/escalation/save":
            storage_db.update_alarm_settings(
                smtp_server=data.get("smtp_server", ""),
                smtp_port=int(data.get("smtp_port", 587)),
                smtp_user=data.get("smtp_user", ""),
                smtp_password=data.get("smtp_password", ""),
                smtp_use_tls=int(data.get("smtp_use_tls", 1)),
                sender_email=data.get("sender_email", ""),
                level1_emails=data.get("level1_emails", ""),
                level2_emails=data.get("level2_emails", ""),
                escalation_delay_minutes=int(data.get("escalation_delay_minutes", 5)),
                is_enabled=int(data.get("is_enabled", 1))
            )
            self._send_json({"status": "saved"})

        elif path == "/api/escalation/test-email":
            settings = storage_db.get_alarm_settings()
            recipients = [e.strip() for e in settings.get("level1_emails", "").split(",") if "@" in e]
            if not recipients:
                self._send_json({"success": False, "message": "No valid Level 1 recipient email configured."}, status=400)
                return

            success, msg = send_smtp_email(
                settings, recipients,
                "🧪 [TEST ALERT] ZENACA AW5145W Smart Monitor Alert System",
                "<h3>ZENACA AW5145W Smart Monitor Test Alert</h3><p>Your 2-Level Email Escalation & SMTP configuration is verified and functioning properly.</p>"
            )
            self._send_json({"success": success, "message": msg})

        elif path == "/api/wifi/start":
            ssid = data.get("ssid", "")
            pwd = data.get("password", "")
            host_ip = data.get("host_ip") or None
            start_wifi_provisioning(ssid, pwd, host_ip)
            self._send_json({"status": "started"})

        elif path == "/api/wifi/stop":
            stop_wifi_provisioning()
            self._send_json({"status": "stopped"})

        elif path == "/api/wifi/scan-lan":
            run_subnet_scan()
            self._send_json({"status": "scanning"})

        elif path == "/api/wifi/rename":
            name = data.get("name", "").strip()
            ssid = data.get("ssid", "").strip()
            router_id = data.get("router_id")
            password = data.get("password", "")
            subnet_prefix = data.get("subnet_prefix", "")
            gateway_ip = data.get("gateway_ip", "")
            notes = data.get("notes", "")

            success = storage_db.rename_wifi_network(
                name=name,
                ssid=ssid,
                router_id=router_id,
                password=password,
                subnet_prefix=subnet_prefix,
                gateway_ip=gateway_ip,
                notes=notes
            )
            self._send_json({"success": success, "status": "renamed"})

        elif path == "/api/routers/save":
            r_id = data.get("id")
            name = data.get("name", "Wi-Fi Router")
            ssid = data.get("ssid", "")
            password = data.get("password", "")
            subnet_prefix = data.get("subnet_prefix", "192.168.0")
            gateway_ip = data.get("gateway_ip", "192.168.0.1")
            notes = data.get("notes", "")

            if r_id:
                storage_db.update_router_config(int(r_id), name, ssid, password, subnet_prefix, gateway_ip, 1, notes)
            else:
                storage_db.add_router_config(name, ssid, password, subnet_prefix, gateway_ip, 1, notes)

            self._send_json({"status": "saved"})

        elif path == "/api/routers/delete":
            r_id = int(query.get("id", [0])[0])
            if r_id:
                storage_db.delete_router_config(r_id)
            self._send_json({"status": "deleted"})

        elif path == "/api/routers/scan-all":
            routers = storage_db.get_all_router_configs()
            subnets = list(set([r["subnet_prefix"] for r in routers if r.get("subnet_prefix")]))
            host_ip = network_utils.get_default_local_ip()
            host_prefix = network_utils.get_subnet_prefix(host_ip)
            if host_prefix not in subnets and host_prefix != "127.0.0":
                subnets.append(host_prefix)

            discovered = network_utils.scan_all_router_subnets(subnets)
            self._send_json(discovered)

        elif path == "/api/backup/config":
            storage_db.update_backup_settings(
                online_path=data.get("online_path", ""),
                auto_path_backup=int(data.get("auto_path_backup", 0)),
                weekly_email_recipients=data.get("weekly_email_recipients", ""),
                weekly_schedule_day=data.get("weekly_schedule_day", "Monday"),
                weekly_schedule_time=data.get("weekly_schedule_time", "00:00"),
                weekly_include_csv=int(data.get("weekly_include_csv", 1)),
                weekly_include_pdf=int(data.get("weekly_include_pdf", 1)),
                highlight_out_of_limits=int(data.get("highlight_out_of_limits", 1))
            )
            self._send_json({"status": "saved"})

        elif path == "/api/backup/export-online-path":
            target_path = data.get("target_path", "")
            success, file_path, msg = backup_engine.copy_backup_to_online_path(target_path)
            self._send_json({"success": success, "file_path": file_path if success else "", "message": msg, "error": msg if not success else ""})

        elif path == "/api/backup/send-weekly-email":
            success, msg, recips = backup_engine.send_weekly_email_package(days=7)
            self._send_json({"success": success, "message": msg, "recipients": recips, "error": msg if not success else ""})

        elif path == "/api/backup/restore":
            file_name = data.get("file_name", "")
            content = data.get("content", "")
            mode = data.get("mode", "merge")

            if file_name.endswith(".csv"):
                success, msg, count = storage_db.import_telemetry_csv_data(content)
                self._send_json({"success": success, "imported_count": count, "message": msg, "error": "" if success else msg})
            else:
                try:
                    backup_dict = json.loads(content)
                    success, msg, stats = storage_db.import_full_backup_dict(backup_dict, mode=mode)
                    self._send_json({"success": success, "stats": stats, "device_count": stats.get("devices", 0), "history_count": stats.get("telemetry", 0), "message": msg, "error": "" if success else msg})
                except Exception as e:
                    self._send_json({"success": False, "error": f"JSON parsing failed: {str(e)}"}, status=400)

        elif path == "/api/settings":
            storage_db.update_app_settings(
                theme=data.get("theme", "cyberpunk"),
                daylight_mode=int(data.get("daylight_mode", 0))
            )
            self._send_json({"status": "saved"})

        elif path == "/api/settings/branding":
            org_name = data.get("org_name", "Zenaca")
            org_subtitle = data.get("org_subtitle", "AW5145W Smart Monitor")
            org_logo_data = data.get("org_logo_data", "")
            storage_db.update_org_branding(org_name, org_subtitle, org_logo_data)
            self._send_json({"status": "saved", "message": "Organization branding saved successfully."})

        elif path == "/api/settings/record-frequency":
            interval_val = float(data.get("interval_val", 5.0))
            interval_unit = str(data.get("interval_unit", "seconds"))
            result = storage_db.update_record_frequency(interval_val, interval_unit)
            self._send_json({"status": "saved", "message": "Record frequency updated successfully.", **result})

        elif path == "/api/network/scan-active-subnet":
            prefix = data.get("subnet_prefix")
            if not prefix:
                host_ip = network_utils.get_default_local_ip()
                prefix = network_utils.get_subnet_prefix(host_ip)
            results = network_utils.scan_and_probe_customer_subnet(prefix, timeout=0.35)
            self._send_json(results)

        elif path == "/api/network/adopt-devices":
            devices_to_adopt = data.get("devices", [])
            rebind = data.get("rebind_offline", False)
            existing_devices = storage_db.get_all_devices()
            offline_devices = [d for d in existing_devices if not poller.live_cache.get(d["id"], {}).get("is_online", False)]
            
            adopted_count = 0
            for idx, dev in enumerate(devices_to_adopt):
                ip = dev.get("ip")
                if not ip:
                    continue
                match = next((d for d in existing_devices if d["ip"] == ip), None)
                if match:
                    continue
                
                if rebind and idx < len(offline_devices):
                    old_d = offline_devices[idx]
                    storage_db.update_device(
                        old_d["id"], old_d["name"], ip, old_d.get("location", "Customer Site"),
                        dev.get("protocol", "modbus"), int(dev.get("port", 502)),
                        int(old_d.get("unit_id", 1)), 1,
                        float(old_d.get("temp_min", 15.0)), float(old_d.get("temp_warn_min", 18.0)),
                        float(old_d.get("temp_warn_max", 30.0)), float(old_d.get("temp_max", 35.0)),
                        float(old_d.get("hum_min", 20.0)), float(old_d.get("hum_warn_min", 35.0)),
                        float(old_d.get("hum_warn_max", 65.0)), float(old_d.get("hum_max", 75.0)), 1
                    )
                    adopted_count += 1
                else:
                    subnet = network_utils.get_subnet_prefix(ip)
                    storage_db.add_device(
                        f"AW5145W Sensor ({ip.split('.')[-1]})",
                        ip,
                        f"Zone ({subnet}.x)",
                        dev.get("protocol", "modbus"),
                        int(dev.get("port", 502)),
                        1
                    )
                    adopted_count += 1

            self._send_json({"status": "adopted", "count": adopted_count})

        else:
            self.send_error(404, "Not Found")


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def run_web_server(port: int = 8080):
    alarm_engine.start()
    poller.start()
    backup_engine.start()

    server = ThreadingHTTPServer(("0.0.0.0", port), WebRequestHandler)
    print(f"[*] ZENACA AW5145W Smart Monitor running at http://localhost:{port}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[*] Stopping platform...")
    finally:
        backup_engine.stop()
        poller.stop()
        alarm_engine.stop()
        server.server_close()


if __name__ == "__main__":
    run_web_server(8080)
