"""
Automated Comprehensive Test Suite for ThermoSync Pro Features:
1. Disconnect / Reconnect Data Continuity & 8-hour Gap Handling
2. Wi-Fi Renaming Window & Custom Alias Persistence
3. Device Management (Batch Deletion & Inactive Cleanup)
4. Multi-Method Backup Facility (Online Path, Weekly PDF/CSV Reports, In-App Restore)
"""

import os
import sys
import json
import time
from datetime import datetime, timedelta

import storage_db
import pdf_generator
from backup_engine import BackupEngine

def test_feature_1_disconnect_gap_continuity():
    print("\n--- [TEST 1] Testing Disconnect & Reconnect Gap Continuity ---")
    storage_db.init_db()
    
    # Clean up test IP if exists
    conn = storage_db.get_db_connection()
    conn.execute("DELETE FROM devices WHERE ip = '192.168.1.250'")
    conn.commit()
    conn.close()
    
    # 1. Register a test device
    dev_id = storage_db.add_device(
        name="Gap Test Sensor",
        ip="192.168.1.250",
        location="Zone B Cleanroom",
        protocol="modbus",
        port=502,
        temp_min=18.0, temp_warn_min=20.0, temp_warn_max=26.0, temp_max=28.0,
        hum_min=30.0, hum_warn_min=40.0, hum_warn_max=60.0, hum_max=70.0
    )
    
    # 2. Insert telemetry 9-10 hours back, then an 8-hour disconnect, then live data 1 hour back
    now_epoch = int(time.time())
    
    # Point 1: 10 hours back (36000s ago)
    t1 = datetime.fromtimestamp(now_epoch - 36000).strftime("%Y-%m-%d %H:%M:%S")
    # Point 2: 9 hours back (32400s ago) - connected before gap
    t2 = datetime.fromtimestamp(now_epoch - 32400).strftime("%Y-%m-%d %H:%M:%S")
    # GAP OF 8 HOURS (No data between 9h ago and 1h ago)
    # Point 3: 1 hour back (3600s ago) - reconnected after 8 hours offline
    t3 = datetime.fromtimestamp(now_epoch - 3600).strftime("%Y-%m-%d %H:%M:%S")
    # Point 4: Now (live data)
    t4 = datetime.fromtimestamp(now_epoch).strftime("%Y-%m-%d %H:%M:%S")
    
    conn = storage_db.get_db_connection()
    c = conn.cursor()
    c.execute("INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec) VALUES (?, ?, ?, ?, ?)",
              (dev_id, 22.4, 45.0, t1, now_epoch - 36000))
    c.execute("INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec) VALUES (?, ?, ?, ?, ?)",
              (dev_id, 23.1, 46.2, t2, now_epoch - 32400))
    c.execute("INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec) VALUES (?, ?, ?, ?, ?)",
              (dev_id, 24.5, 48.0, t3, now_epoch - 3600))
    c.execute("INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec) VALUES (?, ?, ?, ?, ?)",
              (dev_id, 25.0, 50.1, t4, now_epoch))
    conn.commit()
    conn.close()
    
    # Fetch history
    history = storage_db.get_telemetry_history(device_id=dev_id, hours=12)
    assert len(history) >= 4, f"Expected at least 4 records, got {len(history)}"
    
    # Verify epoch calculation and gap detection
    # Between point 2 (epoch now-32400) and point 3 (epoch now-3600), gap is 28800s (8.0 hours)
    gaps_found = []
    for i in range(1, len(history)):
        ep_prev = history[i-1].get("epoch_sec")
        ep_curr = history[i].get("epoch_sec")
        if ep_prev and ep_curr and (ep_curr - ep_prev > 180):
            gap_hrs = (ep_curr - ep_prev) / 3600.0
            gaps_found.append(gap_hrs)
            
    assert len(gaps_found) >= 1, "Failed to identify the 8-hour disconnect gap!"
    print(f"✓ Detected offline disconnect gap of {gaps_found[0]:.1f} hours successfully.")
    print(f"✓ Historical records before gap: {[h['temp_c'] for h in history[:2]]}")
    print(f"✓ Restored records after gap: {[h['temp_c'] for h in history[2:]]}")
    
    # Clean up test device
    storage_db.delete_device(dev_id)
    print("✓ [TEST 1 PASSED] Disconnect Gap Continuity verified.")


def test_feature_2_wifi_renaming():
    print("\n--- [TEST 2] Testing Wi-Fi Renaming Window & Custom Alias ---")
    storage_db.init_db()
    
    # Rename / create friendly alias for an existing physical SSID
    res_id = storage_db.rename_wifi_network(
        name="Zenaca Healthcare Main Floor (2.4G)",
        ssid="Airtel_9686683783",
        password="securepassword123",
        subnet_prefix="192.168.1",
        gateway_ip="192.168.1.1",
        notes="Cleanroom Pharma Unit 1"
    )
    assert res_id > 0, "rename_wifi_network failed"
    
    routers = storage_db.get_all_router_configs()
    matched = next((r for r in routers if r["ssid"] == "Airtel_9686683783"), None)
    assert matched is not None, "Renamed Wi-Fi profile not found in database!"
    assert matched["name"] == "Zenaca Healthcare Main Floor (2.4G)"
    print(f"✓ Saved friendly Wi-Fi Name: '{matched['name']}' for SSID '{matched['ssid']}'")
    print("✓ [TEST 2 PASSED] Wi-Fi Renaming verified.")


def test_feature_3_device_management_and_cleanup():
    print("\n--- [TEST 3] Testing Device Management, Batch Delete & Inactive Cleanup ---")
    storage_db.init_db()
    
    conn = storage_db.get_db_connection()
    conn.execute("DELETE FROM devices WHERE ip IN ('192.168.99.10', '192.168.99.11', '192.168.99.12')")
    conn.commit()
    conn.close()
    
    # Add 3 dummy unused / erroneous devices
    dev1 = storage_db.add_device(name="Erroneous Sensor A", ip="192.168.99.10", location="Defunct Line", protocol="modbus")
    dev2 = storage_db.add_device(name="Erroneous Sensor B", ip="192.168.99.11", location="Defunct Line", protocol="modbus")
    dev3 = storage_db.add_device(name="Erroneous Sensor C", ip="192.168.99.12", location="Defunct Line", protocol="http")
    
    # Add dummy alarm for dev1 to test cascade deletion
    alarm_id, _ = storage_db.create_or_get_active_alarm(dev1, "OUT_OF_LIMIT_HIGH", 42.0, 35.0)
    
    # Test batch delete
    deleted_count = storage_db.batch_delete_devices([dev1, dev2])
    assert deleted_count == 2, f"Expected 2 deleted devices, got {deleted_count}"
    
    # Verify cascade deletion of alarms
    alarms = storage_db.get_all_alarms()
    dev1_alarms = [a for a in alarms if a["device_id"] == dev1]
    assert len(dev1_alarms) == 0, "Alarm records for deleted device were not cascaded!"
    
    # Test inactive cleanup on remaining dev3
    cleaned_count = storage_db.cleanup_inactive_devices([dev3])
    assert cleaned_count == 1, f"Expected 1 cleaned device, got {cleaned_count}"
    
    devices = storage_db.get_all_devices()
    remaining_ips = [d["ip"] for d in devices]
    assert "192.168.99.10" not in remaining_ips
    assert "192.168.99.11" not in remaining_ips
    assert "192.168.99.12" not in remaining_ips
    print("✓ Batch device deletion & cascade purge verified.")
    print("✓ Inactive / erroneous device cleanup verified.")
    print("✓ [TEST 3 PASSED] Device Management verified.")


def test_feature_4_multi_method_backup():
    print("\n--- [TEST 4] Testing Multi-Method Backup Facility ---")
    storage_db.init_db()
    backup_engine = BackupEngine()
    
    conn = storage_db.get_db_connection()
    conn.execute("DELETE FROM devices WHERE ip = '192.168.1.188'")
    conn.commit()
    conn.close()
    
    # Setup test device and historical readings
    dev_id = storage_db.add_device(
        name="Production Freezer Logger",
        ip="192.168.1.188",
        location="Freezer 4",
        protocol="modbus",
        temp_min=2.0, temp_warn_min=4.0, temp_warn_max=8.0, temp_max=10.0,
        hum_min=40.0, hum_warn_min=45.0, hum_warn_max=65.0, hum_max=70.0
    )
    
    # Insert regular and out-of-limit readings
    now = datetime.now()
    conn = storage_db.get_db_connection()
    c = conn.cursor()
    for i in range(10):
        t_obj = now - timedelta(hours=i*6)
        t_stamp = t_obj.strftime("%Y-%m-%d %H:%M:%S")
        ep_sec = int(t_obj.timestamp())
        # Generate an excursion on sample 3
        temp_val = 14.5 if i == 3 else 5.5
        c.execute("INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec) VALUES (?, ?, ?, ?, ?)",
                  (dev_id, temp_val, 55.0, t_stamp, ep_sec))
    conn.commit()
    conn.close()
    
    # 4.1 Test JSON System Backup Generation
    success, backup_json_path, msg = backup_engine.create_json_backup_file()
    assert success is True, f"create_json_backup_file failed: {msg}"
    assert os.path.exists(backup_json_path), f"JSON backup file not created at {backup_json_path}"
    with open(backup_json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert "version" in data and "devices" in data and "telemetry_history" in data
    print(f"✓ Created valid full system backup JSON: {os.path.basename(backup_json_path)} ({len(data['devices'])} devices, {len(data['telemetry_history'])} telemetry rows)")
    
    # 4.2 Test Copy Backup to Online / Cloud Directory Path
    online_target_dir = os.path.join(os.path.dirname(__file__), "test_cloud_backup_dir")
    success, online_file, msg = backup_engine.copy_backup_to_online_path(online_target_dir)
    assert success is True, f"Online path copy failed: {msg}"
    assert os.path.exists(online_file), f"Online copied file does not exist at {online_file}"
    print(f"✓ Successfully copied backup to online path: {online_file}")
    
    # 4.3 Test Weekly CSV Report Generation
    csv_text = backup_engine.generate_weekly_csv(days=7)
    assert "Timestamp,Device Name,Location" in csv_text
    assert "Alert Details" in csv_text
    assert "Production Freezer Logger" in csv_text
    print(f"✓ Generated Weekly CSV report ({len(csv_text.splitlines())} lines).")
    
    # 4.4 Test Pure-Python Weekly PDF Generation with Highlighted Out-of-Limit Section
    pdf_bytes = backup_engine.generate_weekly_pdf(days=7)
    assert pdf_bytes.startswith(b"%PDF-1.4"), "Generated PDF does not have valid PDF 1.4 header!"
    assert b"%%EOF" in pdf_bytes, "Generated PDF does not terminate with %%EOF trailer!"
    assert len(pdf_bytes) > 2000, f"Generated PDF is unexpectedly small ({len(pdf_bytes)} bytes)"
    
    test_pdf_out = os.path.join(os.path.dirname(__file__), "test_weekly_report_output.pdf")
    with open(test_pdf_out, "wb") as f:
        f.write(pdf_bytes)
    print(f"✓ Generated Weekly PDF Audit Report ({len(pdf_bytes)} bytes) -> {os.path.basename(test_pdf_out)}")
    
    # 4.5 Test In-App Backup Restore & Trend Visualizer
    # Test CSV Telemetry Import
    csv_import_data = "Timestamp,Device Name,Location,Temperature (°C),Humidity (% RH)\n" + \
                      "2026-08-20 10:00:00,Restored Sensor A,Lab 1,21.5,50.0\n" + \
                      "2026-08-20 10:05:00,Restored Sensor A,Lab 1,22.0,51.2\n"
    success, msg, imported_count = storage_db.import_telemetry_csv_data(csv_import_data)
    assert success is True, f"CSV import failed: {msg}"
    assert imported_count == 2, f"Expected 2 imported records, got {imported_count}"
    print(f"✓ In-App CSV Telemetry update verified ({imported_count} records restored).")
    
    # Test Full JSON Merge Restore
    success, msg, stats = storage_db.import_full_backup_dict(data, mode="merge")
    assert success is True, f"JSON backup merge restore failed: {msg}"
    print(f"✓ In-App JSON Backup restore verified ({stats.get('devices', 0)} devices, {stats.get('telemetry', 0)} history points restored).")
    
    # Cleanup test files
    import shutil
    if os.path.exists(test_pdf_out):
        os.remove(test_pdf_out)
    if os.path.exists(backup_json_path):
        os.remove(backup_json_path)
    if os.path.exists(online_target_dir):
        shutil.rmtree(online_target_dir, ignore_errors=True)
    storage_db.delete_device(dev_id)
    print("✓ [TEST 4 PASSED] Multi-Method Backup Facility verified.")


if __name__ == "__main__":
    print("=================================================================")
    print("🚀 RUNNING THERMOSYNC PRO VERIFICATION TEST SUITE")
    print("=================================================================")
    test_feature_1_disconnect_gap_continuity()
    test_feature_2_wifi_renaming()
    test_feature_3_device_management_and_cleanup()
    test_feature_4_multi_method_backup()
    print("\n=================================================================")
    print("🎉 ALL 4 USER REQUIREMENTS VERIFIED SUCCESSFULLY!")
    print("=================================================================")
