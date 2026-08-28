"""
Database & Persistence Layer for Multi-Device IoT Monitoring System
Supports SQLite storage for up to 100+ devices, per-device thresholds,
time-series telemetry history, alarm incident tracking with 2-level escalation,
SMTP settings, and appearance preferences.
"""

import os
import sqlite3
import time
from typing import Dict, Any, List, Optional, Tuple

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "iot_system.db")


def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initializes the database schema if not already present and seeds defaults."""
    conn = get_db_connection()
    c = conn.cursor()

    # 1. Devices table (supports up to 100+ devices)
    c.execute("""
    CREATE TABLE IF NOT EXISTS devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        ip TEXT NOT NULL UNIQUE,
        location TEXT DEFAULT 'Main Area',
        protocol TEXT DEFAULT 'modbus', -- 'modbus' or 'http'
        port INTEGER DEFAULT 502,
        unit_id INTEGER DEFAULT 1,
        is_active INTEGER DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """)

    # 2. Per-Device Thresholds & Alarm Limits
    c.execute("""
    CREATE TABLE IF NOT EXISTS device_thresholds (
        device_id INTEGER PRIMARY KEY,
        temp_min REAL DEFAULT 15.0,
        temp_warn_min REAL DEFAULT 18.0,
        temp_warn_max REAL DEFAULT 30.0,
        temp_max REAL DEFAULT 35.0,
        hum_min REAL DEFAULT 20.0,
        hum_warn_min REAL DEFAULT 35.0,
        hum_warn_max REAL DEFAULT 65.0,
        hum_max REAL DEFAULT 75.0,
        alarm_enabled INTEGER DEFAULT 1,
        FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
    )
    """)

    # Migration check: Ensure warning columns exist in device_thresholds
    c.execute("PRAGMA table_info(device_thresholds)")
    existing_cols = [col[1] for col in c.fetchall()]
    if "temp_warn_min" not in existing_cols:
        try:
            c.execute("ALTER TABLE device_thresholds ADD COLUMN temp_warn_min REAL DEFAULT 18.0")
        except Exception:
            pass
    if "temp_warn_max" not in existing_cols:
        try:
            c.execute("ALTER TABLE device_thresholds ADD COLUMN temp_warn_max REAL DEFAULT 30.0")
        except Exception:
            pass
    if "hum_warn_min" not in existing_cols:
        try:
            c.execute("ALTER TABLE device_thresholds ADD COLUMN hum_warn_min REAL DEFAULT 35.0")
        except Exception:
            pass
    if "hum_warn_max" not in existing_cols:
        try:
            c.execute("ALTER TABLE device_thresholds ADD COLUMN hum_warn_max REAL DEFAULT 65.0")
        except Exception:
            pass

    # Ensure existing rows have distinct warning thresholds inside critical limits
    c.execute("""
    UPDATE device_thresholds
    SET temp_warn_min = temp_min + 2.0
    WHERE temp_warn_min <= temp_min AND (temp_max - temp_min) >= 4.0
    """)
    c.execute("""
    UPDATE device_thresholds
    SET temp_warn_max = temp_max - 2.0
    WHERE temp_warn_max >= temp_max AND (temp_max - temp_min) >= 4.0
    """)
    c.execute("""
    UPDATE device_thresholds
    SET hum_warn_min = hum_min + 5.0
    WHERE hum_warn_min <= hum_min AND (hum_max - hum_min) >= 10.0
    """)
    c.execute("""
    UPDATE device_thresholds
    SET hum_warn_max = hum_max - 5.0
    WHERE hum_warn_max >= hum_max AND (hum_max - hum_min) >= 10.0
    """)

    # 3. Telemetry History (Time-series log for charts and CSV export)
    c.execute("""
    CREATE TABLE IF NOT EXISTS telemetry_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id INTEGER NOT NULL,
        temp_c REAL,
        hum_pct REAL,
        timestamp TEXT NOT NULL,
        epoch_sec INTEGER NOT NULL,
        FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
    )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_device_time ON telemetry_history(device_id, epoch_sec)")

    # 4. Alarm Incident Tracking & 2-Level Escalation History
    c.execute("""
    CREATE TABLE IF NOT EXISTS alarms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id INTEGER NOT NULL,
        alarm_type TEXT NOT NULL, -- 'TEMP_HIGH', 'TEMP_LOW', 'TEMP_WARN_HIGH', 'TEMP_WARN_LOW', etc.
        breach_value REAL,
        threshold_value REAL,
        stage TEXT DEFAULT 'LEVEL1', -- 'LEVEL1', 'LEVEL2', 'ACKNOWLEDGED', 'RESOLVED'
        level1_sent_at TEXT,
        level2_sent_at TEXT,
        acknowledged_at TEXT,
        resolved_at TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
    )
    """)

    # 5. SMTP & 2-Level Escalation Settings
    c.execute("""
    CREATE TABLE IF NOT EXISTS alarm_settings (
        id INTEGER PRIMARY KEY,
        smtp_server TEXT DEFAULT 'smtp.gmail.com',
        smtp_port INTEGER DEFAULT 587,
        smtp_user TEXT DEFAULT '',
        smtp_password TEXT DEFAULT '',
        smtp_use_tls INTEGER DEFAULT 1,
        sender_email TEXT DEFAULT '',
        level1_emails TEXT DEFAULT '', -- Comma-separated operator emails
        level2_emails TEXT DEFAULT '', -- Comma-separated supervisor emails
        escalation_delay_minutes INTEGER DEFAULT 5, -- Delay before Level 2 escalation
        is_enabled INTEGER DEFAULT 1
    )
    """)

    # 6. Global Appearance & System Preferences
    c.execute("""
    CREATE TABLE IF NOT EXISTS app_settings (
        id INTEGER PRIMARY KEY,
        theme TEXT DEFAULT 'cyberpunk', -- 'cyberpunk', 'slate', 'light', 'daylight'
        daylight_mode INTEGER DEFAULT 0,
        temp_unit TEXT DEFAULT 'C', -- 'C' or 'F'
        poll_interval_sec INTEGER DEFAULT 1,
        org_name TEXT DEFAULT 'Zenaca',
        org_subtitle TEXT DEFAULT 'AW5145W Smart Monitor',
        org_logo_data TEXT DEFAULT '',
        record_interval_val REAL DEFAULT 5.0,
        record_interval_unit TEXT DEFAULT 'seconds',
        record_interval_sec REAL DEFAULT 5.0
    )
    """)

    # Migration check for app_settings branding and record interval columns
    c.execute("PRAGMA table_info(app_settings)")
    app_cols = [col[1] for col in c.fetchall()]
    if "org_name" not in app_cols:
        try:
            c.execute("ALTER TABLE app_settings ADD COLUMN org_name TEXT DEFAULT 'BRASSWORK IoT'")
        except Exception:
            pass
    if "org_subtitle" not in app_cols:
        try:
            c.execute("ALTER TABLE app_settings ADD COLUMN org_subtitle TEXT DEFAULT 'Enterprise Telemetry & Monitoring'")
        except Exception:
            pass
    if "org_logo_data" not in app_cols:
        try:
            c.execute("ALTER TABLE app_settings ADD COLUMN org_logo_data TEXT DEFAULT ''")
        except Exception:
            pass
    if "record_interval_val" not in app_cols:
        try:
            c.execute("ALTER TABLE app_settings ADD COLUMN record_interval_val REAL DEFAULT 5.0")
        except Exception:
            pass
    if "record_interval_unit" not in app_cols:
        try:
            c.execute("ALTER TABLE app_settings ADD COLUMN record_interval_unit TEXT DEFAULT 'seconds'")
        except Exception:
            pass
    if "record_interval_sec" not in app_cols:
        try:
            c.execute("ALTER TABLE app_settings ADD COLUMN record_interval_sec REAL DEFAULT 5.0")
        except Exception:
            pass

    # 7. Multi-Router Configurations & Subnet Profiles
    c.execute("""
    CREATE TABLE IF NOT EXISTS router_configs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, -- e.g. 'Primary Router (192.168.0.x)'
        ssid TEXT, -- Wi-Fi SSID
        password TEXT, -- Wi-Fi Password for SmartConfig auto-fill
        subnet_prefix TEXT NOT NULL, -- e.g. '192.168.0' or '192.168.29'
        gateway_ip TEXT, -- e.g. '192.168.0.1'
        is_active INTEGER DEFAULT 1,
        notes TEXT,
        created_at TEXT NOT NULL
    )
    """)

    # 8. Automated & Scheduled Backup Configuration
    c.execute("""
    CREATE TABLE IF NOT EXISTS backup_settings (
        id INTEGER PRIMARY KEY,
        online_path TEXT DEFAULT '', -- e.g. /path/to/online/cloud/backup
        auto_path_backup INTEGER DEFAULT 0,
        weekly_email_enabled INTEGER DEFAULT 1,
        weekly_email_recipients TEXT DEFAULT '', -- Comma-separated email addresses
        weekly_schedule_day TEXT DEFAULT 'Monday', -- 'Monday', 'Sunday', etc.
        weekly_schedule_time TEXT DEFAULT '00:00',
        highlight_out_of_limit INTEGER DEFAULT 1,
        include_csv INTEGER DEFAULT 1,
        include_pdf INTEGER DEFAULT 1,
        last_backup_at TEXT,
        last_weekly_email_at TEXT
    )
    """)

    # Seed default settings if empty
    c.execute("SELECT COUNT(*) FROM alarm_settings")
    if c.fetchone()[0] == 0:
        c.execute("""
        INSERT INTO alarm_settings (id, smtp_server, smtp_port, smtp_user, smtp_password, smtp_use_tls, sender_email, level1_emails, level2_emails, escalation_delay_minutes, is_enabled)
        VALUES (1, 'smtp.gmail.com', 587, '', '', 1, 'iot-alerts@company.com', 'technician@company.com', 'manager@company.com', 5, 1)
        """)

    c.execute("SELECT COUNT(*) FROM app_settings")
    if c.fetchone()[0] == 0:
        c.execute("""
        INSERT INTO app_settings (id, theme, daylight_mode, temp_unit, poll_interval_sec)
        VALUES (1, 'cyberpunk', 0, 'C', 1)
        """)

    c.execute("SELECT COUNT(*) FROM backup_settings")
    if c.fetchone()[0] == 0:
        c.execute("""
        INSERT INTO backup_settings (id, online_path, auto_path_backup, weekly_email_enabled, weekly_email_recipients, weekly_schedule_day, weekly_schedule_time, highlight_out_of_limit, include_csv, include_pdf)
        VALUES (1, '', 0, 1, 'manager@company.com', 'Monday', '00:00', 1, 1, 1)
        """)

    # Seed default router profiles if empty
    c.execute("SELECT COUNT(*) FROM router_configs")
    if c.fetchone()[0] == 0:
        now_ts = time.strftime("%Y-%m-%d %H:%M:%S")
        c.execute("""
        INSERT INTO router_configs (name, ssid, password, subnet_prefix, gateway_ip, is_active, notes, created_at)
        VALUES ('Primary Wi-Fi Router', 'Office_WiFi_2.4G', '', '192.168.0', '192.168.0.1', 1, 'Default logger subnet for Modbus devices', ?)
        """, (now_ts,))
        c.execute("""
        INSERT INTO router_configs (name, ssid, password, subnet_prefix, gateway_ip, is_active, notes, created_at)
        VALUES ('Secondary Wi-Fi Router', 'ShopFloor_WiFi_2.4G', '', '192.168.29', '192.168.29.1', 1, 'Alternative wireless subnet', ?)
        """, (now_ts,))

    # Seed verified local device (192.168.0.116) if database has no devices
    c.execute("SELECT COUNT(*) FROM devices")
    if c.fetchone()[0] == 0:
        c.execute("""
        INSERT INTO devices (name, ip, location, protocol, port, unit_id, is_active, created_at)
        VALUES ('Server Room Logger 01', '192.168.0.116', 'Server Room A', 'modbus', 502, 1, 1, ?)
        """, (time.strftime("%Y-%m-%d %H:%M:%S"),))
        dev_id = c.lastrowid
        c.execute("""
        INSERT INTO device_thresholds (device_id, temp_min, temp_warn_min, temp_warn_max, temp_max, hum_min, hum_warn_min, hum_warn_max, hum_max, alarm_enabled)
        VALUES (?, 15.0, 18.0, 30.0, 35.0, 20.0, 35.0, 65.0, 75.0, 1)
        """, (dev_id,))

    conn.commit()
    conn.close()


# --- Device Operations ---

def get_all_devices() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    SELECT d.*,
           COALESCE(t.temp_min, 15.0) as temp_min,
           COALESCE(t.temp_warn_min, 18.0) as temp_warn_min,
           COALESCE(t.temp_warn_max, 30.0) as temp_warn_max,
           COALESCE(t.temp_max, 35.0) as temp_max,
           COALESCE(t.hum_min, 20.0) as hum_min,
           COALESCE(t.hum_warn_min, 35.0) as hum_warn_min,
           COALESCE(t.hum_warn_max, 65.0) as hum_warn_max,
           COALESCE(t.hum_max, 75.0) as hum_max,
           COALESCE(t.alarm_enabled, 1) as alarm_enabled
    FROM devices d
    LEFT JOIN device_thresholds t ON d.id = t.device_id
    ORDER BY d.id ASC
    """)
    rows = c.fetchall()
    devices = [dict(row) for row in rows]
    conn.close()
    return devices


def get_device_by_id(device_id: int) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    SELECT d.*,
           COALESCE(t.temp_min, 15.0) as temp_min,
           COALESCE(t.temp_warn_min, 18.0) as temp_warn_min,
           COALESCE(t.temp_warn_max, 30.0) as temp_warn_max,
           COALESCE(t.temp_max, 35.0) as temp_max,
           COALESCE(t.hum_min, 20.0) as hum_min,
           COALESCE(t.hum_warn_min, 35.0) as hum_warn_min,
           COALESCE(t.hum_warn_max, 65.0) as hum_warn_max,
           COALESCE(t.hum_max, 75.0) as hum_max,
           COALESCE(t.alarm_enabled, 1) as alarm_enabled
    FROM devices d
    LEFT JOIN device_thresholds t ON d.id = t.device_id
    WHERE d.id = ?
    """, (device_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def add_device(name: str, ip: str, location: str = "Main Area",
               protocol: str = "modbus", port: int = 502, unit_id: int = 1,
               temp_min: float = 15.0, temp_warn_min: float = 18.0,
               temp_warn_max: float = 30.0, temp_max: float = 35.0,
               hum_min: float = 20.0, hum_warn_min: float = 35.0,
               hum_warn_max: float = 65.0, hum_max: float = 75.0) -> int:
    conn = get_db_connection()
    c = conn.cursor()
    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
    INSERT INTO devices (name, ip, location, protocol, port, unit_id, is_active, created_at)
    VALUES (?, ?, ?, ?, ?, ?, 1, ?)
    """, (name, ip.strip(), location.strip(), protocol, port, unit_id, created_at))
    device_id = c.lastrowid

    c.execute("""
    INSERT INTO device_thresholds (device_id, temp_min, temp_warn_min, temp_warn_max, temp_max, hum_min, hum_warn_min, hum_warn_max, hum_max, alarm_enabled)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
    """, (device_id, temp_min, temp_warn_min, temp_warn_max, temp_max, hum_min, hum_warn_min, hum_warn_max, hum_max))

    conn.commit()
    conn.close()
    return device_id


def update_device(device_id: int, name: str, ip: str, location: str,
                  protocol: str, port: int, unit_id: int, is_active: int,
                  temp_min: float, temp_warn_min: float,
                  temp_warn_max: float, temp_max: float,
                  hum_min: float, hum_warn_min: float,
                  hum_warn_max: float, hum_max: float, alarm_enabled: int = 1):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    UPDATE devices
    SET name = ?, ip = ?, location = ?, protocol = ?, port = ?, unit_id = ?, is_active = ?
    WHERE id = ?
    """, (name, ip.strip(), location.strip(), protocol, port, unit_id, is_active, device_id))

    c.execute("""
    INSERT OR REPLACE INTO device_thresholds (device_id, temp_min, temp_warn_min, temp_warn_max, temp_max, hum_min, hum_warn_min, hum_warn_max, hum_max, alarm_enabled)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (device_id, temp_min, temp_warn_min, temp_warn_max, temp_max, hum_min, hum_warn_min, hum_warn_max, hum_max, alarm_enabled))

    conn.commit()
    conn.close()


def delete_device(device_id: int):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    c.execute("DELETE FROM device_thresholds WHERE device_id = ?", (device_id,))
    c.execute("DELETE FROM telemetry_history WHERE device_id = ?", (device_id,))
    c.execute("DELETE FROM alarms WHERE device_id = ?", (device_id,))
    conn.commit()
    conn.close()


# --- Telemetry History Operations ---

def record_telemetry(device_id: int, temp_c: Optional[float], hum_pct: Optional[float]):
    if temp_c is None and hum_pct is None:
        return
    conn = get_db_connection()
    c = conn.cursor()
    now_epoch = int(time.time())
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
    INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec)
    VALUES (?, ?, ?, ?, ?)
    """, (device_id, temp_c, hum_pct, now_str, now_epoch))
    conn.commit()
    conn.close()


def get_telemetry_history(device_id: Optional[int] = None, hours: float = 24.0) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    since_epoch = int(time.time() - (float(hours) * 3600.0))

    if device_id:
        c.execute("""
        SELECT th.*, d.name as device_name, d.location
        FROM telemetry_history th
        JOIN devices d ON th.device_id = d.id
        WHERE th.device_id = ? AND th.epoch_sec >= ?
        ORDER BY th.epoch_sec ASC
        """, (device_id, since_epoch))
    else:
        c.execute("""
        SELECT th.*, d.name as device_name, d.location
        FROM telemetry_history th
        JOIN devices d ON th.device_id = d.id
        WHERE th.epoch_sec >= ?
        ORDER BY th.epoch_sec ASC
        """, (since_epoch,))

    rows = c.fetchall()
    data = [dict(r) for r in rows]
    conn.close()
    return data


# --- Alarm & Escalation Operations ---

def get_active_alarms() -> List[Dict[str, Any]]:
    """Returns unacknowledged active alarms currently in LEVEL1 or LEVEL2."""
    return get_unacknowledged_alarms()


def get_unacknowledged_alarms() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    SELECT a.*, d.name as device_name, d.ip, d.location
    FROM alarms a
    JOIN devices d ON a.device_id = d.id
    WHERE a.stage IN ('LEVEL1', 'LEVEL2')
    ORDER BY a.id DESC
    """)
    rows = c.fetchall()
    alarms = [dict(r) for r in rows]
    conn.close()
    return alarms


def get_acknowledged_alarms() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    SELECT a.*, d.name as device_name, d.ip, d.location
    FROM alarms a
    JOIN devices d ON a.device_id = d.id
    WHERE a.stage = 'ACKNOWLEDGED'
    ORDER BY a.id DESC
    """)
    rows = c.fetchall()
    alarms = [dict(r) for r in rows]
    conn.close()
    return alarms


def get_all_open_alarms() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    SELECT a.*, d.name as device_name, d.ip, d.location
    FROM alarms a
    JOIN devices d ON a.device_id = d.id
    WHERE a.stage IN ('LEVEL1', 'LEVEL2', 'ACKNOWLEDGED')
    ORDER BY a.id DESC
    """)
    rows = c.fetchall()
    alarms = [dict(r) for r in rows]
    conn.close()
    return alarms


def get_all_alarms(limit: int = 50) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    SELECT a.*, d.name as device_name, d.ip, d.location
    FROM alarms a
    JOIN devices d ON a.device_id = d.id
    ORDER BY a.id DESC
    LIMIT ?
    """, (limit,))
    rows = c.fetchall()
    alarms = [dict(r) for r in rows]
    conn.close()
    return alarms


def create_or_get_active_alarm(device_id: int, alarm_type: str,
                               breach_val: float, threshold_val: float) -> Tuple[int, bool]:
    """Returns (alarm_id, is_newly_created)."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    SELECT id FROM alarms
    WHERE device_id = ? AND alarm_type = ? AND stage IN ('LEVEL1', 'LEVEL2', 'ACKNOWLEDGED')
    LIMIT 1
    """, (device_id, alarm_type))
    row = c.fetchone()

    if row:
        alarm_id = row["id"]
        conn.close()
        return alarm_id, False

    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
    INSERT INTO alarms (device_id, alarm_type, breach_value, threshold_value, stage, created_at)
    VALUES (?, ?, ?, ?, 'LEVEL1', ?)
    """, (device_id, alarm_type, breach_val, threshold_val, now_str))
    alarm_id = c.lastrowid
    conn.commit()
    conn.close()
    return alarm_id, True


def mark_level1_sent(alarm_id: int):
    conn = get_db_connection()
    c = conn.cursor()
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("UPDATE alarms SET level1_sent_at = ? WHERE id = ?", (now_str, alarm_id))
    conn.commit()
    conn.close()


def escalate_alarm_to_level2(alarm_id: int):
    conn = get_db_connection()
    c = conn.cursor()
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
    UPDATE alarms
    SET stage = 'LEVEL2', level2_sent_at = ?
    WHERE id = ? AND stage = 'LEVEL1'
    """, (now_str, alarm_id))
    conn.commit()
    conn.close()


def acknowledge_alarm(alarm_id: int):
    conn = get_db_connection()
    c = conn.cursor()
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
    UPDATE alarms
    SET stage = 'ACKNOWLEDGED', acknowledged_at = ?
    WHERE id = ? AND stage IN ('LEVEL1', 'LEVEL2')
    """, (now_str, alarm_id))
    conn.commit()
    conn.close()


def resolve_alarm(device_id: int, alarm_type: str):
    conn = get_db_connection()
    c = conn.cursor()
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
    UPDATE alarms
    SET stage = 'RESOLVED', resolved_at = ?
    WHERE device_id = ? AND alarm_type = ? AND stage IN ('LEVEL1', 'LEVEL2', 'ACKNOWLEDGED')
    """, (now_str, device_id, alarm_type))
    conn.commit()
    conn.close()


# --- Settings Operations ---

def get_alarm_settings() -> Dict[str, Any]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM alarm_settings WHERE id = 1")
    row = c.fetchone()
    conn.close()
    return dict(row) if row else {}


def update_alarm_settings(smtp_server: str, smtp_port: int, smtp_user: str,
                          smtp_password: str, smtp_use_tls: int, sender_email: str,
                          level1_emails: str, level2_emails: str,
                          escalation_delay_minutes: int, is_enabled: int):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    UPDATE alarm_settings
    SET smtp_server = ?, smtp_port = ?, smtp_user = ?, smtp_password = ?,
        smtp_use_tls = ?, sender_email = ?, level1_emails = ?, level2_emails = ?,
        escalation_delay_minutes = ?, is_enabled = ?
    WHERE id = 1
    """, (smtp_server.strip(), smtp_port, smtp_user.strip(), smtp_password,
          smtp_use_tls, sender_email.strip(), level1_emails.strip(), level2_emails.strip(),
          escalation_delay_minutes, is_enabled))
    conn.commit()
    conn.close()


def get_app_settings() -> Dict[str, Any]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM app_settings WHERE id = 1")
    row = c.fetchone()
    conn.close()
    if row:
        d = dict(row)
        if "org_name" not in d or not d["org_name"]:
            d["org_name"] = "Zenaca"
        if "org_subtitle" not in d or not d["org_subtitle"]:
            d["org_subtitle"] = "AW5145W Smart Monitor"
        if "org_logo_data" not in d:
            d["org_logo_data"] = ""
        if "record_interval_val" not in d or d["record_interval_val"] is None:
            d["record_interval_val"] = 5.0
        if "record_interval_unit" not in d or not d["record_interval_unit"]:
            d["record_interval_unit"] = "seconds"
        if "record_interval_sec" not in d or d["record_interval_sec"] is None:
            d["record_interval_sec"] = float(d["record_interval_val"]) * (60.0 if d["record_interval_unit"] == "minutes" else 1.0)
        return d
    return {
        "theme": "cyberpunk",
        "daylight_mode": 0,
        "temp_unit": "C",
        "poll_interval_sec": 1,
        "org_name": "Zenaca",
        "org_subtitle": "AW5145W Smart Monitor",
        "org_logo_data": "",
        "record_interval_val": 5.0,
        "record_interval_unit": "seconds",
        "record_interval_sec": 5.0
    }


def update_app_settings(theme: str, daylight_mode: int, temp_unit: str = "C", poll_interval_sec: int = 1):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    UPDATE app_settings
    SET theme = ?, daylight_mode = ?, temp_unit = ?, poll_interval_sec = ?
    WHERE id = 1
    """, (theme, daylight_mode, temp_unit, poll_interval_sec))
    conn.commit()
    conn.close()


def update_org_branding(org_name: str, org_subtitle: str = "", org_logo_data: str = "") -> bool:
    """Updates custom company/organization name, subtitle, and logo image/icon."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    UPDATE app_settings
    SET org_name = ?, org_subtitle = ?, org_logo_data = ?
    WHERE id = 1
    """, (org_name.strip() or "Zenaca", org_subtitle.strip() or "AW5145W Smart Monitor", org_logo_data.strip()))
    conn.commit()
    conn.close()
    return True


def update_record_frequency(interval_val: float, interval_unit: str = "seconds") -> Dict[str, Any]:
    """Updates the telemetry logging/record interval in seconds or minutes."""
    unit_clean = "minutes" if "min" in interval_unit.lower() else "seconds"
    val_clean = max(1.0, float(interval_val))
    sec_clean = val_clean * 60.0 if unit_clean == "minutes" else val_clean

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    UPDATE app_settings
    SET record_interval_val = ?, record_interval_unit = ?, record_interval_sec = ?
    WHERE id = 1
    """, (val_clean, unit_clean, sec_clean))
    conn.commit()
    conn.close()
    return {
        "record_interval_val": val_clean,
        "record_interval_unit": unit_clean,
        "record_interval_sec": sec_clean
    }


# --- Router Configuration & Multi-Subnet Operations ---

def get_all_router_configs() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM router_configs ORDER BY id ASC")
    rows = c.fetchall()
    routers = [dict(row) for row in rows]
    conn.close()
    return routers


def get_router_config_by_id(router_id: int) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM router_configs WHERE id = ?", (router_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def add_router_config(name: str = "", ssid: str = "", password: str = "",
                      subnet_prefix: str = "192.168.0", gateway_ip: str = "192.168.0.1",
                      is_active: int = 1, notes: str = "") -> int:
    conn = get_db_connection()
    c = conn.cursor()
    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
    # Clean up subnet prefix (e.g. if entered as '192.168.0.0/24' or '192.168.0.1', extract '192.168.0')
    cleaned_prefix = subnet_prefix.strip().split("/")[0]
    parts = cleaned_prefix.split(".")
    if len(parts) >= 3:
        cleaned_prefix = f"{parts[0]}.{parts[1]}.{parts[2]}"

    physical_ssid = ssid.strip() if ssid.strip() else ""
    display_name = name.strip() if name.strip() else (physical_ssid if physical_ssid else f"Wi-Fi Subnet {cleaned_prefix}.x")
    if not physical_ssid:
        physical_ssid = display_name

    c.execute("""
    INSERT INTO router_configs (name, ssid, password, subnet_prefix, gateway_ip, is_active, notes, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (display_name, physical_ssid, password, cleaned_prefix, gateway_ip.strip(), is_active, notes.strip(), created_at))
    router_id = c.lastrowid
    conn.commit()
    conn.close()
    return router_id


def batch_delete_devices(device_ids: List[int]) -> int:
    if not device_ids:
        return 0
    conn = get_db_connection()
    c = conn.cursor()
    placeholders = ",".join("?" for _ in device_ids)
    c.execute(f"DELETE FROM devices WHERE id IN ({placeholders})", device_ids)
    deleted_count = c.rowcount
    c.execute(f"DELETE FROM device_thresholds WHERE device_id IN ({placeholders})", device_ids)
    c.execute(f"DELETE FROM telemetry_history WHERE device_id IN ({placeholders})", device_ids)
    c.execute(f"DELETE FROM alarms WHERE device_id IN ({placeholders})", device_ids)
    conn.commit()
    conn.close()
    return deleted_count


def cleanup_inactive_devices(offline_device_ids: Optional[List[int]] = None) -> int:
    """Removes all devices flagged as inactive or in the specified offline/erroneous list."""
    conn = get_db_connection()
    c = conn.cursor()
    if offline_device_ids:
        placeholders = ",".join("?" for _ in offline_device_ids)
        c.execute(f"DELETE FROM devices WHERE is_active = 0 OR id IN ({placeholders})", offline_device_ids)
        deleted_count = c.rowcount
        c.execute(f"DELETE FROM device_thresholds WHERE device_id IN ({placeholders})", offline_device_ids)
        c.execute(f"DELETE FROM telemetry_history WHERE device_id IN ({placeholders})", offline_device_ids)
        c.execute(f"DELETE FROM alarms WHERE device_id IN ({placeholders})", offline_device_ids)
    else:
        c.execute("DELETE FROM devices WHERE is_active = 0")
        deleted_count = c.rowcount
    conn.commit()
    conn.close()
    return deleted_count


def get_telemetry_history_range(device_id: Optional[int] = None,
                                start_epoch: Optional[int] = None,
                                end_epoch: Optional[int] = None,
                                limit: int = 10000) -> List[Dict[str, Any]]:
    """Returns telemetry records within an exact epoch timestamp range."""
    conn = get_db_connection()
    c = conn.cursor()
    now_epoch = int(time.time())
    start = start_epoch if start_epoch is not None else (now_epoch - 86400)
    end = end_epoch if end_epoch is not None else now_epoch

    if device_id:
        c.execute("""
        SELECT th.*, d.name as device_name, d.location, d.ip
        FROM telemetry_history th
        JOIN devices d ON th.device_id = d.id
        WHERE th.device_id = ? AND th.epoch_sec >= ? AND th.epoch_sec <= ?
        ORDER BY th.epoch_sec ASC
        LIMIT ?
        """, (device_id, start, end, limit))
    else:
        c.execute("""
        SELECT th.*, d.name as device_name, d.location, d.ip
        FROM telemetry_history th
        JOIN devices d ON th.device_id = d.id
        WHERE th.epoch_sec >= ? AND th.epoch_sec <= ?
        ORDER BY th.epoch_sec ASC
        LIMIT ?
        """, (start, end, limit))

    rows = c.fetchall()
    data = [dict(r) for r in rows]
    conn.close()
    return data


def rename_wifi_network(name: str, ssid: str = "", router_id: Optional[int] = None,
                        password: str = "", subnet_prefix: str = "",
                        gateway_ip: str = "", notes: str = "") -> int:
    """
    Renames a Wi-Fi network profile or assigns an alias to a physical SSID.
    If router_id exists, updates it; if SSID exists, updates matching; otherwise inserts a new profile.
    """
    conn = get_db_connection()
    c = conn.cursor()
    clean_name = name.strip()
    clean_ssid = ssid.strip()

    if router_id:
        c.execute("SELECT * FROM router_configs WHERE id = ?", (router_id,))
        existing = c.fetchone()
        if existing:
            sub = subnet_prefix.strip() or existing["subnet_prefix"]
            gw = gateway_ip.strip() or existing["gateway_ip"]
            pwd = password if password else existing["password"]
            nt = notes.strip() if notes else existing["notes"]
            c.execute("""
            UPDATE router_configs
            SET name = ?, ssid = COALESCE(NULLIF(?, ''), ssid), password = ?, subnet_prefix = ?, gateway_ip = ?, notes = ?
            WHERE id = ?
            """, (clean_name, clean_ssid, pwd, sub, gw, nt, router_id))
            conn.commit()
            conn.close()
            return router_id

    # Look up by SSID
    if clean_ssid:
        c.execute("SELECT id FROM router_configs WHERE ssid = ? OR name = ?", (clean_ssid, clean_ssid))
        row = c.fetchone()
        if row:
            r_id = row["id"]
            c.execute("UPDATE router_configs SET name = ? WHERE id = ?", (clean_name, r_id))
            conn.commit()
            conn.close()
            return r_id

    # Otherwise create new profile
    sub = subnet_prefix.strip() or "192.168.0"
    gw = gateway_ip.strip() or f"{sub}.1"
    now_ts = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("""
    INSERT INTO router_configs (name, ssid, password, subnet_prefix, gateway_ip, is_active, notes, created_at)
    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
    """, (clean_name, clean_ssid or clean_name, password, sub, gw, notes.strip(), now_ts))
    r_id = c.lastrowid
    conn.commit()
    conn.close()
    return r_id


def get_weekly_report_data(device_id: Optional[int] = None, days: int = 7) -> Dict[str, Any]:
    """
    Aggregates metrics and out-of-limit incidents for weekly .csv and .pdf reports.
    """
    conn = get_db_connection()
    c = conn.cursor()
    start_epoch = int(time.time() - (days * 86400))
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    start_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start_epoch))

    devices = get_all_devices()
    if device_id:
        devices = [d for d in devices if d["id"] == device_id]

    dev_map = {d["id"]: d for d in devices}

    # Fetch all telemetry in range
    telemetry = get_telemetry_history_range(device_id=device_id, start_epoch=start_epoch, limit=50000)

    device_stats: Dict[int, Dict[str, Any]] = {}
    for d in devices:
        device_stats[d["id"]] = {
            "id": d["id"],
            "name": d["name"],
            "ip": d["ip"],
            "location": d["location"],
            "temp_min_threshold": d["temp_min"],
            "temp_max_threshold": d["temp_max"],
            "hum_min_threshold": d["hum_min"],
            "hum_max_threshold": d["hum_max"],
            "temp_readings": [],
            "hum_readings": [],
            "out_of_limit_count": 0,
            "warning_count": 0,
            "normal_count": 0
        }

    out_of_limit_records: List[Dict[str, Any]] = []

    for row in telemetry:
        did = row["device_id"]
        if did not in device_stats:
            continue
        st = device_stats[did]
        t = row["temp_c"]
        h = row["hum_pct"]
        ts = row["timestamp"]

        is_out = False
        is_warn = False
        reasons = []

        if t is not None:
            st["temp_readings"].append(t)
            t_min = st["temp_min_threshold"]
            t_max = st["temp_max_threshold"]
            if t < t_min or t > t_max:
                is_out = True
                reasons.append(f"Temp {t:.1f}°C (Limit: {t_min}°–{t_max}°)")

        if h is not None:
            st["hum_readings"].append(h)
            h_min = st["hum_min_threshold"]
            h_max = st["hum_max_threshold"]
            if h < h_min or h > h_max:
                is_out = True
                reasons.append(f"Humidity {h:.1f}% (Limit: {h_min}%–{h_max}%)")

        if is_out:
            st["out_of_limit_count"] += 1
            out_of_limit_records.append({
                "timestamp": ts,
                "device_name": row.get("device_name", st["name"]),
                "location": row.get("location", st["location"]),
                "temp_c": t,
                "hum_pct": h,
                "condition": "OUT_OF_LIMIT",
                "details": "; ".join(reasons)
            })
        else:
            st["normal_count"] += 1

    summary_devices = []
    total_samples = len(telemetry)
    total_out_count = len(out_of_limit_records)

    for did, st in device_stats.items():
        temps = st["temp_readings"]
        hums = st["hum_readings"]
        summary_devices.append({
            "id": did,
            "name": st["name"],
            "ip": st["ip"],
            "location": st["location"],
            "samples": len(temps),
            "temp_min": min(temps) if temps else None,
            "temp_avg": (sum(temps) / len(temps)) if temps else None,
            "temp_max": max(temps) if temps else None,
            "hum_min": min(hums) if hums else None,
            "hum_avg": (sum(hums) / len(hums)) if hums else None,
            "hum_max": max(hums) if hums else None,
            "out_of_limit_count": st["out_of_limit_count"],
            "compliance_pct": (100.0 - (st["out_of_limit_count"] / max(1, len(temps)) * 100.0)) if temps else 100.0
        })

    conn.close()

    return {
        "report_period": f"{start_str} to {now_str}",
        "generated_at": now_str,
        "days": days,
        "total_devices": len(devices),
        "total_samples": total_samples,
        "total_out_of_limit_incidents": total_out_count,
        "overall_compliance_pct": (100.0 - (total_out_count / max(1, total_samples) * 100.0)) if total_samples else 100.0,
        "device_summaries": summary_devices,
        "out_of_limit_records": out_of_limit_records[:500] # Cap top 500 in report
    }


# --- Backup Settings & Full Database Export/Import ---

def get_backup_settings() -> Dict[str, Any]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM backup_settings WHERE id = 1")
    row = c.fetchone()
    conn.close()
    if row:
        return dict(row)
    return {
        "id": 1,
        "online_path": "",
        "auto_path_backup": 0,
        "weekly_email_enabled": 1,
        "weekly_email_recipients": "manager@company.com",
        "weekly_schedule_day": "Monday",
        "weekly_schedule_time": "00:00",
        "highlight_out_of_limit": 1,
        "include_csv": 1,
        "include_pdf": 1,
        "last_backup_at": None,
        "last_weekly_email_at": None
    }


def update_backup_settings(online_path: str, auto_path_backup: int,
                           weekly_email_enabled: int, weekly_email_recipients: str,
                           weekly_schedule_day: str, weekly_schedule_time: str,
                           highlight_out_of_limit: int = 1,
                           include_csv: int = 1, include_pdf: int = 1):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
    UPDATE backup_settings
    SET online_path = ?, auto_path_backup = ?, weekly_email_enabled = ?,
        weekly_email_recipients = ?, weekly_schedule_day = ?, weekly_schedule_time = ?,
        highlight_out_of_limit = ?, include_csv = ?, include_pdf = ?
    WHERE id = 1
    """, (online_path.strip(), int(auto_path_backup), int(weekly_email_enabled),
          weekly_email_recipients.strip(), weekly_schedule_day.strip(),
          weekly_schedule_time.strip(), int(highlight_out_of_limit),
          int(include_csv), int(include_pdf)))
    conn.commit()
    conn.close()


def update_last_backup_timestamp(field: str = "last_backup_at"):
    conn = get_db_connection()
    c = conn.cursor()
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    if field == "last_weekly_email_at":
        c.execute("UPDATE backup_settings SET last_weekly_email_at = ? WHERE id = 1", (now_str,))
    else:
        c.execute("UPDATE backup_settings SET last_backup_at = ? WHERE id = 1", (now_str,))
    conn.commit()
    conn.close()


def export_full_backup_dict() -> Dict[str, Any]:
    """Exports full database state to a clean JSON-serializable dictionary."""
    conn = get_db_connection()
    c = conn.cursor()

    c.execute("SELECT * FROM devices")
    devices = [dict(r) for r in c.fetchall()]

    c.execute("SELECT * FROM device_thresholds")
    thresholds = [dict(r) for r in c.fetchall()]

    c.execute("SELECT * FROM router_configs")
    routers = [dict(r) for r in c.fetchall()]

    c.execute("SELECT * FROM telemetry_history ORDER BY epoch_sec ASC")
    telemetry = [dict(r) for r in c.fetchall()]

    c.execute("SELECT * FROM alarms ORDER BY id ASC")
    alarms = [dict(r) for r in c.fetchall()]

    c.execute("SELECT * FROM alarm_settings WHERE id = 1")
    alarm_sett = dict(c.fetchone() or {})

    c.execute("SELECT * FROM app_settings WHERE id = 1")
    app_sett = dict(c.fetchone() or {})

    c.execute("SELECT * FROM backup_settings WHERE id = 1")
    backup_sett = dict(c.fetchone() or {})

    conn.close()

    return {
        "version": "2.5",
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "exported_epoch": int(time.time()),
        "devices": devices,
        "device_thresholds": thresholds,
        "router_configs": routers,
        "telemetry_history": telemetry,
        "alarms": alarms,
        "alarm_settings": alarm_sett,
        "app_settings": app_sett,
        "backup_settings": backup_sett
    }


def import_full_backup_dict(data: Dict[str, Any], mode: str = "merge") -> Tuple[bool, str, Dict[str, int]]:
    """
    Imports/Restores database state from a backup dictionary.
    mode = 'merge': appends new telemetry & updates/adds devices.
    mode = 'replace': clears current database and replaces fully.
    """
    if not isinstance(data, dict):
        return False, "Invalid backup data format: expected JSON object.", {}

    conn = get_db_connection()
    c = conn.cursor()
    stats = {"devices": 0, "telemetry": 0, "routers": 0}

    try:
        if mode == "replace":
            c.execute("DELETE FROM telemetry_history")
            c.execute("DELETE FROM alarms")
            c.execute("DELETE FROM device_thresholds")
            c.execute("DELETE FROM devices")
            c.execute("DELETE FROM router_configs")

        # Map old device ID to new device ID in merge mode
        device_id_map: Dict[int, int] = {}

        # 1. Restore Devices & Thresholds
        for dev in data.get("devices", []):
            old_id = dev.get("id")
            ip = dev.get("ip", "").strip()
            name = dev.get("name", "Restored Device")
            loc = dev.get("location", "Main Area")
            proto = dev.get("protocol", "modbus")
            port = int(dev.get("port", 502))
            unit_id = int(dev.get("unit_id", 1))
            is_active = int(dev.get("is_active", 1))
            created_at = dev.get("created_at", time.strftime("%Y-%m-%d %H:%M:%S"))

            c.execute("SELECT id FROM devices WHERE ip = ?", (ip,))
            existing = c.fetchone()
            if existing:
                dev_id = existing["id"]
                c.execute("""
                UPDATE devices SET name = ?, location = ?, protocol = ?, port = ?, unit_id = ?, is_active = ?
                WHERE id = ?
                """, (name, loc, proto, port, unit_id, is_active, dev_id))
            else:
                c.execute("""
                INSERT INTO devices (name, ip, location, protocol, port, unit_id, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (name, ip, loc, proto, port, unit_id, is_active, created_at))
                dev_id = c.lastrowid

            if old_id is not None:
                device_id_map[old_id] = dev_id
            stats["devices"] += 1

        # 2. Restore Thresholds
        for th in data.get("device_thresholds", []):
            old_did = th.get("device_id")
            new_did = device_id_map.get(old_did, old_did)
            if new_did:
                c.execute("""
                INSERT OR REPLACE INTO device_thresholds
                (device_id, temp_min, temp_warn_min, temp_warn_max, temp_max, hum_min, hum_warn_min, hum_warn_max, hum_max, alarm_enabled)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (new_did, th.get("temp_min", 15.0), th.get("temp_warn_min", 18.0),
                      th.get("temp_warn_max", 30.0), th.get("temp_max", 35.0),
                      th.get("hum_min", 20.0), th.get("hum_warn_min", 35.0),
                      th.get("hum_warn_max", 65.0), th.get("hum_max", 75.0),
                      th.get("alarm_enabled", 1)))

        # 3. Restore Router Configs
        for r in data.get("router_configs", []):
            name = r.get("name", "Wi-Fi Router")
            ssid = r.get("ssid", "")
            pwd = r.get("password", "")
            subnet = r.get("subnet_prefix", "192.168.0")
            gw = r.get("gateway_ip", "192.168.0.1")
            notes = r.get("notes", "")
            c.execute("SELECT id FROM router_configs WHERE ssid = ? OR subnet_prefix = ?", (ssid, subnet))
            ex_r = c.fetchone()
            if not ex_r:
                c.execute("""
                INSERT INTO router_configs (name, ssid, password, subnet_prefix, gateway_ip, is_active, notes, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """, (name, ssid, pwd, subnet, gw, notes, time.strftime("%Y-%m-%d %H:%M:%S")))
                stats["routers"] += 1

        # 4. Restore Telemetry History
        for tel in data.get("telemetry_history", []):
            old_did = tel.get("device_id")
            new_did = device_id_map.get(old_did, old_did)
            if not new_did:
                continue
            ts = tel.get("timestamp", time.strftime("%Y-%m-%d %H:%M:%S"))
            ep = tel.get("epoch_sec", int(time.time()))
            temp = tel.get("temp_c")
            hum = tel.get("hum_pct")

            # Avoid exact duplicate row
            c.execute("SELECT id FROM telemetry_history WHERE device_id = ? AND epoch_sec = ?", (new_did, ep))
            if not c.fetchone():
                c.execute("""
                INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec)
                VALUES (?, ?, ?, ?, ?)
                """, (new_did, temp, hum, ts, ep))
                stats["telemetry"] += 1

        conn.commit()
        conn.close()
        return True, "Backup successfully imported into the system.", stats
    except Exception as e:
        conn.close()
        return False, f"Failed to restore backup: {str(e)}", stats


def import_telemetry_csv_data(csv_text: str) -> Tuple[bool, str, int]:
    """
    Imports historical telemetry from a CSV file into the database.
    Format expected: Timestamp,Device Name,Location,Temperature (°C),Humidity (% RH)
    """
    lines = csv_text.strip().splitlines()
    if not lines:
        return False, "Empty CSV data", 0

    conn = get_db_connection()
    c = conn.cursor()
    devices = get_all_devices()
    name_map = {d["name"].lower(): d["id"] for d in devices}
    ip_map = {d["ip"]: d["id"] for d in devices}

    imported_count = 0
    header_skipped = False

    for line in lines:
        if not header_skipped:
            header_skipped = True
            if "timestamp" in line.lower() or "temperature" in line.lower():
                continue

        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue

        ts_str = parts[0]
        dev_identifier = parts[1]
        # Check if 3rd is location and 4th/5th are temp/hum
        try:
            if len(parts) >= 5:
                temp_val = float(parts[3]) if parts[3] and parts[3] != "--" else None
                hum_val = float(parts[4]) if parts[4] and parts[4] != "--" else None
            else:
                temp_val = float(parts[2]) if parts[2] and parts[2] != "--" else None
                hum_val = float(parts[3]) if parts[3] and parts[3] != "--" else None
        except Exception:
            continue

        # Match device ID
        did = name_map.get(dev_identifier.lower()) or ip_map.get(dev_identifier)
        if not did:
            # Auto-create device if missing
            c.execute("""
            INSERT INTO devices (name, ip, location, protocol, port, unit_id, is_active, created_at)
            VALUES (?, ?, 'Imported Site', 'modbus', 502, 1, 1, ?)
            """, (dev_identifier, f"192.168.1.{100 + len(devices) + 1}", ts_str))
            did = c.lastrowid
            name_map[dev_identifier.lower()] = did
            devices.append({"id": did, "name": dev_identifier, "ip": f"192.168.1.{100 + len(devices) + 1}"})

        # Calculate epoch
        try:
            t_struct = time.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
            epoch_sec = int(time.mktime(t_struct))
        except Exception:
            epoch_sec = int(time.time())

        c.execute("""
        INSERT INTO telemetry_history (device_id, temp_c, hum_pct, timestamp, epoch_sec)
        VALUES (?, ?, ?, ?, ?)
        """, (did, temp_val, hum_val, ts_str, epoch_sec))
        imported_count += 1

    conn.commit()
    conn.close()
    return True, f"Successfully imported {imported_count} telemetry data points.", imported_count


# Auto-initialize on module load
init_db()

