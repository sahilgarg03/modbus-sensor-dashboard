"""
Temperature & Humidity Logger Probe, Network Scanner & Telemetry Receiver
Probes provisioned ESP devices via Modbus TCP (Port 502), HTTP REST, and UDP beacons.
"""

import json
import re
import socket
import struct
import threading
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Optional, Any, List, Callable, Tuple


class LoggerReading:
    def __init__(self, temperature_c: Optional[float] = None,
                 humidity_pct: Optional[float] = None,
                 device_name: str = "ESP Logger",
                 raw_payload: str = "",
                 endpoint: str = "",
                 rssi: Optional[int] = None,
                 uptime_sec: Optional[int] = None,
                 ip_address: Optional[str] = None):
        self.temperature_c = round(temperature_c, 2) if temperature_c is not None else None
        self.temperature_f = round(temperature_c * 9.0 / 5.0 + 32.0, 2) if temperature_c is not None else None
        self.humidity_pct = round(humidity_pct, 2) if humidity_pct is not None else None
        self.device_name = device_name
        self.raw_payload = raw_payload
        self.endpoint = endpoint
        self.rssi = rssi
        self.uptime_sec = uptime_sec
        self.ip_address = ip_address
        self.timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "temperature_c": self.temperature_c,
            "temperature_f": self.temperature_f,
            "humidity_pct": self.humidity_pct,
            "device_name": self.device_name,
            "endpoint": self.endpoint,
            "rssi": self.rssi,
            "uptime_sec": self.uptime_sec,
            "ip_address": self.ip_address,
            "timestamp": self.timestamp,
            "raw_payload": self.raw_payload[:1000]
        }


def check_tcp_port(ip: str, port: int = 502, timeout: float = 0.3) -> bool:
    """Checks if a TCP port is open on the target IP."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((ip, port))
        try: s.shutdown(socket.SHUT_RDWR)
        except Exception: pass
        return True
    except Exception:
        return False
    finally:
        try: s.close()
        except Exception: pass


def read_modbus_tcp(ip: str, port: int = 502, unit_id: int = 1, timeout: float = 1.0) -> Optional[LoggerReading]:
    """
    Queries Modbus TCP Holding Registers (FC 0x03) on port 502.
    Register 0: Humidity (scaled x10)
    Register 1: Temperature (scaled x10)
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((ip, port))
        # Request 10 holding registers starting at 0
        # TxID=1, ProtoID=0, Len=6, UnitID=1, FC=3, StartAddr=0, Qty=10
        req = struct.pack('>HHHBBHH', 1, 0, 6, unit_id, 3, 0, 10)
        s.sendall(req)
        resp = s.recv(1024)
        if len(resp) >= 13:
            # resp[8] is byte count (e.g. 20)
            reg0 = struct.unpack('>H', resp[9:11])[0]   # Humidity x10
            reg1 = struct.unpack('>H', resp[11:13])[0]  # Temp x10
            
            # Handle signed temperature if negative
            signed_reg1 = struct.unpack('>h', resp[11:13])[0]
            temp_c = round(signed_reg1 / 10.0, 1)
            humidity = round(reg0 / 10.0, 1)

            raw_text = f"Modbus TCP Port 502 (FC03): Humidity={humidity} % RH (Reg0={reg0}), Temp={temp_c} °C (Reg1={reg1}) | Raw Hex: {resp.hex()}"

            return LoggerReading(
                temperature_c=temp_c,
                humidity_pct=humidity,
                device_name="ESP Modbus Temp & Humidity Logger",
                raw_payload=raw_text,
                endpoint=f"modbus://{ip}:{port}",
                ip_address=ip
            )
    except Exception:
        pass
    finally:
        try: s.shutdown(socket.SHUT_RDWR)
        except Exception: pass
        try: s.close()
        except Exception: pass

    return None


def is_error_page(content: str) -> bool:
    lower = content.lower()
    error_signatures = [
        "400 bad request",
        "404 not found",
        "500 internal server error",
        "502 bad gateway",
        "503 service unavailable",
        "file not found",
        "<title>400",
        "<title>404",
        "<title>500",
        "invalid request",
        "not allowed"
    ]
    return any(sig in lower for sig in error_signatures)


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = re.sub(r'[^\d\.\-\+]', '', val.strip())
        if cleaned:
            try:
                return float(cleaned)
            except Exception:
                pass
    return None


def parse_sensor_payload(content: str, endpoint: str, ip_address: Optional[str] = None) -> LoggerReading:
    clean_content = content.strip()

    if is_error_page(clean_content):
        return LoggerReading(temperature_c=None, humidity_pct=None,
                             device_name="HTTP Response", raw_payload=clean_content,
                             endpoint=endpoint, ip_address=ip_address)

    temp_c = None
    humidity = None
    device_name = "ESP Sensor"
    rssi = None
    uptime = None

    try:
        data = json.loads(clean_content)
        if isinstance(data, dict):
            for k, v in data.items():
                k_lower = k.lower().strip().replace("_", "").replace("-", "").replace(" ", "")
                if k_lower in ("t", "temp", "temperature", "degc", "temperaturec", "tempc", "t1", "temp1", "val1"):
                    val = _safe_float(v)
                    if val is not None:
                        if isinstance(v, int) and v > 150: val = v / 10.0 if v <= 1000 else v / 100.0
                        temp_c = val
                elif k_lower in ("tempf", "degf", "temperaturef", "fahrenheit"):
                    tf = _safe_float(v)
                    if tf is not None: temp_c = round((tf - 32.0) * 5.0 / 9.0, 2)
                elif k_lower in ("h", "hum", "humidity", "rh", "humpct", "humiditypct", "h1", "hum1", "val2"):
                    val = _safe_float(v)
                    if val is not None:
                        if isinstance(v, int) and v > 100: val = v / 10.0 if v <= 1000 else v / 100.0
                        humidity = val
                elif k_lower in ("name", "device", "devicename", "hostname", "id"):
                    device_name = str(v)

            if temp_c is not None or humidity is not None:
                return LoggerReading(temperature_c=temp_c, humidity_pct=humidity,
                                     device_name=device_name, raw_payload=clean_content,
                                     endpoint=endpoint, rssi=rssi, uptime_sec=uptime,
                                     ip_address=ip_address)
    except Exception:
        pass

    t_match = re.search(r'(?:temp(?:erature)?|degc|°c|t1)\s*[:=]\s*([+\-]?[0-9]+(?:\.[0-9]+)?)', clean_content, re.IGNORECASE)
    if t_match:
        temp_c = _safe_float(t_match.group(1))

    h_match = re.search(r'(?:hum(?:idity)?|rh|%rh|h1)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)', clean_content, re.IGNORECASE)
    if h_match:
        humidity = _safe_float(h_match.group(1))

    return LoggerReading(temperature_c=temp_c, humidity_pct=humidity,
                         device_name=device_name, raw_payload=clean_content,
                         endpoint=endpoint, rssi=rssi, uptime_sec=uptime,
                         ip_address=ip_address)


def probe_device(ip: str, custom_path: Optional[str] = None, timeout: float = 1.0) -> Optional[LoggerReading]:
    """
    Universal probe: Queries Modbus TCP (Port 502) first, then HTTP REST endpoints.
    """
    # 1. Modbus TCP Probe (Native for ESP Modbus Logger)
    mb_reading = read_modbus_tcp(ip, port=502, timeout=timeout)
    if mb_reading:
        return mb_reading

    # 2. HTTP REST Probe
    candidate_paths = [custom_path if custom_path.startswith("/") else f"/{custom_path}"] if custom_path else ["/data", "/sensor", "/api/sensor", "/readings", "/json", "/status", "/temp"]

    for port in [80, 8080, 5000]:
        if not check_tcp_port(ip, port, timeout=0.2):
            continue

        for path in candidate_paths:
            url = f"http://{ip}:{port}{path}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "ESP-Logger-Configurator/1.0"})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    if resp.status == 200:
                        body = resp.read().decode("utf-8", errors="ignore")
                        if not is_error_page(body) and len(body.strip()) > 0:
                            reading = parse_sensor_payload(body, url, ip_address=ip)
                            if reading.temperature_c is not None or reading.humidity_pct is not None:
                                return reading
            except Exception:
                continue

    return None


# Alias for backward compatibility
probe_device_http = probe_device


def probe_all_endpoints(ip: str, port: int = 80, timeout: float = 1.0) -> List[Dict[str, Any]]:
    results = []

    # Test Modbus TCP
    mb = read_modbus_tcp(ip, port=502, timeout=timeout)
    if mb:
        results.append({
            "path": "Modbus TCP (Port 502)",
            "status": "200 (Modbus OK)",
            "temp_c": mb.temperature_c,
            "humidity_pct": mb.humidity_pct,
            "body_preview": mb.raw_payload,
            "is_error": False
        })
    else:
        results.append({
            "path": "Modbus TCP (Port 502)",
            "status": "No Response / Port Closed",
            "temp_c": None,
            "humidity_pct": None,
            "body_preview": "Port 502 did not respond",
            "is_error": True
        })

    # Test HTTP Paths
    paths = ["/", "/data", "/sensor", "/api/sensor", "/readings", "/json", "/status", "/temp"]
    for p in paths:
        url = f"http://{ip}:{port}{p}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ESP-Logger-Configurator/1.0"})
            with urllib.request.urlopen(req, timeout=0.5) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
                reading = parse_sensor_payload(body, url, ip_address=ip)
                results.append({
                    "path": p,
                    "status": resp.status,
                    "temp_c": reading.temperature_c,
                    "humidity_pct": reading.humidity_pct,
                    "body_preview": body[:120],
                    "is_error": is_error_page(body)
                })
        except urllib.error.HTTPError as e:
            results.append({
                "path": p,
                "status": e.code,
                "temp_c": None,
                "humidity_pct": None,
                "body_preview": f"HTTP Error {e.code}: {e.reason}",
                "is_error": True
            })
        except Exception as e:
            results.append({
                "path": p,
                "status": "Failed",
                "temp_c": None,
                "humidity_pct": None,
                "body_preview": str(e),
                "is_error": True
            })

    return results


def scan_subnet_for_esp(local_ip: str,
                        on_device_found: Optional[Callable[[Dict[str, Any]], None]] = None,
                        on_progress: Optional[Callable[[int, int], None]] = None,
                        timeout: float = 0.3) -> List[Dict[str, Any]]:
    """
    Rapidly scans the local /24 subnet for active devices.
    Prioritizes Modbus TCP Port 502 and excludes default gateway router IPs.
    """
    parts = local_ip.split(".")
    if len(parts) != 4 or parts[0] == "127":
        return []

    subnet_prefix = f"{parts[0]}.{parts[1]}.{parts[2]}."
    gateway_ip = f"{subnet_prefix}1"
    ip_list = [f"{subnet_prefix}{i}" for i in range(1, 255)]
    total_ips = len(ip_list)
    found_devices: List[Dict[str, Any]] = []
    completed = 0

    def check_single_ip(target_ip: str):
        nonlocal completed
        # Skip own host IP and default gateway (.1) to avoid router web GUI false positives
        if target_ip == local_ip or target_ip == gateway_ip:
            completed += 1
            return

        # Check Modbus TCP Port 502 or HTTP 80/8080
        is_modbus = check_tcp_port(target_ip, 502, timeout=timeout)
        is_http = check_tcp_port(target_ip, 80, timeout=timeout) or check_tcp_port(target_ip, 8080, timeout=timeout)

        if is_modbus or is_http:
            reading = probe_device(target_ip, timeout=0.8)
            dev_type = "ESP Modbus Logger" if is_modbus else "ESP Sensor"
            dev_info = {
                "ip": target_ip,
                "bssid": dev_type,
                "time_str": time.strftime("%H:%M:%S"),
                "has_sensor_data": reading is not None and (reading.temperature_c is not None or reading.humidity_pct is not None),
                "reading": reading.to_dict() if reading else None
            }
            found_devices.append(dev_info)
            if on_device_found:
                on_device_found(dev_info)

        completed += 1
        if on_progress and completed % 10 == 0:
            on_progress(completed, total_ips)

    with ThreadPoolExecutor(max_workers=60) as executor:
        list(executor.map(check_single_ip, ip_list))

    if on_progress:
        on_progress(total_ips, total_ips)

    return found_devices


class UDPTelemetryReceiver:
    LISTEN_PORTS = [18266, 7001, 8080, 8888, 5000, 4210, 1234]

    def __init__(self, on_reading: Callable[[LoggerReading], None]):
        self.on_reading = on_reading
        self.is_running = False
        self._sockets: List[socket.socket] = []
        self._threads: List[threading.Thread] = []

    def _listen_on_port(self, port: int):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(1.0)
            sock.bind(("0.0.0.0", port))
            self._sockets.append(sock)
        except Exception:
            if sock:
                try: sock.close()
                except Exception: pass
            return

        while self.is_running:
            try:
                data, (sender_ip, sender_port) = sock.recvfrom(1024)
                if not data:
                    continue
                
                text_payload = data.decode("utf-8", errors="ignore").strip()
                if len(text_payload) > 0 and not is_error_page(text_payload):
                    reading = parse_sensor_payload(text_payload, f"udp://{sender_ip}:{port}", ip_address=sender_ip)
                    if reading.temperature_c is not None or reading.humidity_pct is not None or len(reading.raw_payload) > 0:
                        self.on_reading(reading)
            except socket.timeout:
                continue
            except Exception:
                if not self.is_running:
                    break
                time.sleep(0.1)

        if sock:
            try: sock.close()
            except Exception: pass

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        for port in self.LISTEN_PORTS:
            t = threading.Thread(target=self._listen_on_port, args=(port,), daemon=True)
            self._threads.append(t)
            t.start()

    def stop(self):
        self.is_running = False
        for s in self._sockets:
            try: s.close()
            except Exception: pass
        self._sockets.clear()
        for t in self._threads:
            if t.is_alive():
                t.join(timeout=0.5)
        self._threads.clear()


class ContinuousLoggerMonitor:
    """
    Polls a configured temperature & humidity logger device every 1.0 second.
    """
    def __init__(self, device_ip: str, custom_path: Optional[str] = None, interval_sec: float = 1.0,
                 on_reading: Optional[Callable[[LoggerReading], None]] = None,
                 on_error: Optional[Callable[[str], None]] = None):
        self.device_ip = device_ip
        self.custom_path = custom_path
        self.interval_sec = interval_sec
        self.on_reading = on_reading
        self.on_error = on_error
        self.is_running = False
        self._thread: Optional[threading.Thread] = None
        self.latest_reading: Optional[LoggerReading] = None

    def _monitor_loop(self):
        while self.is_running:
            reading = probe_device(self.device_ip, custom_path=self.custom_path, timeout=0.9)
            if reading:
                self.latest_reading = reading
                if self.on_reading:
                    self.on_reading(reading)
            else:
                if self.on_error:
                    self.on_error(f"No response from {self.device_ip}")
            
            time.sleep(self.interval_sec)

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.is_running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
