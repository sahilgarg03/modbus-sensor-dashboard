"""
Automated Test Suite for ESP-Touch Protocol Engine & Logger Utilities
"""

import socket
import threading
import time
import unittest

import esptouch_protocol
import network_utils
import logger_probe


class TestEspTouchCRC(unittest.TestCase):
    def test_crc_known_vector(self):
        # Known CRC-8/MAXIM vector for ASCII "123456789" is 0xA1
        crc = esptouch_protocol.EspTouchCRC.calc(b"123456789")
        self.assertEqual(crc, 0xA1, f"Expected 0xA1, got {hex(crc)}")

    def test_crc_empty(self):
        crc = esptouch_protocol.EspTouchCRC.calc(b"")
        self.assertEqual(crc, 0)

    def test_crc_single_byte(self):
        crc = esptouch_protocol.EspTouchCRC.calc(b"\x00")
        self.assertEqual(crc, 0)


class TestGuideAndDataCode(unittest.TestCase):
    def test_guide_code_lengths(self):
        lengths = esptouch_protocol.GuideCode.get_lengths()
        self.assertEqual(lengths, [515, 514, 513, 512])

    def test_datacode_lengths(self):
        dc = esptouch_protocol.DataCode(data_byte=0x41, seq_index=0)
        lengths = dc.get_lengths()
        self.assertEqual(len(lengths), 3)
        # Verify all lengths are valid positive integers
        for l in lengths:
            self.assertGreater(l, 40)
            self.assertLess(l, 600)

    def test_datacode_seq_limit(self):
        with self.assertRaises(ValueError):
            esptouch_protocol.DataCode(data_byte=0x10, seq_index=128)


class TestDatumCode(unittest.TestCase):
    def test_datum_generation(self):
        datum = esptouch_protocol.DatumCode(ssid="TestWiFi", password="password123", host_ip="192.168.1.100")
        codes = datum.get_data_codes()
        self.assertGreater(len(codes), 5)
        # Check that codes contain valid DataCodes
        for c in codes:
            self.assertIsInstance(c, esptouch_protocol.DataCode)
            self.assertEqual(len(c.get_lengths()), 3)

    def test_datum_with_bssid(self):
        datum = esptouch_protocol.DatumCode(ssid="TestWiFi", password="password123",
                                           bssid="AA:BB:CC:DD:EE:FF", host_ip="192.168.1.100")
        codes = datum.get_data_codes()
        self.assertGreater(len(codes), 5)


class TestEsptouchListenerSimulation(unittest.TestCase):
    def test_simulated_esp_response(self):
        discovered = []

        def on_device(dev):
            discovered.append(dev)

        listener = esptouch_protocol.EsptouchListener(on_device_found=on_device, host_ip="127.0.0.1")
        listener.start()
        time.sleep(0.1)

        # Simulate ESP device sending 11-byte acknowledgment packet to 127.0.0.1:18266
        # Packet format: 1 byte code (0x01) + 6 bytes MAC (11:22:33:44:55:66) + 4 bytes IP (192.168.1.88)
        mock_mac = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66])
        mock_ip = socket.inet_aton("192.168.1.88")
        packet = bytes([0x01]) + mock_mac + mock_ip

        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(packet, ("127.0.0.1", 18266))
        s.close()

        # Wait for listener to process
        time.sleep(0.3)
        listener.stop()

        self.assertGreaterEqual(len(discovered), 1, "Listener should have detected simulated device packet")
        dev = discovered[0]
        self.assertEqual(dev["ip"], "192.168.1.88")
        self.assertEqual(dev["bssid"], "11:22:33:44:55:66")


class TestLoggerProbe(unittest.TestCase):
    def test_json_payload_parsing(self):
        payload = '{"temperature": 23.8, "humidity": 55.4, "device": "DHT22-Logger", "uptime": 3600}'
        reading = logger_probe.parse_sensor_payload(payload, "http://192.168.1.88/data")
        self.assertEqual(reading.temperature_c, 23.8)
        self.assertEqual(reading.humidity_pct, 55.4)
        self.assertEqual(reading.device_name, "DHT22-Logger")
        self.assertAlmostEqual(reading.temperature_f, 74.8, places=1)

    def test_html_payload_parsing(self):
        payload = "<html><body><h1>ESP Sensor</h1><p>Temperature: 25.1 C</p><p>Humidity: 60.0 %</p></body></html>"
        reading = logger_probe.parse_sensor_payload(payload, "http://192.168.1.88/")
        self.assertEqual(reading.temperature_c, 25.1)
        self.assertEqual(reading.humidity_pct, 60.0)


if __name__ == "__main__":
    unittest.main()
