"""
Alarm & 2-Level Escalation Engine
Evaluates real-time sensor telemetry against per-device threshold limits,
manages Level 1 & Level 2 escalation timers, and dispatches automated email alerts via SMTP.
"""

import smtplib
import ssl
import threading
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Any, List, Optional, Tuple

import storage_db


class AlarmEngine:
    def __init__(self):
        self.is_running = False
        self._watchdog_thread: Optional[threading.Thread] = None
        self._last_offline_checks: Dict[int, int] = {} # device_id -> consecutive fail count

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self._watchdog_thread = threading.Thread(target=self._escalation_watchdog_loop, daemon=True)
        self._watchdog_thread.start()
        print("[*] Alarm & 2-Level Escalation Engine started.")

    def stop(self):
        self.is_running = False
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            self._watchdog_thread.join(timeout=1.0)

    def evaluate_reading(self, device: Dict[str, Any],
                         temp_c: Optional[float], hum_pct: Optional[float]):
        """
        Evaluates a fresh reading from a device against its threshold limits (Warning & Out-of-Limit).
        """
        device_id = device["id"]
        dev_name = device["name"]
        dev_ip = device["ip"]
        dev_loc = device.get("location", "Main Area")

        temp_min = float(device.get("temp_min", 15.0))
        temp_warn_min = float(device.get("temp_warn_min", 18.0))
        temp_warn_max = float(device.get("temp_warn_max", 30.0))
        temp_max = float(device.get("temp_max", 35.0))

        hum_min = float(device.get("hum_min", 20.0))
        hum_warn_min = float(device.get("hum_warn_min", 35.0))
        hum_warn_max = float(device.get("hum_warn_max", 65.0))
        hum_max = float(device.get("hum_max", 75.0))

        alarm_enabled = device.get("alarm_enabled", 1)

        if not alarm_enabled:
            return

        # 1. Temperature Evaluation
        if temp_c is not None:
            if temp_c > temp_max:
                self._trigger_alarm(device_id, dev_name, dev_loc, "TEMP_HIGH_LIMIT", temp_c, temp_max, "°C", is_critical=True)
                storage_db.resolve_alarm(device_id, "TEMP_WARN_HIGH")
                storage_db.resolve_alarm(device_id, "TEMP_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_WARN_LOW")
            elif temp_c > temp_warn_max:
                self._trigger_alarm(device_id, dev_name, dev_loc, "TEMP_WARN_HIGH", temp_c, temp_warn_max, "°C", is_critical=False)
                storage_db.resolve_alarm(device_id, "TEMP_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_WARN_LOW")
            elif temp_c < temp_min:
                self._trigger_alarm(device_id, dev_name, dev_loc, "TEMP_LOW_LIMIT", temp_c, temp_min, "°C", is_critical=True)
                storage_db.resolve_alarm(device_id, "TEMP_WARN_LOW")
                storage_db.resolve_alarm(device_id, "TEMP_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_WARN_HIGH")
            elif temp_c < temp_warn_min:
                self._trigger_alarm(device_id, dev_name, dev_loc, "TEMP_WARN_LOW", temp_c, temp_warn_min, "°C", is_critical=False)
                storage_db.resolve_alarm(device_id, "TEMP_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_WARN_HIGH")
            else:
                # Safely within normal limits
                storage_db.resolve_alarm(device_id, "TEMP_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_HIGH")
                storage_db.resolve_alarm(device_id, "TEMP_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "TEMP_LOW")
                storage_db.resolve_alarm(device_id, "TEMP_WARN_HIGH")
                storage_db.resolve_alarm(device_id, "TEMP_WARN_LOW")

        # 2. Humidity Evaluation
        if hum_pct is not None:
            if hum_pct > hum_max:
                self._trigger_alarm(device_id, dev_name, dev_loc, "HUM_HIGH_LIMIT", hum_pct, hum_max, "% RH", is_critical=True)
                storage_db.resolve_alarm(device_id, "HUM_WARN_HIGH")
                storage_db.resolve_alarm(device_id, "HUM_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_WARN_LOW")
            elif hum_pct > hum_warn_max:
                self._trigger_alarm(device_id, dev_name, dev_loc, "HUM_WARN_HIGH", hum_pct, hum_warn_max, "% RH", is_critical=False)
                storage_db.resolve_alarm(device_id, "HUM_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_WARN_LOW")
            elif hum_pct < hum_min:
                self._trigger_alarm(device_id, dev_name, dev_loc, "HUM_LOW_LIMIT", hum_pct, hum_min, "% RH", is_critical=True)
                storage_db.resolve_alarm(device_id, "HUM_WARN_LOW")
                storage_db.resolve_alarm(device_id, "HUM_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_WARN_HIGH")
            elif hum_pct < hum_warn_min:
                self._trigger_alarm(device_id, dev_name, dev_loc, "HUM_WARN_LOW", hum_pct, hum_warn_min, "% RH", is_critical=False)
                storage_db.resolve_alarm(device_id, "HUM_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_WARN_HIGH")
            else:
                # Safely within normal limits
                storage_db.resolve_alarm(device_id, "HUM_HIGH_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_HIGH")
                storage_db.resolve_alarm(device_id, "HUM_LOW_LIMIT")
                storage_db.resolve_alarm(device_id, "HUM_LOW")
                storage_db.resolve_alarm(device_id, "HUM_WARN_HIGH")
                storage_db.resolve_alarm(device_id, "HUM_WARN_LOW")

    def _trigger_alarm(self, device_id: int, dev_name: str, dev_loc: str,
                       alarm_type: str, breach_val: float, threshold_val: float, unit: str,
                       is_critical: bool = True):
        alarm_id, is_new = storage_db.create_or_get_active_alarm(device_id, alarm_type, breach_val, threshold_val)
        if is_new:
            prefix = "🔴 CRITICAL OUT OF LIMIT" if is_critical else "🟡 WARNING ALERT"
            print(f"[ALARM] {prefix} triggered for {dev_name} ({dev_loc}): {alarm_type} = {breach_val}{unit} (Limit: {threshold_val}{unit})")
            # Dispatch Level 1 Email in background
            threading.Thread(target=self._send_level1_alert,
                             args=(alarm_id, dev_name, dev_loc, alarm_type, breach_val, threshold_val, unit, is_critical),
                             daemon=True).start()

    def _send_level1_alert(self, alarm_id: int, dev_name: str, dev_loc: str,
                           alarm_type: str, breach_val: float, threshold_val: float, unit: str,
                           is_critical: bool = True):
        settings = storage_db.get_alarm_settings()
        if not settings.get("is_enabled"):
            return

        level1_recipients = [e.strip() for e in settings.get("level1_emails", "").split(",") if "@" in e]
        if not level1_recipients:
            return

        level_title = "CRITICAL OUT-OF-LIMIT BREACH" if is_critical else "ENVIRONMENTAL WARNING"
        color = "#FF4757" if is_critical else "#FDCB6E"
        subject = f"{'🚨' if is_critical else '⚠️'} [{level_title}] {dev_name} - {alarm_type.replace('_', ' ')}: {breach_val}{unit}"
        html_content = self._build_email_html(
            level=f"LEVEL 1 - {level_title}",
            dev_name=dev_name,
            dev_loc=dev_loc,
            alarm_type=alarm_type,
            breach_val=f"{breach_val} {unit}",
            threshold_val=f"{threshold_val} {unit}",
            delay_minutes=settings.get("escalation_delay_minutes", 5),
            color=color
        )

        success, err = send_smtp_email(settings, level1_recipients, subject, html_content)
        if success:
            storage_db.mark_level1_sent(alarm_id)
            print(f"[ALARM] Level 1 Email sent to: {level1_recipients}")
        else:
            print(f"[ALARM ERROR] Failed to send Level 1 email: {err}")

    def _escalation_watchdog_loop(self):
        """
        Background watchdog: Checks active Level 1 alarms. If an alarm remains unacknowledged
        and active past the escalation delay threshold, it escalates to Level 2.
        """
        while self.is_running:
            try:
                settings = storage_db.get_alarm_settings()
                if settings.get("is_enabled"):
                    delay_min = settings.get("escalation_delay_minutes", 5)
                    delay_sec = max(60, delay_min * 60)
                    now_epoch = int(time.time())

                    active_alarms = storage_db.get_active_alarms()
                    for a in active_alarms:
                        if a["stage"] == "LEVEL1":
                            # Check time elapsed since creation
                            created_t = time.strptime(a["created_at"], "%Y-%m-%d %H:%M:%S")
                            created_epoch = int(time.mktime(created_t))
                            elapsed = now_epoch - created_epoch

                            if elapsed >= delay_sec:
                                print(f"[ESCALATION] Escalating Alarm #{a['id']} for {a['device_name']} to LEVEL 2 (Elapsed: {elapsed//60} mins)")
                                storage_db.escalate_alarm_to_level2(a["id"])
                                threading.Thread(target=self._send_level2_alert, args=(a, settings), daemon=True).start()
            except Exception as e:
                print(f"[ESCALATION WATCHDOG ERROR] {e}")

            time.sleep(10.0) # Check every 10 seconds

    def _send_level2_alert(self, alarm: Dict[str, Any], settings: Dict[str, Any]):
        level2_recipients = [e.strip() for e in settings.get("level2_emails", "").split(",") if "@" in e]
        if not level2_recipients:
            return

        unit = "°C" if "TEMP" in alarm["alarm_type"] else "% RH"
        subject = f"🔥 [LEVEL 2 ESCALATION] URGENT: {alarm['device_name']} ({alarm.get('location')}) - {alarm['alarm_type']}"
        html_content = self._build_email_html(
            level="LEVEL 2 ESCALATION (Supervisor Alert)",
            dev_name=alarm["device_name"],
            dev_loc=alarm.get("location", "Main Area"),
            alarm_type=alarm["alarm_type"],
            breach_val=f"{alarm['breach_value']} {unit}",
            threshold_val=f"{alarm['threshold_value']} {unit}",
            delay_minutes=settings.get("escalation_delay_minutes", 5),
            color="#FF3838",
            is_escalated=True
        )

        success, err = send_smtp_email(settings, level2_recipients, subject, html_content)
        if success:
            print(f"[ALARM] Level 2 Escalation email sent to: {level2_recipients}")
        else:
            print(f"[ALARM ERROR] Failed to send Level 2 email: {err}")

    def _build_email_html(self, level: str, dev_name: str, dev_loc: str,
                          alarm_type: str, breach_val: str, threshold_val: str,
                          delay_minutes: int, color: str, is_escalated: bool = False) -> str:
        escalation_note = f"<p style='color: #ff3838; font-weight: bold;'>⚠️ This incident remained unacknowledged for more than {delay_minutes} minutes and has been escalated to senior supervisors.</p>" if is_escalated else f"<p style='color: #718096;'>If unacknowledged within {delay_minutes} minutes, this alarm will automatically escalate to Level 2 supervisors.</p>"

        return f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <style>
                body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f7fafc; margin: 0; padding: 20px; color: #2d3748; }}
                .card {{ max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 12px; border-top: 6px solid {color}; box-shadow: 0 4px 12px rgba(0,0,0,0.08); overflow: hidden; padding: 28px; }}
                .header {{ font-size: 20px; font-weight: 700; color: {color}; margin-bottom: 8px; }}
                .grid {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                .grid td {{ padding: 10px 12px; border-bottom: 1px solid #edf2f7; font-size: 14px; }}
                .grid td.label {{ font-weight: 600; color: #718096; width: 40%; }}
                .grid td.value {{ font-weight: 700; color: #1a202c; }}
                .breach {{ font-size: 18px; color: {color}; }}
                .footer {{ font-size: 12px; color: #a0aec0; text-align: center; margin-top: 24px; border-top: 1px solid #edf2f7; padding-top: 14px; }}
            </style>
        </head>
        <body>
            <div class="card">
                <div class="header">{level}</div>
                <p style="font-size: 15px; margin-top: 0;">An automated environmental threshold breach has been detected by the IoT monitoring system.</p>
                
                <table class="grid">
                    <tr><td class="label">Device Name:</td><td class="value">{dev_name}</td></tr>
                    <tr><td class="label">Location / Zone:</td><td class="value">{dev_loc}</td></tr>
                    <tr><td class="label">Alarm Condition:</td><td class="value" style="color: {color}; font-weight: bold;">{alarm_type.replace('_', ' ')}</td></tr>
                    <tr><td class="label">Current Reading:</td><td class="value breach">{breach_val}</td></tr>
                    <tr><td class="label">Configured Threshold:</td><td class="value">{threshold_val}</td></tr>
                    <tr><td class="label">Timestamp:</td><td class="value">{time.strftime("%Y-%m-%d %H:%M:%S")}</td></tr>
                </table>

                {escalation_note}

                <div class="footer">
                    ESP Wi-Fi & Modbus Multi-Device Monitoring Platform &bull; Automated Telemetry Service
                </div>
            </div>
        </body>
        </html>
        """


def send_smtp_email(settings: Dict[str, Any], recipients: List[str],
                    subject: str, html_body: str) -> Tuple[bool, str]:
    """
    Dispatches an HTML email through the configured SMTP server.
    """
    server_host = settings.get("smtp_server", "").strip()
    server_port = int(settings.get("smtp_port", 587))
    user = settings.get("smtp_user", "").strip()
    pwd = settings.get("smtp_password", "").strip()
    use_tls = bool(settings.get("smtp_use_tls", 1))
    sender = settings.get("sender_email", "").strip() or user or "iot-alerts@system.local"

    if not server_host:
        return False, "SMTP Server is not configured."

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"ESP IoT Monitor <{sender}>"
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(html_body, "html"))

    try:
        if server_port == 465:
            # SSL
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(server_host, server_port, context=context, timeout=10.0) as server:
                if user and pwd:
                    server.login(user, pwd)
                server.sendmail(sender, recipients, msg.as_string())
        else:
            # STARTTLS / Standard
            with smtplib.SMTP(server_host, server_port, timeout=10.0) as server:
                if use_tls:
                    context = ssl.create_default_context()
                    server.starttls(context=context)
                if user and pwd:
                    server.login(user, pwd)
                server.sendmail(sender, recipients, msg.as_string())
        return True, "Email dispatched successfully"
    except Exception as e:
        return False, str(e)
