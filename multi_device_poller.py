"""
Multi-Device Polling Engine
High-throughput asynchronous poller managing continuous telemetry acquisition for up to 100+ devices.
Supports Modbus TCP (Port 502) and HTTP REST protocols with socket recycling,
in-memory cache, history buffering, and real-time alarm evaluation.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional

import storage_db
import logger_probe
import network_utils
from alarm_engine import AlarmEngine


class MultiDevicePoller:
    def __init__(self, alarm_engine: AlarmEngine, poll_interval_sec: float = 1.0):
        self.alarm_engine = alarm_engine
        self.poll_interval_sec = poll_interval_sec
        self.is_running = False
        self._thread: Optional[threading.Thread] = None

        # In-memory live cache: device_id -> dict
        # { "temp_c": float, "temp_f": float, "hum_pct": float, "is_online": bool, "last_seen": str, "sparkline": list }
        self.live_cache: Dict[int, Dict[str, Any]] = {}
        self._last_db_save: Dict[int, float] = {} # device_id -> last epoch time saved to SQLite
        self._record_interval_sec: float = 5.0
        self._last_settings_check: float = 0.0

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._polling_loop, daemon=True)
        self._thread.start()
        print("[*] Multi-Device Poller started (1s polling cycle).")

    def stop(self):
        self.is_running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _poll_single_device(self, device: Dict[str, Any]):
        device_id = device["id"]
        ip = device["ip"]
        protocol = device.get("protocol", "modbus")
        port = int(device.get("port", 502))
        unit_id = int(device.get("unit_id", 1))

        reading = None
        if protocol == "modbus" or port == 502:
            reading = logger_probe.read_modbus_tcp(ip, port=port, unit_id=unit_id, timeout=0.8)
        else:
            reading = logger_probe.probe_device(ip, timeout=0.8)

        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        now_epoch = time.time()

        if reading and (reading.temperature_c is not None or reading.humidity_pct is not None):
            temp_c = reading.temperature_c
            temp_f = reading.temperature_f
            hum_pct = reading.humidity_pct

            # Initialize cache item if needed
            if device_id not in self.live_cache:
                self.live_cache[device_id] = {
                    "device_id": device_id,
                    "name": device["name"],
                    "ip": ip,
                    "location": device.get("location", "Main Area"),
                    "temp_c": temp_c,
                    "temp_f": temp_f,
                    "hum_pct": hum_pct,
                    "is_online": True,
                    "last_seen": now_str,
                    "raw_payload": reading.raw_payload,
                    "sparkline_temp": [temp_c] * 10,
                    "sparkline_hum": [hum_pct] * 10
                }
            else:
                entry = self.live_cache[device_id]
                entry["name"] = device["name"]
                entry["location"] = device.get("location", "Main Area")
                entry["temp_c"] = temp_c
                entry["temp_f"] = temp_f
                entry["hum_pct"] = hum_pct
                entry["is_online"] = True
                entry["last_seen"] = now_str
                entry["raw_payload"] = reading.raw_payload

                # Update rolling sparkline array (keep last 15 points)
                entry["sparkline_temp"].append(temp_c)
                if len(entry["sparkline_temp"]) > 15:
                    entry["sparkline_temp"].pop(0)

                entry["sparkline_hum"].append(hum_pct)
                if len(entry["sparkline_hum"]) > 15:
                    entry["sparkline_hum"].pop(0)

            # Evaluate thresholds and trigger alarms if breached
            self.alarm_engine.evaluate_reading(device, temp_c, hum_pct)

            # Refresh dynamic record interval from settings
            if now_epoch - self._last_settings_check > 2.0:
                try:
                    s = storage_db.get_app_settings()
                    self._record_interval_sec = max(1.0, float(s.get("record_interval_sec", 5.0)))
                    self._last_settings_check = now_epoch
                except Exception:
                    pass

            # Save to SQLite at user-configured record frequency (in seconds or minutes)
            last_save = self._last_db_save.get(device_id, 0.0)
            if now_epoch - last_save >= self._record_interval_sec:
                storage_db.record_telemetry(device_id, temp_c, hum_pct)
                self._last_db_save[device_id] = now_epoch
        else:
            # Device unreachable
            if device_id in self.live_cache:
                self.live_cache[device_id]["is_online"] = False

    def _polling_loop(self):
        while self.is_running:
            try:
                devices = storage_db.get_all_devices()
                active_devices = [d for d in devices if d.get("is_active", 1)]

                if active_devices:
                    # Concurrently poll up to 50 devices in parallel
                    workers = min(50, len(active_devices))
                    with ThreadPoolExecutor(max_workers=workers) as executor:
                        list(executor.map(self._poll_single_device, active_devices))

            except Exception as e:
                print(f"[POLLER ERROR] {e}")

            time.sleep(self.poll_interval_sec)

    def get_live_status(self) -> List[Dict[str, Any]]:
        """
        Returns combined list of all devices with their live cached readings,
        thresholds, and current alarm status for the frontend dashboard.
        """
        devices = storage_db.get_all_devices()
        open_alarms = storage_db.get_all_open_alarms()
        alarm_map = {a["device_id"]: a for a in open_alarms}
        routers = storage_db.get_all_router_configs()
        router_map = {r["subnet_prefix"]: r["name"] for r in routers if r.get("subnet_prefix")}

        result = []
        for d in devices:
            dev_id = d["id"]
            cache = self.live_cache.get(dev_id, {})
            alarm_info = alarm_map.get(dev_id)
            is_acknowledged = bool(alarm_info and alarm_info.get("stage") == "ACKNOWLEDGED")

            dev_subnet = network_utils.get_subnet_prefix(d["ip"])
            wifi_name = router_map.get(dev_subnet, f"Subnet {dev_subnet}.x")

            temp_min = float(d.get("temp_min", 15.0))
            temp_warn_min = float(d.get("temp_warn_min", 18.0))
            temp_warn_max = float(d.get("temp_warn_max", 30.0))
            temp_max = float(d.get("temp_max", 35.0))
            hum_min = float(d.get("hum_min", 20.0))
            hum_warn_min = float(d.get("hum_warn_min", 35.0))
            hum_warn_max = float(d.get("hum_warn_max", 65.0))
            hum_max = float(d.get("hum_max", 75.0))

            # Determine 3-Tier operational status: 'WITHIN_LIMITS' (Green), 'WARNING' (Yellow), 'OUT_OF_LIMIT' (Red), 'OFFLINE' (Gray)
            is_online = cache.get("is_online", False) if dev_id in self.live_cache else False
            status = "OFFLINE"
            if is_online:
                temp_c = cache.get("temp_c")
                hum_pct = cache.get("hum_pct")

                # 1. Check Out-of-Limit (Red / Critical)
                is_temp_out = temp_c is not None and (temp_c < temp_min or temp_c > temp_max)
                is_hum_out = hum_pct is not None and (hum_pct < hum_min or hum_pct > hum_max)

                # 2. Check Warning Range (Yellow / Warning buffer)
                is_temp_warn = temp_c is not None and ((temp_min <= temp_c < temp_warn_min) or (temp_warn_max < temp_c <= temp_max))
                is_hum_warn = hum_pct is not None and ((hum_min <= hum_pct < hum_warn_min) or (hum_warn_max < hum_pct <= hum_max))

                if is_temp_out or is_hum_out:
                    status = "OUT_OF_LIMIT"
                elif is_temp_warn or is_hum_warn:
                    status = "WARNING"
                else:
                    status = "WITHIN_LIMITS"

            item = {
                "id": dev_id,
                "name": d["name"],
                "ip": d["ip"],
                "location": d.get("location", "Main Area"),
                "protocol": d.get("protocol", "modbus"),
                "port": d.get("port", 502),
                "is_active": d.get("is_active", 1),
                "is_online": is_online,
                "status": status,
                "wifi_name": wifi_name,
                "subnet": dev_subnet,
                "temp_c": cache.get("temp_c"),
                "temp_f": cache.get("temp_f"),
                "hum_pct": cache.get("hum_pct"),
                "last_seen": cache.get("last_seen", "--"),
                "raw_payload": cache.get("raw_payload", ""),
                "sparkline_temp": cache.get("sparkline_temp", []),
                "sparkline_hum": cache.get("sparkline_hum", []),
                "temp_min": temp_min,
                "temp_warn_min": temp_warn_min,
                "temp_warn_max": temp_warn_max,
                "temp_max": temp_max,
                "hum_min": hum_min,
                "hum_warn_min": hum_warn_min,
                "hum_warn_max": hum_warn_max,
                "hum_max": hum_max,
                "alarm_enabled": d.get("alarm_enabled", 1),
                "active_alarm": alarm_info if (alarm_info and alarm_info.get("stage") in ("LEVEL1", "LEVEL2")) else None,
                "alarm": alarm_info,
                "is_acknowledged": is_acknowledged
            }
            result.append(item)

        return result
