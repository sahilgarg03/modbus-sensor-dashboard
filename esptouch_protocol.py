"""
ESP-Touch (SmartConfig) Protocol Engine
Supports ESP-Touch v1 & v2 for ESP8266 and ESP32 Wi-Fi Provisioning.

Reverse-engineered and compatible with Espressif Esptouch standard.
"""

import socket
import struct
import threading
import time
from typing import Callable, List, Optional, Tuple, Dict, Any


class EspTouchCRC:
    """
    Implements CRC-8/MAXIM (Dallas 1-Wire CRC) used by ESP-Touch.
    Polynomial: 0x31 (reflected: 0x8C).
    """
    CRC_POLYNOM = 0x8C
    _table = None

    def __init__(self, init: int = 0):
        if EspTouchCRC._table is None:
            table = [0] * 256
            for i in range(256):
                crc = i
                for _ in range(8):
                    if crc & 1:
                        crc = (crc >> 1) ^ EspTouchCRC.CRC_POLYNOM
                    else:
                        crc >>= 1
                table[i] = crc
            EspTouchCRC._table = table
        self.value = init & 0xFF

    def update(self, data: bytes) -> int:
        for b in data:
            b_val = b if isinstance(b, int) else ord(b)
            d = (b_val ^ self.value) & 0xFF
            self.value = EspTouchCRC._table[d]
        return self.value & 0xFF

    @staticmethod
    def calc(data: bytes) -> int:
        c = EspTouchCRC()
        return c.update(data)


class DataCode:
    """
    Represents a single data byte encoded as 3 UDP packets of specific lengths.
    Format per byte at sequenceHeader:
      Packet 1 length = ((crc_high << 4) | data_high) + 40
      Packet 2 length = 0x100 + sequenceHeader + 40
      Packet 3 length = ((crc_low << 4) | data_low) + 40
    """
    def __init__(self, data_byte: int, seq_index: int):
        if seq_index > 127:
            raise ValueError(f"Sequence index must be <= 127, got {seq_index}")
        
        self.data_byte = data_byte & 0xFF
        self.seq_index = seq_index

        data_high = (self.data_byte >> 4) & 0x0F
        data_low = self.data_byte & 0x0F

        crc = EspTouchCRC.calc(bytes([self.data_byte, self.seq_index]))
        crc_high = (crc >> 4) & 0x0F
        crc_low = crc & 0x0F

        # Packet length values
        self.u16_lengths = [
            (((crc_high & 0x0F) << 4) | (data_high & 0x0F)) + 40,
            0x100 + self.seq_index + 40,
            (((crc_low & 0x0F) << 4) | (data_low & 0x0F)) + 40
        ]

    def get_lengths(self) -> List[int]:
        return self.u16_lengths


class GuideCode:
    """
    Guide code / preamble packets to synchronize the ESP sniffer.
    Lengths: 515, 514, 513, 512 (0x203, 0x202, 0x201, 0x200).
    """
    GUIDE_LENGTHS = [515, 514, 513, 512]

    @staticmethod
    def get_lengths() -> List[int]:
        return GuideCode.GUIDE_LENGTHS


class DatumCode:
    """
    Constructs the complete sequence of data codes for SSID, Password, BSSID, and Host IP.
    """
    EXTRA_HEAD_LEN = 5
    EXTRA_LEN = 40

    def __init__(self, ssid: str, password: str, bssid: Optional[str] = None, host_ip: Optional[str] = None):
        self.ssid_bytes = ssid.encode("utf-8")
        self.password_bytes = password.encode("utf-8") if password else b""
        
        # BSSID (MAC)
        if bssid and bssid != "00:00:00:00:00:00":
            clean_bssid = bssid.replace(":", "").replace("-", "")
            self.bssid_bytes = bytes.fromhex(clean_bssid) if len(clean_bssid) == 12 else bytes([0]*6)
            self.is_bssid_included = True
        else:
            self.bssid_bytes = bytes([0] * 6)
            self.is_bssid_included = False

        # Host IP (4 bytes)
        if host_ip:
            try:
                self.ip_bytes = socket.inet_aton(host_ip)
            except Exception:
                self.ip_bytes = bytes([192, 168, 1, 1])
        else:
            self.ip_bytes = bytes([0, 0, 0, 0])

        self.data_codes: List[DataCode] = []
        self._build()

    def _build(self):
        total_len = self.EXTRA_HEAD_LEN + len(self.password_bytes) + self.ip_bytes.__len__() + len(self.ssid_bytes)
        if self.is_bssid_included:
            total_len += len(self.bssid_bytes)

        pwd_len = len(self.password_bytes)
        ssid_crc = EspTouchCRC.calc(self.ssid_bytes)
        bssid_crc = EspTouchCRC.calc(self.bssid_bytes)

        # Compute XOR checksum of all data elements
        xor_sum = total_len ^ pwd_len ^ ssid_crc ^ bssid_crc
        for b in self.ip_bytes:
            xor_sum ^= b
        for b in self.password_bytes:
            xor_sum ^= b
        for b in self.ssid_bytes:
            xor_sum ^= b
        if self.is_bssid_included:
            for b in self.bssid_bytes:
                xor_sum ^= b

        # Construct raw datum byte list
        # Header (indices 0..4)
        raw_datum: List[Tuple[int, int]] = []
        raw_datum.append((total_len, 0))
        raw_datum.append((pwd_len, 1))
        raw_datum.append((ssid_crc, 2))
        raw_datum.append((bssid_crc, 3))
        raw_datum.append((xor_sum, 4))

        seq_idx = 5

        # If BSSID is included, interleave BSSID bytes every 4th index
        bssid_idx = 0

        # Append IP bytes (4 bytes)
        for b in self.ip_bytes:
            if self.is_bssid_included and bssid_idx < len(self.bssid_bytes) and (seq_idx % 4 == 1):
                raw_datum.append((self.bssid_bytes[bssid_idx], seq_idx))
                bssid_idx += 1
                seq_idx += 1
            raw_datum.append((b, seq_idx))
            seq_idx += 1

        # Append Password bytes
        for b in self.password_bytes:
            if self.is_bssid_included and bssid_idx < len(self.bssid_bytes) and (seq_idx % 4 == 1):
                raw_datum.append((self.bssid_bytes[bssid_idx], seq_idx))
                bssid_idx += 1
                seq_idx += 1
            raw_datum.append((b, seq_idx))
            seq_idx += 1

        # Append SSID bytes
        for b in self.ssid_bytes:
            if self.is_bssid_included and bssid_idx < len(self.bssid_bytes) and (seq_idx % 4 == 1):
                raw_datum.append((self.bssid_bytes[bssid_idx], seq_idx))
                bssid_idx += 1
                seq_idx += 1
            raw_datum.append((b, seq_idx))
            seq_idx += 1

        # Any remaining BSSID bytes
        while self.is_bssid_included and bssid_idx < len(self.bssid_bytes):
            raw_datum.append((self.bssid_bytes[bssid_idx], seq_idx))
            bssid_idx += 1
            seq_idx += 1

        # Convert to DataCode objects
        self.data_codes = [DataCode(b_val, s_idx) for (b_val, s_idx) in raw_datum]

    def get_data_codes(self) -> List[DataCode]:
        return self.data_codes


class EsptouchBroadcaster:
    """
    Transmits ESP-Touch UDP broadcast / multicast packets.
    """
    TARGET_PORT = 7001

    def __init__(self, ssid: str, password: str, bssid: Optional[str] = None,
                 host_ip: Optional[str] = None, broadcast_ip: str = "255.255.255.255",
                 use_broadcast: bool = True, use_multicast: bool = True):
        self.ssid = ssid
        self.password = password
        self.bssid = bssid
        self.host_ip = host_ip
        self.broadcast_ip = broadcast_ip
        self.use_broadcast = use_broadcast
        self.use_multicast = use_multicast
        
        self.is_running = False
        self.packets_sent = 0
        self._thread: Optional[threading.Thread] = None
        self._sock: Optional[socket.socket] = None
        
        self.datum = DatumCode(ssid, password, bssid, host_ip)
        self.guide_lengths = GuideCode.get_lengths()
        
        # Precompute all packet length sequences
        self.packet_lengths: List[int] = []
        # Prepend guide code (repeated 4 times per standard)
        for _ in range(4):
            self.packet_lengths.extend(self.guide_lengths)
        # Add data code packet lengths
        for dc in self.datum.get_data_codes():
            self.packet_lengths.extend(dc.get_lengths())

        # Dummy buffer allocated for sending
        self._max_packet_len = max(self.packet_lengths) + 16
        self._buffer = b"1" * self._max_packet_len

    def _get_target_addresses(self, step: int) -> List[Tuple[str, int]]:
        addrs = []
        if self.use_broadcast:
            addrs.append((self.broadcast_ip, self.TARGET_PORT))
            if self.broadcast_ip != "255.255.255.255":
                addrs.append(("255.255.255.255", self.TARGET_PORT))
        if self.use_multicast:
            mc_idx = (step % 100) + 1
            addrs.append((f"234.{mc_idx}.{mc_idx}.{mc_idx}", self.TARGET_PORT))
        return addrs

    def _run_loop(self, timeout_sec: int, on_progress: Optional[Callable[[int, int], None]]):
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if self.host_ip:
                try:
                    self._sock.bind((self.host_ip, 0))
                except Exception:
                    pass
        except Exception as e:
            print(f"[EsptouchBroadcaster] Error creating socket: {e}")
            return

        start_time = time.time()
        step = 0
        total_packets_in_round = len(self.packet_lengths)
        
        while self.is_running:
            if timeout_sec > 0 and (time.time() - start_time) > timeout_sec:
                break

            for p_idx, p_len in enumerate(self.packet_lengths):
                if not self.is_running:
                    break
                
                payload = self._buffer[:p_len]
                targets = self._get_target_addresses(step)
                
                for target in targets:
                    try:
                        self._sock.sendto(payload, target)
                        self.packets_sent += 1
                    except Exception:
                        pass

                step += 1
                if on_progress and p_idx % 10 == 0:
                    on_progress(p_idx, total_packets_in_round)
                
                # 8ms - 10ms interval per packet (Espressif standard)
                time.sleep(0.008)

            # Short pause between full datum cycles
            time.sleep(0.05)

        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def start(self, timeout_sec: int = 120, on_progress: Optional[Callable[[int, int], None]] = None):
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._run_loop, args=(timeout_sec, on_progress), daemon=True)
        self._thread.start()

    def stop(self):
        self.is_running = False
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)


class EsptouchListener:
    """
    Listens on UDP ports 18266 and 7001 for ESP device acknowledgment packets.
    When provisioned, the ESP device sends a packet containing its MAC and assigned IP.
    """
    PORTS = [18266, 7001]

    def __init__(self, on_device_found: Callable[[Dict[str, Any]], None], host_ip: Optional[str] = None):
        self.on_device_found = on_device_found
        self.host_ip = host_ip
        self.is_running = False
        self._sockets: List[socket.socket] = []
        self._threads: List[threading.Thread] = []
        self.discovered_devices: List[Dict[str, Any]] = []

    def _listen_port(self, port: int):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(1.0)
            bind_addr = self.host_ip if self.host_ip else "0.0.0.0"
            sock.bind((bind_addr, port))
            self._sockets.append(sock)
        except Exception as e:
            print(f"[EsptouchListener] Could not bind to port {port}: {e}")
            if sock:
                try: sock.close()
                except Exception: pass
            return

        while self.is_running:
            try:
                data, addr = sock.recvfrom(512)
                if not data:
                    continue
                
                device_info = self._parse_response(data, addr)
                if device_info:
                    # Check for duplicate
                    mac = device_info.get("bssid", "")
                    ip = device_info.get("ip", "")
                    if not any(d.get("bssid") == mac and d.get("ip") == ip for d in self.discovered_devices):
                        self.discovered_devices.append(device_info)
                        self.on_device_found(device_info)
            except socket.timeout:
                continue
            except Exception:
                if not self.is_running:
                    break
                time.sleep(0.1)

        if sock:
            try: sock.close()
            except Exception: pass

    def _parse_response(self, data: bytes, addr: Tuple[str, int]) -> Optional[Dict[str, Any]]:
        """
        Parses acknowledgment response from ESP device.
        Standard format: 11 bytes (1 byte code, 6 bytes MAC, 4 bytes IP) or 10 bytes (6 bytes MAC, 4 bytes IP).
        """
        sender_ip, sender_port = addr
        data_len = len(data)
        
        bssid = "Unknown"
        device_ip = sender_ip

        if data_len >= 11:
            mac_bytes = data[1:7]
            bssid = ":".join(f"{b:02X}" for b in mac_bytes)
            try:
                device_ip = socket.inet_ntoa(data[7:11])
            except Exception:
                device_ip = sender_ip
        elif data_len == 10:
            mac_bytes = data[0:6]
            bssid = ":".join(f"{b:02X}" for b in mac_bytes)
            try:
                device_ip = socket.inet_ntoa(data[6:10])
            except Exception:
                device_ip = sender_ip
        else:
            # Short packet or custom logger beacon
            bssid = f"ESP_{sender_ip.replace('.', '_')[-6:]}"
            device_ip = sender_ip

        return {
            "ip": device_ip,
            "bssid": bssid,
            "sender_ip": sender_ip,
            "sender_port": sender_port,
            "raw_len": data_len,
            "timestamp": time.time(),
            "time_str": time.strftime("%H:%M:%S")
        }

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self.discovered_devices.clear()
        for port in self.PORTS:
            t = threading.Thread(target=self._listen_port, args=(port,), daemon=True)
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
