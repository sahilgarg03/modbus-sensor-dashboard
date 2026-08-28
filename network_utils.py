"""
Network Utilities for Windows / Cross-Platform Wi-Fi & Adapter Discovery
"""

import os
import re
import socket
import subprocess
import sys
from typing import Dict, List, Optional, Tuple, Any


def get_default_local_ip() -> str:
    """
    Finds the primary local IP address of the machine connected to the router.
    """
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Connect to an external address (does not send data) to determine interface route
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"
    finally:
        if s:
            try: s.close()
            except Exception: pass


def calculate_broadcast_ip(local_ip: str) -> str:
    """
    Calculates subnet broadcast address (e.g. 192.168.1.255) from local IP.
    """
    try:
        parts = local_ip.split(".")
        if len(parts) == 4 and parts[0] != "127":
            return f"{parts[0]}.{parts[1]}.{parts[2]}.255"
    except Exception:
        pass
    return "255.255.255.255"


def get_connected_wifi_info() -> Dict[str, Optional[str]]:
    """
    Attempts to detect the currently connected Wi-Fi SSID and BSSID.
    Supports Windows (netsh), macOS (airport/networksetup), and Linux (nmcli/iwgetid).
    """
    info: Dict[str, Optional[str]] = {
        "ssid": None,
        "bssid": None,
        "ip": get_default_local_ip(),
        "broadcast_ip": calculate_broadcast_ip(get_default_local_ip())
    }

    # 1. Windows: netsh wlan show interfaces
    if sys.platform.startswith("win"):
        try:
            res = subprocess.run(["netsh", "wlan", "show", "interfaces"],
                                 capture_output=True, text=True, timeout=3, creationflags=0x08000000)
            output = res.stdout
            ssid_match = re.search(r"^\s*SSID\s*:\s*(.+)$", output, re.MULTILINE)
            if ssid_match:
                info["ssid"] = ssid_match.group(1).strip()
            
            bssid_match = re.search(r"^\s*BSSID\s*:\s*([0-9a-fA-F:]{17})", output, re.MULTILINE)
            if bssid_match:
                info["bssid"] = bssid_match.group(1).strip()
            return info
        except Exception:
            pass

    # 2. macOS: networksetup or airport CLI
    elif sys.platform == "darwin":
        try:
            # airport utility
            airport_path = "/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport"
            if os.path.exists(airport_path):
                res = subprocess.run([airport_path, "-I"], capture_output=True, text=True, timeout=2)
                for line in res.stdout.splitlines():
                    if " SSID:" in line:
                        info["ssid"] = line.split(":", 1)[1].strip()
                    elif " BSSID:" in line:
                        info["bssid"] = line.split(":", 1)[1].strip()
            if not info["ssid"]:
                # Try networksetup on en0
                res = subprocess.run(["networksetup", "-getairportnetwork", "en0"], capture_output=True, text=True, timeout=2)
                if "Current Wi-Fi Network:" in res.stdout:
                    info["ssid"] = res.stdout.split(":", 1)[1].strip()
        except Exception:
            pass

    # 3. Linux: nmcli or iwgetid
    elif sys.platform.startswith("linux"):
        try:
            res = subprocess.run(["nmcli", "-t", "-f", "active,ssid,bssid", "dev", "wifi"],
                                 capture_output=True, text=True, timeout=2)
            for line in res.stdout.splitlines():
                if line.startswith("yes:"):
                    parts = line.split(":")
                    if len(parts) >= 2:
                        info["ssid"] = parts[1]
                    if len(parts) >= 3:
                        info["bssid"] = ":".join(parts[2:])
                    break
        except Exception:
            pass

    return info


def scan_nearby_wifi_networks() -> List[Dict[str, Any]]:
    """
    Scans for all Wi-Fi SSIDs visible in the physical area.
    Supports Windows (netsh wlan show networks mode=bssid),
    macOS (airport / networksetup), and Linux (nmcli / iwlist).
    Returns list of: [{'ssid': str, 'signal': str, 'auth': str, 'bssid': str, 'band': str, 'channel': int}]
    """
    networks: List[Dict[str, Any]] = []
    seen_ssids = set()

    # 1. Windows: netsh wlan show networks mode=bssid
    if sys.platform.startswith("win"):
        try:
            res = subprocess.run(["netsh", "wlan", "show", "networks", "mode=bssid"],
                                 capture_output=True, text=True, timeout=5, creationflags=0x08000000)
            output = res.stdout
            ssid_blocks = re.split(r"\nSSID \d+ : ", output)
            for block in ssid_blocks[1:]:
                lines = block.splitlines()
                if not lines:
                    continue
                ssid = lines[0].strip()
                if not ssid:
                    continue
                
                auth_match = re.search(r"Authentication\s*:\s*(.+)", block)
                signal_match = re.search(r"Signal\s*:\s*(\d+)%", block)
                bssid_match = re.search(r"BSSID \d+\s*:\s*([0-9a-fA-F:]{17})", block)
                channel_match = re.search(r"Channel\s*:\s*(\d+)", block)

                auth = auth_match.group(1).strip() if auth_match else "WPA2"
                signal = f"{signal_match.group(1)}%" if signal_match else "85%"
                bssid = bssid_match.group(1).strip() if bssid_match else None
                channel = int(channel_match.group(1)) if channel_match else 0
                band = "2.4 GHz" if (0 < channel <= 14) else ("5 GHz" if channel > 14 else "2.4/5 GHz")

                if ssid not in seen_ssids:
                    seen_ssids.add(ssid)
                    networks.append({
                        "ssid": ssid,
                        "signal": signal,
                        "auth": auth,
                        "bssid": bssid,
                        "band": band,
                        "channel": channel
                    })
        except Exception as e:
            print(f"[scan_nearby_wifi_networks win error] {e}")

    # 2. macOS: airport utility
    elif sys.platform == "darwin":
        try:
            airport_path = "/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport"
            if os.path.exists(airport_path):
                res = subprocess.run([airport_path, "-s"], capture_output=True, text=True, timeout=4)
                for line in res.stdout.splitlines()[1:]:
                    parts = line.strip().split()
                    if len(parts) >= 6:
                        ssid = parts[0]
                        bssid = parts[1]
                        rssi = parts[2]
                        channel = parts[3]
                        sec = " ".join(parts[6:]) if len(parts) > 6 else "WPA2"
                        if ssid and ssid not in seen_ssids:
                            seen_ssids.add(ssid)
                            try:
                                chan_num = int(channel.split(",")[0])
                                band = "2.4 GHz" if chan_num <= 14 else "5 GHz"
                            except Exception:
                                band = "2.4 GHz"
                            networks.append({
                                "ssid": ssid,
                                "signal": f"{rssi} dBm",
                                "auth": sec,
                                "bssid": bssid,
                                "band": band,
                                "channel": channel
                            })
        except Exception as e:
            print(f"[scan_nearby_wifi_networks mac error] {e}")

    # 3. Linux: nmcli
    elif sys.platform.startswith("linux"):
        try:
            res = subprocess.run(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY,CHAN,BSSID", "dev", "wifi", "list"],
                                 capture_output=True, text=True, timeout=4)
            for line in res.stdout.splitlines():
                parts = line.split(":")
                if len(parts) >= 3 and parts[0]:
                    ssid = parts[0]
                    signal = f"{parts[1]}%"
                    sec = parts[2]
                    chan = parts[3] if len(parts) > 3 else "1"
                    bssid = ":".join(parts[4:]) if len(parts) > 4 else None
                    if ssid not in seen_ssids:
                        seen_ssids.add(ssid)
                        try:
                            c_num = int(chan)
                            band = "2.4 GHz" if c_num <= 14 else "5 GHz"
                        except Exception:
                            band = "2.4 GHz"
                        networks.append({
                            "ssid": ssid,
                            "signal": signal,
                            "auth": sec,
                            "bssid": bssid,
                            "band": band,
                            "channel": chan
                        })
        except Exception as e:
            print(f"[scan_nearby_wifi_networks linux error] {e}")

    # Include currently connected Wi-Fi SSID if detected
    cur_info = get_connected_wifi_info()
    if cur_info.get("ssid") and cur_info["ssid"] not in seen_ssids:
        networks.insert(0, {
            "ssid": cur_info["ssid"],
            "signal": "98% (Connected)",
            "auth": "Connected",
            "bssid": cur_info.get("bssid"),
            "band": "2.4 GHz",
            "channel": 1
        })
        seen_ssids.add(cur_info["ssid"])

    # Include saved router profiles from storage_db
    try:
        import storage_db
        saved = storage_db.get_all_router_configs()
        for r in saved:
            if r.get("ssid") and r["ssid"] not in seen_ssids:
                networks.append({
                    "ssid": r["ssid"],
                    "signal": "Saved Profile",
                    "auth": "Saved",
                    "bssid": None,
                    "band": "2.4 GHz",
                    "channel": 1,
                    "password": r.get("password", "")
                })
                seen_ssids.add(r["ssid"])
    except Exception:
        pass

    return networks


def list_local_ip_adapters() -> List[Tuple[str, str]]:
    """
    Returns a list of (Adapter Name/Description, IP Address) for available network interfaces.
    """
    adapters = []
    primary_ip = get_default_local_ip()
    adapters.append((f"Default Wi-Fi Interface ({primary_ip})", primary_ip))

    try:
        hostname = socket.gethostname()
        for ip in socket.gethostbyname_ex(hostname)[2]:
            if ip != primary_ip and not ip.startswith("127."):
                adapters.append((f"Network Adapter ({ip})", ip))
    except Exception:
        pass

    # Add loopback option for offline testing
    adapters.append(("Local Loopback (127.0.0.1)", "127.0.0.1"))
    return adapters


def get_subnet_prefix(ip: str) -> str:
    """Extracts the /24 subnet prefix from an IP address (e.g. '192.168.0' from '192.168.0.116')."""
    parts = ip.strip().split(".")
    if len(parts) >= 3:
        return f"{parts[0]}.{parts[1]}.{parts[2]}"
    return "192.168.0"


def check_host_port(ip: str, port: int = 502, timeout: float = 0.35) -> bool:
    """Quickly tests if a specific TCP port is open on an IP address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        res = s.connect_ex((ip, port))
        return res == 0
    except Exception:
        return False
    finally:
        s.close()


def scan_subnet(subnet_prefix: str = "192.168.0", timeout: float = 0.35,
                ports: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    """
    High-speed parallel subnet scanner across 1..254.
    Checks ports 502 (Modbus TCP) and 80 (HTTP) to discover active IoT devices.
    """
    from concurrent.futures import ThreadPoolExecutor
    if ports is None:
        ports = [502, 80]

    cleaned_prefix = subnet_prefix.strip().split("/")[0]
    parts = cleaned_prefix.split(".")
    if len(parts) >= 3:
        cleaned_prefix = f"{parts[0]}.{parts[1]}.{parts[2]}"

    candidates = [f"{cleaned_prefix}.{i}" for i in range(1, 255)]
    discovered: List[Dict[str, Any]] = []

    def _probe_ip(ip: str):
        for port in ports:
            if check_host_port(ip, port=port, timeout=timeout):
                protocol = "modbus" if port == 502 else "http"
                discovered.append({
                    "ip": ip,
                    "port": port,
                    "protocol": protocol,
                    "subnet": cleaned_prefix,
                    "label": f"{protocol.upper()} Device ({ip}:{port})"
                })
                break

    with ThreadPoolExecutor(max_workers=64) as executor:
        list(executor.map(_probe_ip, candidates))

    discovered.sort(key=lambda x: [int(p) for p in x["ip"].split(".")])
    return discovered


def scan_all_router_subnets(subnets: List[str], timeout: float = 0.35) -> List[Dict[str, Any]]:
    """
    Concurrently scans multiple router subnets (e.g. ['192.168.0', '192.168.29']).
    """
    from concurrent.futures import ThreadPoolExecutor
    results: List[Dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=min(10, max(1, len(subnets)))) as executor:
        scan_futures = [executor.submit(scan_subnet, s, timeout) for s in subnets]
        for f in scan_futures:
            try:
                sub_results = f.result()
                results.extend(sub_results)
            except Exception:
                pass

    return results


def detect_subnet_mismatch(device_ips: List[str], host_ip: str) -> Dict[str, Any]:
    """
    Detects if the host machine is on a different subnet than configured devices.
    Returns analysis for UI advisory warnings.
    """
    host_prefix = get_subnet_prefix(host_ip)
    mismatched_devices = []

    for ip in device_ips:
        dev_prefix = get_subnet_prefix(ip)
        if dev_prefix != host_prefix and dev_prefix != "127.0.0":
            mismatched_devices.append({
                "ip": ip,
                "device_subnet": dev_prefix,
                "host_subnet": host_prefix
            })

    return {
        "has_mismatch": len(mismatched_devices) > 0,
        "host_ip": host_ip,
        "host_subnet": host_prefix,
        "mismatched_count": len(mismatched_devices),
        "mismatched_devices": mismatched_devices
    }


def scan_and_probe_customer_subnet(subnet_prefix: str, timeout: float = 0.35) -> List[Dict[str, Any]]:
    """
    Sweeps a subnet 1..254, discovers open Modbus/HTTP ports, and probes each responsive device
    for actual live temperature/humidity data.
    """
    from concurrent.futures import ThreadPoolExecutor
    import logger_probe

    discovered_raw = scan_subnet(subnet_prefix=subnet_prefix, timeout=timeout)
    detailed_results: List[Dict[str, Any]] = []

    def _probe_detailed(item: Dict[str, Any]):
        ip = item["ip"]
        port = item["port"]
        proto = item["protocol"]
        
        # Test probe for live data
        reading = None
        try:
            if proto == "modbus" or port == 502:
                reading = logger_probe.read_modbus_tcp(ip, port=port, timeout=0.8)
            else:
                reading = logger_probe.probe_http_endpoints(ip, port=port, timeout=0.8)
        except Exception:
            pass
        
        entry = {
            "ip": ip,
            "port": port,
            "protocol": proto,
            "subnet": item["subnet"],
            "is_online": True,
            "temp_c": reading.temperature_c if reading else None,
            "hum_pct": reading.humidity_pct if reading else None,
            "raw_payload": reading.raw_payload if reading else f"{proto.upper()} port open",
            "label": f"ESP {proto.upper()} Logger ({ip})"
        }
        detailed_results.append(entry)

    if discovered_raw:
        with ThreadPoolExecutor(max_workers=min(20, len(discovered_raw))) as executor:
            list(executor.map(_probe_detailed, discovered_raw))

    detailed_results.sort(key=lambda x: [int(p) for p in x["ip"].split(".")])
    return detailed_results

