"""
Comprehensive Backup & Weekly Compliance Report Engine
Supports:
1. Exporting full database backup files (.json / .db) and copying to custom online/cloud/network paths.
2. Generating weekly audit packages (.csv data logs + styled .pdf compliance report).
3. Automated weekly SMTP email dispatch with attachments and out-of-limit incident highlights.
4. In-app backup restore & historical trend loading into active SQLite database.
"""

import json
import os
import shutil
import smtplib
import ssl
import threading
import time
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Any, List, Optional, Tuple

import storage_db
import pdf_generator


class BackupEngine:
    def __init__(self):
        self.is_running = False
        self._scheduler_thread: Optional[threading.Thread] = None
        self.backup_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backups")
        os.makedirs(self.backup_dir, exist_ok=True)

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self._scheduler_thread = threading.Thread(target=self._weekly_watchdog_loop, daemon=True)
        self._scheduler_thread.start()
        print("[*] Automated Backup & Weekly Report Engine started.")

    def stop(self):
        self.is_running = False
        if self._scheduler_thread and self._scheduler_thread.is_alive():
            self._scheduler_thread.join(timeout=1.0)

    # --- Method 1: Backup File Export & Online/Network Path Copy ---

    def create_json_backup_file(self, target_folder: Optional[str] = None) -> Tuple[bool, str, str]:
        """
        Creates a timestamped JSON backup file containing all devices, thresholds,
        router profiles, telemetry history, and settings.
        Returns: (success, filepath, message)
        """
        try:
            data = storage_db.export_full_backup_dict()
            dest_dir = target_folder.strip() if target_folder and os.path.isdir(target_folder.strip()) else self.backup_dir
            os.makedirs(dest_dir, exist_ok=True)

            filename = f"thermosync_backup_{time.strftime('%Y%m%d_%H%M%S')}.json"
            filepath = os.path.join(dest_dir, filename)

            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)

            storage_db.update_last_backup_timestamp("last_backup_at")
            return True, filepath, f"Backup file created: {filename}"
        except Exception as e:
            return False, "", f"Failed to create backup file: {str(e)}"

    def copy_backup_to_online_path(self, online_path: Optional[str] = None) -> Tuple[bool, str, str]:
        """
        Generates a backup file and copies it to the configured online / cloud / network directory.
        """
        settings = storage_db.get_backup_settings()
        dest_path = (online_path or settings.get("online_path", "")).strip()

        if not dest_path:
            return False, "", "Online / Cloud path is not specified in backup settings."

        try:
            os.makedirs(dest_path, exist_ok=True)
        except Exception as e:
            return False, "", f"Cannot access or create target online directory '{dest_path}': {str(e)}"

        success, filepath, msg = self.create_json_backup_file(target_folder=dest_path)
        if success:
            return True, filepath, f"Backup successfully saved to online destination: {filepath}"
        return False, "", msg

    # --- Method 2: Weekly CSV & PDF Reports with Out-of-Limit Highlights ---

    def generate_weekly_csv(self, days: int = 7) -> str:
        """
        Generates CSV format string of telemetry data over the past X days with out-of-limit condition flag.
        """
        telemetry = storage_db.get_telemetry_history_range(
            start_epoch=int(time.time() - (days * 86400)),
            limit=50000
        )
        devices = storage_db.get_all_devices()
        dev_thresh = {d["id"]: d for d in devices}

        csv_lines = [
            "Timestamp,Device Name,Location,IP Address,Temperature (°C),Humidity (% RH),Status,Alert Details"
        ]

        for h in telemetry:
            did = h["device_id"]
            d_info = dev_thresh.get(did, {})
            t = h.get("temp_c")
            hum = h.get("hum_pct")
            ts = h.get("timestamp", "")
            d_name = h.get("device_name", d_info.get("name", "Unknown"))
            d_loc = h.get("location", d_info.get("location", "Main Area"))
            d_ip = h.get("ip", d_info.get("ip", "--"))

            # Check limits
            t_min = d_info.get("temp_min", 15.0)
            t_max = d_info.get("temp_max", 35.0)
            h_min = d_info.get("hum_min", 20.0)
            h_max = d_info.get("hum_max", 75.0)

            is_out = False
            details = []
            if t is not None:
                if t < t_min:
                    is_out = True
                    details.append(f"Low Temp {t:.1f}C (<{t_min}C)")
                elif t > t_max:
                    is_out = True
                    details.append(f"High Temp {t:.1f}C (>{t_max}C)")

            if hum is not None:
                if hum < h_min:
                    is_out = True
                    details.append(f"Low Hum {hum:.1f}% (<{h_min}%)")
                elif hum > h_max:
                    is_out = True
                    details.append(f"High Hum {hum:.1f}% (>{h_max}%)")

            status = "OUT_OF_LIMIT" if is_out else "NORMAL"
            detail_str = "; ".join(details) if details else "Within Limits"
            t_str = f"{t:.2f}" if t is not None else ""
            h_str = f"{hum:.2f}" if hum is not None else ""

            csv_lines.append(f'"{ts}","{d_name}","{d_loc}","{d_ip}",{t_str},{h_str},"{status}","{detail_str}"')

        return "\n".join(csv_lines)

    def generate_weekly_pdf(self, days: int = 7) -> bytes:
        """
        Generates formatted compliance PDF with KPI dashboard and highlighted out-of-limit incidents.
        """
        report_data = storage_db.get_weekly_report_data(days=days)
        app_settings = storage_db.get_app_settings()
        org_name = app_settings.get("org_name", "BRASSWORK INDUSTRIAL IOT")
        return pdf_generator.generate_weekly_pdf_report(report_data, company_title=org_name.upper())

    def send_weekly_email_package(self, recipient_override: Optional[str] = None, days: int = 7) -> Tuple[bool, str]:
        """
        Generates weekly .csv and .pdf packages, formats executive email brief with out-of-limit summary,
        and dispatches to configured email address via SMTP.
        """
        backup_settings = storage_db.get_backup_settings()
        alarm_settings = storage_db.get_alarm_settings()

        recipients_str = recipient_override or backup_settings.get("weekly_email_recipients", "")
        recipients = [e.strip() for e in recipients_str.split(",") if "@" in e]

        if not recipients:
            return False, "No valid email recipients defined in Backup Settings or test request."

        # Check SMTP configuration
        server_host = alarm_settings.get("smtp_server", "").strip()
        server_port = int(alarm_settings.get("smtp_port", 587))
        user = alarm_settings.get("smtp_user", "").strip()
        pwd = alarm_settings.get("smtp_password", "").strip()
        use_tls = bool(alarm_settings.get("smtp_use_tls", 1))
        sender = alarm_settings.get("sender_email", "").strip() or user or "iot-backups@system.local"

        if not server_host:
            return False, "SMTP Server is not configured. Please set SMTP host in '2-Level Escalation & SMTP' tab."

        # Generate report data and attachments
        report_data = storage_db.get_weekly_report_data(days=days)
        csv_content = self.generate_weekly_csv(days=days)
        pdf_content = self.generate_weekly_pdf(days=days)

        # Build Multipart Email
        msg = MIMEMultipart("mixed")
        now_date_str = time.strftime("%Y-%m-%d")
        total_out = report_data.get("total_out_of_limit_incidents", 0)
        status_emoji = "🚨" if total_out > 0 else "✅"
        msg["Subject"] = f"{status_emoji} [WEEKLY BACKUP & AUDIT] Environmental Summary ({now_date_str}) - {total_out} Out-of-Limit Incidents"
        msg["From"] = f"BRASSWORK IoT System <{sender}>"
        msg["To"] = ", ".join(recipients)

        # Email HTML Body
        html_body = self._build_weekly_email_html(report_data)
        msg.attach(MIMEText(html_body, "html"))

        # Attach CSV
        if backup_settings.get("include_csv", 1):
            csv_part = MIMEApplication(csv_content.encode("utf-8"), Name=f"thermosync_weekly_telemetry_{now_date_str}.csv")
            csv_part["Content-Disposition"] = f'attachment; filename="thermosync_weekly_telemetry_{now_date_str}.csv"'
            msg.attach(csv_part)

        # Attach PDF
        if backup_settings.get("include_pdf", 1):
            pdf_part = MIMEApplication(pdf_content, Name=f"thermosync_weekly_compliance_{now_date_str}.pdf")
            pdf_part["Content-Disposition"] = f'attachment; filename="thermosync_weekly_compliance_{now_date_str}.pdf"'
            msg.attach(pdf_part)

        # Dispatch via SMTP
        try:
            if server_port == 465:
                context = ssl.create_default_context()
                with smtplib.SMTP_SSL(server_host, server_port, context=context, timeout=15.0) as server:
                    if user and pwd:
                        server.login(user, pwd)
                    server.sendmail(sender, recipients, msg.as_string())
            else:
                with smtplib.SMTP(server_host, server_port, timeout=15.0) as server:
                    if use_tls:
                        context = ssl.create_default_context()
                        server.starttls(context=context)
                    if user and pwd:
                        server.login(user, pwd)
                    server.sendmail(sender, recipients, msg.as_string())

            storage_db.update_last_backup_timestamp("last_weekly_email_at")
            print(f"[BACKUP] Weekly backup email (.csv + .pdf) dispatched to: {recipients}")
            return True, f"Weekly backup email with .csv and .pdf successfully sent to {', '.join(recipients)}"
        except Exception as e:
            return False, f"SMTP delivery failed: {str(e)}"

    def _build_weekly_email_html(self, data: Dict[str, Any]) -> str:
        total_out = data.get("total_out_of_limit_incidents", 0)
        out_bg = "#FF4757" if total_out > 0 else "#00B894"
        out_text = f"{total_out} Out-of-Limit Incidents" if total_out > 0 else "100% Within Limit"

        device_rows = ""
        for d in data.get("device_summaries", []):
            d_out = d.get("out_of_limit_count", 0)
            out_style = "color: #ff4757; font-weight: bold;" if d_out > 0 else "color: #00b894;"
            t_min = f"{d['temp_min']:.1f}°" if d.get("temp_min") is not None else "--"
            t_avg = f"{d['temp_avg']:.1f}°" if d.get("temp_avg") is not None else "--"
            t_max = f"{d['temp_max']:.1f}°" if d.get("temp_max") is not None else "--"
            h_avg = f"{d['hum_avg']:.1f}%" if d.get("hum_avg") is not None else "--"

            device_rows += f"""
            <tr>
                <td style="padding: 8px 10px; border-bottom: 1px solid #edf2f7; font-weight: 600;">{d['name']}</td>
                <td style="padding: 8px 10px; border-bottom: 1px solid #edf2f7; color: #718096;">{d.get('location', 'Main Area')}</td>
                <td style="padding: 8px 10px; border-bottom: 1px solid #edf2f7;">{t_min} / {t_avg} / {t_max}</td>
                <td style="padding: 8px 10px; border-bottom: 1px solid #edf2f7;">{h_avg}</td>
                <td style="padding: 8px 10px; border-bottom: 1px solid #edf2f7; {out_style}">{d_out} breaches</td>
            </tr>
            """

        breach_section = ""
        out_records = data.get("out_of_limit_records", [])
        if out_records:
            breach_rows = ""
            for r in out_records[:15]: # Show top 15 in email
                breach_rows += f"""
                <tr style="background: #fff5f5;">
                    <td style="padding: 6px 10px; border-bottom: 1px solid #fed7d7; font-size: 12px; color: #718096;">{r['timestamp']}</td>
                    <td style="padding: 6px 10px; border-bottom: 1px solid #fed7d7; font-size: 12px; font-weight: bold; color: #c53030;">{r['device_name']}</td>
                    <td style="padding: 6px 10px; border-bottom: 1px solid #fed7d7; font-size: 12px; color: #c53030;">{r['details']}</td>
                </tr>
                """

            more_note = f"<p style='font-size: 11px; color: #718096; margin-top: 6px;'>Showing first 15 of {len(out_records)} out-of-limit breaches. Complete log available in attached .csv and .pdf reports.</p>" if len(out_records) > 15 else ""

            breach_section = f"""
            <div style="margin-top: 24px;">
                <h3 style="font-size: 14px; font-weight: 700; color: #c53030; margin-bottom: 8px;">🔴 Out-of-Limit Incidents Summary</h3>
                <table style="width: 100%; border-collapse: collapse; border: 1px solid #fed7d7; font-size: 13px;">
                    <thead>
                        <tr style="background: #feb2b2; text-align: left;">
                            <th style="padding: 6px 10px;">Timestamp</th>
                            <th style="padding: 6px 10px;">Device</th>
                            <th style="padding: 6px 10px;">Excursion Details</th>
                        </tr>
                    </thead>
                    <tbody>
                        {breach_rows}
                    </tbody>
                </table>
                {more_note}
            </div>
            """

        return f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <style>
                body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background-color: #f7fafc; margin: 0; padding: 20px; color: #2d3748; }}
                .card {{ max-width: 680px; margin: 0 auto; background: #ffffff; border-radius: 12px; border-top: 6px solid {out_bg}; box-shadow: 0 4px 12px rgba(0,0,0,0.08); padding: 28px; }}
                .header {{ font-size: 20px; font-weight: 800; color: #1a202c; margin-bottom: 4px; }}
                .badge {{ display: inline-block; padding: 4px 10px; border-radius: 12px; font-size: 12px; font-weight: bold; background: {out_bg}; color: #ffffff; }}
                .kpi-grid {{ display: table; width: 100%; margin: 20px 0; }}
                .kpi-cell {{ display: table-cell; width: 25%; text-align: center; background: #edf2f7; padding: 12px; border-radius: 8px; margin-right: 8px; }}
            </style>
        </head>
        <body>
            <div class="card">
                <div style="display: flex; justify-content: space-between; align-items: center;">
                    <div class="header">BRASSWORK Weekly Compliance & Telemetry Summary</div>
                </div>
                <div style="font-size: 13px; color: #718096; margin-bottom: 16px;">
                    Audit Window: <strong>{data.get('report_period')}</strong>
                </div>

                <div style="margin: 16px 0; padding: 12px 16px; background: #f7fafc; border: 1px solid #e2e8f0; border-radius: 8px;">
                    <div style="display: flex; justify-content: space-between; font-size: 13px;">
                        <span>Monitored Sensors: <strong>{data.get('total_devices', 0)}</strong></span>
                        <span>Total Data Points: <strong>{data.get('total_samples', 0):,}</strong></span>
                        <span>Compliance Rate: <strong>{data.get('overall_compliance_pct', 100):.1f}%</strong></span>
                        <span class="badge">{out_text}</span>
                    </div>
                </div>

                <h3 style="font-size: 14px; font-weight: 700; color: #2d3748; margin-top: 20px; margin-bottom: 8px;">Sensor Hardware Performance</h3>
                <table style="width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 16px;">
                    <thead>
                        <tr style="background: #edf2f7; text-align: left;">
                            <th style="padding: 8px 10px;">Device</th>
                            <th style="padding: 8px 10px;">Location</th>
                            <th style="padding: 8px 10px;">Temp (Min/Avg/Max)</th>
                            <th style="padding: 8px 10px;">Humidity (Avg)</th>
                            <th style="padding: 8px 10px;">Excursions</th>
                        </tr>
                    </thead>
                    <tbody>
                        {device_rows}
                    </tbody>
                </table>

                {breach_section}

                <div style="margin-top: 24px; padding: 12px; background: #ebf8ff; border: 1px solid #bee3f8; border-radius: 8px; font-size: 12px; color: #2b6cb0;">
                    📎 <strong>Attached Files:</strong> Detailed weekly telemetry dataset in <strong>.csv</strong> and formatted audit report in <strong>.pdf</strong> are attached for full operational records.
                </div>

                <div style="font-size: 11px; color: #a0aec0; text-align: center; margin-top: 24px; border-top: 1px solid #edf2f7; padding-top: 12px;">
                    BRASSWORK IoT Telemetry Platform &bull; Automated Multi-Device Compliance Daemon
                </div>
            </div>
        </body>
        </html>
        """

    # --- Method 3: Automated Weekly Scheduler Loop ---

    def _weekly_watchdog_loop(self):
        """
        Checks periodically whether the current day and time match the scheduled weekly backup window.
        """
        while self.is_running:
            try:
                settings = storage_db.get_backup_settings()
                if settings.get("weekly_email_enabled"):
                    target_day = settings.get("weekly_schedule_day", "Monday").strip().lower()
                    target_time = settings.get("weekly_schedule_time", "00:00").strip()

                    now = time.localtime()
                    current_day = time.strftime("%A", now).lower()
                    current_hm = time.strftime("%H:%M", now)

                    last_email = settings.get("last_weekly_email_at")
                    has_run_recently = False
                    if last_email:
                        try:
                            last_t = time.strptime(last_email, "%Y-%m-%d %H:%M:%S")
                            if time.time() - time.mktime(last_t) < 500000: # ~5.7 days
                                has_run_recently = True
                        except Exception:
                            pass

                    if current_day == target_day and current_hm == target_time and not has_run_recently:
                        print(f"[*] Triggering scheduled weekly backup email for {current_day} {current_hm}...")
                        self.send_weekly_email_package(days=7)

                # Also check if auto online path backup is enabled
                if settings.get("auto_path_backup") and settings.get("online_path"):
                    last_b = settings.get("last_backup_at")
                    has_backed_up = False
                    if last_b:
                        try:
                            last_b_t = time.strptime(last_b, "%Y-%m-%d %H:%M:%S")
                            if time.time() - time.mktime(last_b_t) < 86400: # Daily path backup
                                has_backed_up = True
                        except Exception:
                            pass
                    if not has_backed_up:
                        self.copy_backup_to_online_path()

            except Exception as e:
                print(f"[BACKUP WATCHDOG ERROR] {e}")

            time.sleep(45.0) # Check every 45s
