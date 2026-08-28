"""
Command-Line Interface (CLI) for ESP-Touch Wi-Fi Provisioning
Usage:
    python cli.py --ssid "MyWiFiNetwork" --password "MySecretPass" [--timeout 60]
"""

import argparse
import sys
import time
from typing import Dict, Any

import esptouch_protocol
import network_utils
import logger_probe


def main():
    parser = argparse.ArgumentParser(
        description="ESP Wi-Fi Provisioning CLI Tool (ESP-Touch / SmartConfig)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    python cli.py -s "Office_WiFi" -p "password123"
    python cli.py -s "Home_2.4G" -p "secret" --timeout 90 --probe
        """
    )
    parser.add_argument("-s", "--ssid", help="Wi-Fi SSID name (2.4 GHz)", default=None)
    parser.add_argument("-p", "--password", help="Wi-Fi Password", default="")
    parser.add_argument("-b", "--bssid", help="Access Point BSSID MAC (optional)", default=None)
    parser.add_argument("-i", "--ip", help="Host interface IP address (optional)", default=None)
    parser.add_argument("-t", "--timeout", type=int, default=120, help="Broadcast timeout in seconds (default: 120)")
    parser.add_argument("--no-multicast", action="store_true", help="Disable multicast mode (broadcast only)")
    parser.add_argument("--probe", action="store_true", help="Automatically probe device for temperature/humidity after connection")

    args = parser.parse_args()

    # Detect SSID if not provided
    ssid = args.ssid
    if not ssid:
        wifi_info = network_utils.get_connected_wifi_info()
        ssid = wifi_info.get("ssid")
        if not ssid:
            print("[Error] No SSID provided and could not automatically detect connected Wi-Fi.")
            print("Please specify SSID with -s 'YourSSID'")
            sys.exit(1)
        print(f"[*] Auto-detected connected Wi-Fi SSID: '{ssid}'")

    host_ip = args.ip or network_utils.get_default_local_ip()
    broadcast_ip = network_utils.calculate_broadcast_ip(host_ip)

    print("=" * 60)
    print("  ESP Wi-Fi Configurator (SmartConfig / ESP-Touch)")
    print("=" * 60)
    print(f" Target SSID:       {ssid}")
    print(f" Password:          {'*' * len(args.password) if args.password else '(None/Open)'}")
    print(f" Host IP:           {host_ip}")
    print(f" Broadcast IP:      {broadcast_ip}")
    print(f" Multicast:         {'Disabled' if args.no_multicast else 'Enabled (234.x.x.x)'}")
    print(f" Timeout:           {args.timeout} seconds")
    print("=" * 60)
    print("[*] Starting UDP listener on port 18266 & 7001...")

    found_devices = []

    def on_device_found(dev_info: Dict[str, Any]):
        ip = dev_info.get("ip")
        mac = dev_info.get("bssid")
        print(f"\n[+] SUCCESS! Discovered ESP Device: IP={ip}, MAC={mac}")
        found_devices.append(dev_info)

    listener = esptouch_protocol.EsptouchListener(on_device_found=on_device_found, host_ip=host_ip)
    listener.start()

    print("[*] Broadcasting ESP-Touch provisioning packets...")
    broadcaster = esptouch_protocol.EsptouchBroadcaster(
        ssid=ssid,
        password=args.password,
        bssid=args.bssid,
        host_ip=host_ip,
        broadcast_ip=broadcast_ip,
        use_broadcast=True,
        use_multicast=not args.no_multicast
    )

    start_time = time.time()
    broadcaster.start(timeout_sec=args.timeout)

    try:
        while time.time() - start_time < args.timeout:
            if found_devices:
                # Wait a brief moment to allow any extra device packets, then break
                time.sleep(2.0)
                break
            elapsed = int(time.time() - start_time)
            remaining = args.timeout - elapsed
            print(f"\r[*] Transmitting... Elapsed: {elapsed}s | Remaining: {remaining}s", end="", flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[!] User aborted.")
    finally:
        broadcaster.stop()
        listener.stop()

    print("\n" + "=" * 60)
    if found_devices:
        print(f"[✓] Configuration Successful! Found {len(found_devices)} device(s):")
        for idx, dev in enumerate(found_devices, 1):
            ip = dev.get("ip")
            mac = dev.get("bssid")
            print(f"    {idx}. IP: {ip:<16} MAC: {mac}")

            if args.probe:
                print(f"[*] Probing {ip} for temperature & humidity sensor...")
                reading = logger_probe.probe_device_http(ip, timeout=3.0)
                if reading and (reading.temperature_c is not None or reading.humidity_pct is not None):
                    print(f"    -> Temperature: {reading.temperature_c} °C ({reading.temperature_f} °F)")
                    print(f"    -> Humidity:    {reading.humidity_pct} % RH")
                    print(f"    -> Device Name: {reading.device_name}")
                else:
                    print("    -> Device connected to network (HTTP sensor API not answering on standard ports).")
    else:
        print("[!] No device acknowledgment received within timeout.")
        print("    Tips:")
        print("    1. Ensure the ESP device is in SmartConfig / Setup mode.")
        print("    2. Verify Wi-Fi network operates on 2.4 GHz (ESP chips do not support 5 GHz).")
        print("    3. Check Windows Firewall to ensure UDP broadcast is allowed.")
    print("=" * 60)


if __name__ == "__main__":
    main()
