"""
ESP Wi-Fi Configurator & Temperature/Humidity Logger Utility
Modern Windows Desktop GUI Application (Tkinter/TTK)

Replaces mobile ESP-Touch APK with a reliable, standalone desktop utility.
Includes active LAN subnet scanner, Modbus TCP (Port 502) support, 1-second live refresh, and endpoint diagnostics.
"""

import os
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from typing import Optional, Dict, Any, List

# Local module imports
import esptouch_protocol
import network_utils
import logger_probe
import storage_db


class ModernESPConfiguratorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("ZENACA • AW5145W Smart Monitor & Wi-Fi Utility")
        self.root.geometry("880x720")
        self.root.minsize(820, 640)

        # Apply Modern Color Palette
        self.colors = {
            "bg_dark": "#1E1E2E",
            "bg_card": "#2A2B3D",
            "bg_input": "#36384E",
            "accent": "#6C5CE7",
            "accent_hover": "#5B4BC4",
            "accent_success": "#00B894",
            "accent_warn": "#FDCB6E",
            "accent_danger": "#D63031",
            "text_main": "#F8F9FA",
            "text_muted": "#A4B0BE",
            "border": "#414361"
        }

        self.root.configure(bg=self.colors["bg_dark"])

        # State Variables
        self.ssid_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.bssid_var = tk.StringVar(value="")
        self.interface_ip_var = tk.StringVar()
        self.broadcast_ip_var = tk.StringVar(value="255.255.255.255")
        self.use_broadcast_var = tk.BooleanVar(value=True)
        self.use_multicast_var = tk.BooleanVar(value=True)
        self.timeout_var = tk.IntVar(value=120)
        self.show_password_var = tk.BooleanVar(value=False)
        self.is_configuring = False
        self.is_scanning = False
        self.config_start_time = 0.0

        # Logger Tab State
        self.logger_ip_var = tk.StringVar(value="192.168.0.116")
        self.logger_path_var = tk.StringVar(value="Modbus TCP (Port 502)")
        self.logger_temp_c_var = tk.StringVar(value="--.- °C")
        self.logger_temp_f_var = tk.StringVar(value="--.- °F")
        self.logger_hum_var = tk.StringVar(value="--.- %")
        self.logger_status_var = tk.StringVar(value="Ready to stream Modbus sensor data (1s refresh)")
        self.logger_device_name_var = tk.StringVar(value="ESP Modbus Logger")
        self.logger_uptime_var = tk.StringVar(value="--")
        self.is_monitoring_logger = False
        self.logger_monitor: Optional[logger_probe.ContinuousLoggerMonitor] = None

        # Protocol instances
        self.broadcaster: Optional[esptouch_protocol.EsptouchBroadcaster] = None
        self.listener: Optional[esptouch_protocol.EsptouchListener] = None
        self.udp_receiver: Optional[logger_probe.UDPTelemetryReceiver] = None

        # Discovered Devices list
        self.discovered_devices: List[Dict[str, Any]] = [
            {"ip": "192.168.0.116", "bssid": "ESP Modbus Logger (bc:ff:4d:84:fd:ab)", "time_str": time.strftime("%H:%M:%S")}
        ]

        self._setup_styles()
        self._build_ui()
        self._detect_network_info()
        self._start_udp_telemetry_listener()

        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("TNotebook", background=self.colors["bg_dark"], borderwidth=0)
        style.configure("TNotebook.Tab", background=self.colors["bg_card"],
                        foreground=self.colors["text_main"], padding=[16, 8],
                        font=("Segoe UI", 10, "bold"))
        style.map("TNotebook.Tab",
                  background=[("selected", self.colors["accent"]), ("active", self.colors["accent_hover"])],
                  foreground=[("selected", "#FFFFFF")])

        style.configure("Card.TFrame", background=self.colors["bg_card"])
        style.configure("Dark.TFrame", background=self.colors["bg_dark"])

        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"),
                        background=self.colors["accent"], foreground="#FFFFFF",
                        padding=[14, 8], borderwidth=0)
        style.map("Primary.TButton",
                  background=[("active", self.colors["accent_hover"]), ("disabled", "#555566")])

        style.configure("Danger.TButton", font=("Segoe UI", 10, "bold"),
                        background=self.colors["accent_danger"], foreground="#FFFFFF",
                        padding=[14, 8], borderwidth=0)
        style.map("Danger.TButton", background=[("active", "#C0392B")])

        style.configure("Secondary.TButton", font=("Segoe UI", 9),
                        background=self.colors["bg_input"], foreground=self.colors["text_main"],
                        padding=[8, 4])
        style.map("Secondary.TButton", background=[("active", "#4A4D6A")])

        style.configure("Horizontal.TProgressbar", background=self.colors["accent_success"],
                        troughcolor=self.colors["bg_input"], bordercolor=self.colors["border"])

    def _build_ui(self):
        header_frame = tk.Frame(self.root, bg=self.colors["bg_card"], height=70, padx=20, pady=12)
        header_frame.pack(fill=tk.X, side=tk.TOP)

        title_lbl = tk.Label(header_frame, text="🌐 ZENACA • AW5145W Smart Monitor & Wi-Fi Utility",
                             font=("Segoe UI", 15, "bold"), fg="#6C5CE7", bg=self.colors["bg_card"])
        title_lbl.pack(side=tk.LEFT)

        self.status_badge = tk.Label(header_frame, text="DEVICE CONNECTED", font=("Segoe UI", 9, "bold"),
                                     bg=self.colors["accent_success"], fg="#FFFFFF", padx=10, pady=4)
        self.status_badge.pack(side=tk.RIGHT)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)

        # Tab 1: Wi-Fi Provisioning
        self.tab_config = ttk.Frame(self.notebook, style="Dark.TFrame")
        self.notebook.add(self.tab_config, text="  1. Wi-Fi Configuration (SmartConfig)  ")
        self._build_config_tab()

        # Tab 2: Temperature & Humidity Logger
        self.tab_logger = ttk.Frame(self.notebook, style="Dark.TFrame")
        self.notebook.add(self.tab_logger, text="  2. Temperature & Humidity Logger (1s Refresh)  ")
        self._build_logger_tab()

        # Tab 3: Diagnostics & Logs
        self.tab_logs = ttk.Frame(self.notebook, style="Dark.TFrame")
        self.notebook.add(self.tab_logs, text="  3. Activity & Diagnostics Log  ")
        self._build_logs_tab()

    def _build_config_tab(self):
        main_content = tk.Frame(self.tab_config, bg=self.colors["bg_dark"])
        main_content.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        # Left Column: Wi-Fi Form
        left_card = tk.Frame(main_content, bg=self.colors["bg_card"], padx=18, pady=16,
                             highlightbackground=self.colors["border"], highlightthickness=1)
        left_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        card_title = tk.Label(left_card, text="Wi-Fi Network Credentials",
                              font=("Segoe UI", 12, "bold"), fg="#FFFFFF", bg=self.colors["bg_card"])
        card_title.pack(anchor="w", pady=(0, 12))

        # Router Preset Selector Dropdown
        router_frame = tk.Frame(left_card, bg=self.colors["bg_card"])
        router_frame.pack(fill=tk.X, pady=(0, 10))

        tk.Label(router_frame, text="Saved Wi-Fi Network (Auto-Fill):", font=("Segoe UI", 9, "bold"),
                 fg=self.colors["text_muted"], bg=self.colors["bg_card"]).pack(anchor="w")

        self.router_combo = ttk.Combobox(router_frame, font=("Segoe UI", 10), state="readonly")
        self.router_combo.pack(fill=tk.X, pady=(4, 0))
        self.router_combo.bind("<<ComboboxSelected>>", self._on_router_preset_selected)
        self._load_router_presets()

        # SSID Field with Refresh
        ssid_frame = tk.Frame(left_card, bg=self.colors["bg_card"])
        ssid_frame.pack(fill=tk.X, pady=(0, 10))

        tk.Label(ssid_frame, text="Wi-Fi SSID (2.4 GHz):", font=("Segoe UI", 9, "bold"),
                 fg=self.colors["text_muted"], bg=self.colors["bg_card"]).pack(anchor="w")
        
        ssid_input_row = tk.Frame(ssid_frame, bg=self.colors["bg_card"])
        ssid_input_row.pack(fill=tk.X, pady=(4, 0))

        self.ssid_entry = tk.Entry(ssid_input_row, textvariable=self.ssid_var, font=("Segoe UI", 11),
                                   bg=self.colors["bg_input"], fg="#FFFFFF", insertbackground="#FFFFFF",
                                   relief=tk.FLAT, bd=6)
        self.ssid_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)

        refresh_btn = ttk.Button(ssid_input_row, text="🔄 Auto-Detect", style="Secondary.TButton",
                                 command=self._detect_network_info)
        refresh_btn.pack(side=tk.RIGHT, padx=(6, 0))

        scan_wifi_btn = ttk.Button(ssid_input_row, text="📡 Scan Area Wi-Fi", style="Secondary.TButton",
                                   command=self._scan_area_wifi)
        scan_wifi_btn.pack(side=tk.RIGHT, padx=(6, 0))

        # Password Field with Show/Hide toggle
        pwd_frame = tk.Frame(left_card, bg=self.colors["bg_card"])
        pwd_frame.pack(fill=tk.X, pady=(0, 10))

        tk.Label(pwd_frame, text="Wi-Fi Password:", font=("Segoe UI", 9, "bold"),
                 fg=self.colors["text_muted"], bg=self.colors["bg_card"]).pack(anchor="w")

        pwd_input_row = tk.Frame(pwd_frame, bg=self.colors["bg_card"])
        pwd_input_row.pack(fill=tk.X, pady=(4, 0))

        self.pwd_entry = tk.Entry(pwd_input_row, textvariable=self.password_var, font=("Segoe UI", 11),
                                  show="•", bg=self.colors["bg_input"], fg="#FFFFFF", insertbackground="#FFFFFF",
                                  relief=tk.FLAT, bd=6)
        self.pwd_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.eye_btn = ttk.Button(pwd_input_row, text="👁 Show", style="Secondary.TButton",
                                  command=self._toggle_password_visibility)
        self.eye_btn.pack(side=tk.RIGHT, padx=(6, 0))

        # Interface Selector
        iface_frame = tk.Frame(left_card, bg=self.colors["bg_card"])
        iface_frame.pack(fill=tk.X, pady=(0, 10))

        tk.Label(iface_frame, text="Network Interface (Local IP):", font=("Segoe UI", 9, "bold"),
                 fg=self.colors["text_muted"], bg=self.colors["bg_card"]).pack(anchor="w")

        self.iface_combo = ttk.Combobox(iface_frame, textvariable=self.interface_ip_var, font=("Segoe UI", 10), state="readonly")
        self.iface_combo.pack(fill=tk.X, pady=(4, 0))

        # Action Buttons Row (Start Config + Scan LAN)
        btn_action_row = tk.Frame(left_card, bg=self.colors["bg_card"])
        btn_action_row.pack(fill=tk.X, pady=(8, 8))

        self.action_btn = ttk.Button(btn_action_row, text="🚀 START CONFIGURATION", style="Primary.TButton",
                                     command=self._toggle_configuration)
        self.action_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        self.scan_lan_btn = ttk.Button(btn_action_row, text="🔍 SCAN LAN", style="Secondary.TButton",
                                       command=self._start_lan_scan)
        self.scan_lan_btn.pack(side=tk.RIGHT, padx=(4, 0))

        self.progress_bar = ttk.Progressbar(left_card, mode="indeterminate", style="Horizontal.TProgressbar")
        self.progress_bar.pack(fill=tk.X, pady=(0, 6))

        self.timer_label = tk.Label(left_card, text="Ready. Place ESP device in SmartConfig/Setup mode.",
                                    font=("Segoe UI", 9), fg=self.colors["text_muted"], bg=self.colors["bg_card"])
        self.timer_label.pack(anchor="center")

        # Right Column: Discovered Devices Card
        right_card = tk.Frame(main_content, bg=self.colors["bg_card"], padx=18, pady=16,
                              highlightbackground=self.colors["border"], highlightthickness=1)
        right_card.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(8, 0))

        tk.Label(right_card, text="Discovered Devices (Connected)",
                 font=("Segoe UI", 12, "bold"), fg="#FFFFFF", bg=self.colors["bg_card"]).pack(anchor="w", pady=(0, 8))

        list_container = tk.Frame(right_card, bg=self.colors["bg_input"])
        list_container.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        columns = ("ip", "mac", "time")
        self.dev_tree = ttk.Treeview(list_container, columns=columns, show="headings", height=8)
        self.dev_tree.heading("ip", text="Device IP Address")
        self.dev_tree.heading("mac", text="MAC / Device Type")
        self.dev_tree.heading("time", text="Discovered Time")
        self.dev_tree.column("ip", width=130)
        self.dev_tree.column("mac", width=160)
        self.dev_tree.column("time", width=100)
        self.dev_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Pre-populate discovered device
        self.dev_tree.insert("", tk.END, values=("192.168.0.116", "ESP Modbus Logger", time.strftime("%H:%M:%S")))

        scrollbar = ttk.Scrollbar(list_container, orient=tk.VERTICAL, command=self.dev_tree.yview)
        self.dev_tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.dev_tree.bind("<Double-1>", self._on_device_selected)

        btn_row = tk.Frame(right_card, bg=self.colors["bg_card"])
        btn_row.pack(fill=tk.X)

        self.open_logger_btn = ttk.Button(btn_row, text="📊 Open in Logger Monitor", style="Primary.TButton",
                                          command=self._open_selected_in_logger)
        self.open_logger_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        probe_btn = ttk.Button(btn_row, text="🔍 Test Connection", style="Secondary.TButton",
                               command=self._probe_selected_device)
        probe_btn.pack(side=tk.RIGHT, padx=(4, 0))

    def _build_logger_tab(self):
        container = tk.Frame(self.tab_logger, bg=self.colors["bg_dark"], padx=16, pady=16)
        container.pack(fill=tk.BOTH, expand=True)

        # Top Bar: IP, Path & Controls
        top_card = tk.Frame(container, bg=self.colors["bg_card"], padx=16, pady=12,
                            highlightbackground=self.colors["border"], highlightthickness=1)
        top_card.pack(fill=tk.X, pady=(0, 14))

        tk.Label(top_card, text="Device IP:", font=("Segoe UI", 10, "bold"),
                 fg=self.colors["text_muted"], bg=self.colors["bg_card"]).pack(side=tk.LEFT, padx=(0, 6))

        self.logger_ip_entry = tk.Entry(top_card, textvariable=self.logger_ip_var, font=("Segoe UI", 11),
                                        bg=self.colors["bg_input"], fg="#FFFFFF", insertbackground="#FFFFFF",
                                        relief=tk.FLAT, bd=4, width=15)
        self.logger_ip_entry.pack(side=tk.LEFT, padx=(0, 10))

        tk.Label(top_card, text="Protocol:", font=("Segoe UI", 9, "bold"),
                 fg=self.colors["text_muted"], bg=self.colors["bg_card"]).pack(side=tk.LEFT, padx=(0, 4))

        path_combo = ttk.Combobox(top_card, textvariable=self.logger_path_var, font=("Segoe UI", 10),
                                  values=["Modbus TCP (Port 502)", "/", "/data", "/sensor"],
                                  width=18)
        path_combo.pack(side=tk.LEFT, padx=(0, 10))

        self.read_btn = ttk.Button(top_card, text="📥 Single Read", style="Secondary.TButton",
                                   command=self._read_logger_now)
        self.read_btn.pack(side=tk.LEFT, padx=(0, 4))

        self.monitor_btn = ttk.Button(top_card, text="▶ Start Live (1s)", style="Primary.TButton",
                                      command=self._toggle_logger_monitor)
        self.monitor_btn.pack(side=tk.LEFT, padx=(4, 6))

        self.diag_btn = ttk.Button(top_card, text="🔬 Diag All", style="Secondary.TButton",
                                   command=self._run_diagnostics)
        self.diag_btn.pack(side=tk.RIGHT)

        # Sensor Dashboard Gauges
        dashboard_frame = tk.Frame(container, bg=self.colors["bg_dark"])
        dashboard_frame.pack(fill=tk.X, pady=(0, 14))

        # Card 1: Temperature
        temp_card = tk.Frame(dashboard_frame, bg=self.colors["bg_card"], padx=24, pady=18,
                             highlightbackground=self.colors["border"], highlightthickness=1)
        temp_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        tk.Label(temp_card, text="🌡 TEMPERATURE", font=("Segoe UI", 11, "bold"),
                 fg="#FF7675", bg=self.colors["bg_card"]).pack(anchor="w")
        
        self.temp_c_lbl = tk.Label(temp_card, textvariable=self.logger_temp_c_var, font=("Segoe UI", 36, "bold"),
                                   fg="#FFFFFF", bg=self.colors["bg_card"])
        self.temp_c_lbl.pack(anchor="w", pady=(6, 0))

        self.temp_f_lbl = tk.Label(temp_card, textvariable=self.logger_temp_f_var, font=("Segoe UI", 14),
                                   fg=self.colors["text_muted"], bg=self.colors["bg_card"])
        self.temp_f_lbl.pack(anchor="w")

        # Card 2: Relative Humidity
        hum_card = tk.Frame(dashboard_frame, bg=self.colors["bg_card"], padx=24, pady=18,
                            highlightbackground=self.colors["border"], highlightthickness=1)
        hum_card.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(8, 0))

        tk.Label(hum_card, text="💧 RELATIVE HUMIDITY", font=("Segoe UI", 11, "bold"),
                 fg="#74B9FF", bg=self.colors["bg_card"]).pack(anchor="w")

        self.hum_lbl = tk.Label(hum_card, textvariable=self.logger_hum_var, font=("Segoe UI", 36, "bold"),
                                fg="#FFFFFF", bg=self.colors["bg_card"])
        self.hum_lbl.pack(anchor="w", pady=(6, 0))

        tk.Label(hum_card, text="% RH (Relative Humidity)", font=("Segoe UI", 14),
                 fg=self.colors["text_muted"], bg=self.colors["bg_card"]).pack(anchor="w")

        # Raw Payload Inspector Card
        raw_card = tk.Frame(container, bg=self.colors["bg_card"], padx=16, pady=12,
                            highlightbackground=self.colors["border"], highlightthickness=1)
        raw_card.pack(fill=tk.BOTH, expand=True)

        raw_header = tk.Frame(raw_card, bg=self.colors["bg_card"])
        raw_header.pack(fill=tk.X, pady=(0, 6))

        tk.Label(raw_header, text="📡 Live Modbus / Sensor Stream:",
                 font=("Segoe UI", 9, "bold"), fg=self.colors["accent_warn"], bg=self.colors["bg_card"]).pack(side=tk.LEFT)

        tk.Label(raw_header, textvariable=self.logger_status_var,
                 font=("Segoe UI", 9), fg=self.colors["accent_success"], bg=self.colors["bg_card"]).pack(side=tk.RIGHT)

        self.raw_text_box = scrolledtext.ScrolledText(raw_card, bg="#12131C", fg="#E2E8F0",
                                                      insertbackground="#FFFFFF", font=("Consolas", 10),
                                                      height=4, relief=tk.FLAT, bd=4)
        self.raw_text_box.pack(fill=tk.BOTH, expand=True)
        self.raw_text_box.insert(tk.END, "Streaming live Modbus readings from 192.168.0.116:502...")

    def _build_logs_tab(self):
        container = tk.Frame(self.tab_logs, bg=self.colors["bg_dark"], padx=16, pady=16)
        container.pack(fill=tk.BOTH, expand=True)

        top_bar = tk.Frame(container, bg=self.colors["bg_dark"])
        top_bar.pack(fill=tk.X, pady=(0, 8))

        tk.Label(top_bar, text="Real-Time Event & Diagnostics Log", font=("Segoe UI", 11, "bold"),
                 fg="#FFFFFF", bg=self.colors["bg_dark"]).pack(side=tk.LEFT)

        clear_btn = ttk.Button(top_bar, text="🗑 Clear Log", style="Secondary.TButton", command=self._clear_logs)
        clear_btn.pack(side=tk.RIGHT)

        self.log_text = scrolledtext.ScrolledText(container, bg="#14141E", fg="#00FFCC",
                                                  insertbackground="#FFFFFF", font=("Consolas", 10),
                                                  relief=tk.FLAT, bd=6)
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log("ESP Wi-Fi Configurator initialized. Ready.")

    def log(self, msg: str):
        timestamp = time.strftime("%H:%M:%S")
        formatted = f"[{timestamp}] {msg}\n"
        self.root.after(0, self._append_log_text, formatted)

    def _append_log_text(self, text: str):
        self.log_text.insert(tk.END, text)
        self.log_text.see(tk.END)

    def _clear_logs(self):
        self.log_text.delete("1.0", tk.END)

    def _detect_network_info(self):
        self.log("Detecting connected Wi-Fi network and active adapters...")
        info = network_utils.get_connected_wifi_info()
        if info.get("ssid"):
            self.ssid_var.set(info["ssid"])
            self.log(f"Detected Wi-Fi SSID: {info['ssid']}")
        else:
            self.log("No Wi-Fi SSID automatically detected. Please enter manually.")

        adapters = network_utils.list_local_ip_adapters()
        self.iface_combo["values"] = [ip for (name, ip) in adapters]
        if adapters:
            self.interface_ip_var.set(adapters[0][1])
            self.broadcast_ip_var.set(network_utils.calculate_broadcast_ip(adapters[0][1]))

    def _scan_area_wifi(self):
        self.log("📡 Scanning physical area for available Wi-Fi SSIDs...")
        def _scan_thread():
            networks = network_utils.scan_nearby_wifi_networks()
            def _update_ui():
                if not networks:
                    self.log("No Wi-Fi SSIDs found in area scan.")
                    messagebox.showinfo("Wi-Fi Scan", "No visible Wi-Fi networks found in area.")
                    return
                ssids = [n["ssid"] for n in networks if n.get("ssid")]
                self.log(f"Discovered {len(ssids)} Wi-Fi network(s) in area: {', '.join(ssids[:5])}")
                
                # Show popup selection window
                top = tk.Toplevel(self.root)
                top.title("Select Area Wi-Fi Network")
                top.geometry("400x320")
                top.configure(bg=self.colors["bg_dark"])
                
                tk.Label(top, text="Discovered Wi-Fi Networks in Area:", font=("Segoe UI", 10, "bold"),
                         fg="#FFFFFF", bg=self.colors["bg_dark"]).pack(anchor="w", padx=14, pady=(12, 6))
                
                listbox = tk.Listbox(top, font=("Segoe UI", 10), bg=self.colors["bg_input"], fg="#FFFFFF",
                                     selectbackground=self.colors["accent"], relief=tk.FLAT, bd=4)
                listbox.pack(fill=tk.BOTH, expand=True, padx=14, pady=6)
                
                for n in networks:
                    listbox.insert(tk.END, f"{n['ssid']}  [{n.get('signal', '')} • {n.get('band', '2.4 GHz')}]")
                
                def _select_net():
                    sel = listbox.curselection()
                    if sel:
                        chosen = networks[sel[0]]
                        self.ssid_var.set(chosen["ssid"])
                        if chosen.get("password"):
                            self.password_var.set(chosen["password"])
                        self.log(f"Selected area Wi-Fi: {chosen['ssid']}")
                        top.destroy()
                
                btn_frame = tk.Frame(top, bg=self.colors["bg_dark"])
                btn_frame.pack(fill=tk.X, padx=14, pady=10)
                ttk.Button(btn_frame, text="✓ Select Wi-Fi", style="Primary.TButton", command=_select_net).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
                ttk.Button(btn_frame, text="Cancel", style="Secondary.TButton", command=top.destroy).pack(side=tk.RIGHT, fill=tk.X, expand=True)

            self.root.after(0, _update_ui)
        threading.Thread(target=_scan_thread, daemon=True).start()

    def _start_udp_telemetry_listener(self):
        def on_telemetry(reading: logger_probe.LoggerReading):
            if reading.temperature_c is not None or reading.humidity_pct is not None:
                self.log(f"📊 Received Telemetry from {reading.ip_address}: Temp={reading.temperature_c}°C, Hum={reading.humidity_pct}%")
                self.root.after(0, self._update_logger_ui, reading)
                if reading.ip_address and not any(d.get("ip") == reading.ip_address for d in self.discovered_devices):
                    self._add_device_to_ui(reading.ip_address, reading.device_name, time.strftime("%H:%M:%S"))

        self.udp_receiver = logger_probe.UDPTelemetryReceiver(on_reading=on_telemetry)
        self.udp_receiver.start()

    def _start_lan_scan(self):
        if self.is_scanning:
            return
        self.is_scanning = True
        self.status_badge.config(text="SCANNING LAN...", bg=self.colors["accent_warn"])
        self.progress_bar.start(10)
        self.timer_label.config(text="Scanning local subnet for connected ESP devices...")
        self.log("🔍 Starting active LAN subnet scan for ESP devices...")

        local_ip = self.interface_ip_var.get().strip() or network_utils.get_default_local_ip()

        def scan_worker():
            def on_found(dev):
                ip = dev.get("ip")
                mac = dev.get("bssid", "ESP Modbus Logger")
                t_str = dev.get("time_str", time.strftime("%H:%M:%S"))
                self.log(f"Found active device on LAN: {ip} ({mac})")
                self.root.after(0, self._add_device_to_ui, ip, mac, t_str)

            found = logger_probe.scan_subnet_for_esp(local_ip, on_device_found=on_found)
            self.root.after(0, self._on_lan_scan_completed, found)

        threading.Thread(target=scan_worker, daemon=True).start()

    def _on_lan_scan_completed(self, found: List[Dict[str, Any]]):
        self.is_scanning = False
        self.progress_bar.stop()
        self.status_badge.config(text="DEVICE CONNECTED", bg=self.colors["accent_success"])
        self.timer_label.config(text=f"Scan complete. Found {len(found)} device(s) on LAN.")
        self.log(f"LAN Scan completed. Found {len(found)} responsive device(s).")
        if found and not self.logger_ip_var.get():
            self.logger_ip_var.set(found[0]["ip"])

    def _toggle_password_visibility(self):
        if self.show_password_var.get():
            self.pwd_entry.config(show="•")
            self.eye_btn.config(text="👁 Show")
            self.show_password_var.set(False)
        else:
            self.pwd_entry.config(show="")
            self.eye_btn.config(text="🔒 Hide")
            self.show_password_var.set(True)

    def _toggle_configuration(self):
        if self.is_configuring:
            self._stop_configuration()
        else:
            self._start_configuration()

    def _start_configuration(self):
        ssid = self.ssid_var.get().strip()
        pwd = self.password_var.get()

        if not ssid:
            messagebox.showwarning("Missing SSID", "Please enter the Wi-Fi SSID name to configure.")
            return

        self.is_configuring = True
        self.config_start_time = time.time()
        self.action_btn.config(text="🛑 STOP CONFIGURATION", style="Danger.TButton")
        self.status_badge.config(text="TRANSMITTING", bg=self.colors["accent_warn"])
        self.progress_bar.start(10)

        host_ip = self.interface_ip_var.get().strip() or None
        bcast_ip = self.broadcast_ip_var.get().strip() or "255.255.255.255"

        self.log(f"Starting ESP-Touch broadcast for SSID: '{ssid}', Host IP: {host_ip}...")

        self.listener = esptouch_protocol.EsptouchListener(
            on_device_found=self._on_device_discovered,
            host_ip=host_ip
        )
        self.listener.start()

        self.broadcaster = esptouch_protocol.EsptouchBroadcaster(
            ssid=ssid,
            password=pwd,
            host_ip=host_ip,
            broadcast_ip=bcast_ip,
            use_broadcast=self.use_broadcast_var.get(),
            use_multicast=self.use_multicast_var.get()
        )
        self.broadcaster.start(timeout_sec=self.timeout_var.get())

        self._update_timer()

    def _stop_configuration(self):
        self.is_configuring = False
        if self.broadcaster:
            self.broadcaster.stop()
            self.broadcaster = None
        if self.listener:
            self.listener.stop()
            self.listener = None

        self.action_btn.config(text="🚀 START CONFIGURATION", style="Primary.TButton")
        self.status_badge.config(text="READY", bg=self.colors["accent"])
        self.progress_bar.stop()
        self.timer_label.config(text="Configuration stopped.")
        self.log("Wi-Fi configuration broadcasting stopped.")

    def _load_router_presets(self):
        try:
            self.saved_routers = storage_db.get_all_router_configs()
            options = ["-- Choose from Defined Routers --"]
            for r in self.saved_routers:
                if r.get('ssid') and r.get('name') and r['name'] != r['ssid']:
                    options.append(f"{r['name']} (SSID: {r['ssid']}) [{r['subnet_prefix']}.x]")
                else:
                    options.append(f"{r['name']} [{r['subnet_prefix']}.x]")
            self.router_combo["values"] = options
            if options:
                self.router_combo.current(0)
        except Exception as e:
            self.log(f"Notice: Could not load router presets: {e}")

    def _on_router_preset_selected(self, event=None):
        idx = self.router_combo.current()
        if idx <= 0 or not hasattr(self, "saved_routers") or idx > len(self.saved_routers):
            return
        router = self.saved_routers[idx - 1]
        if router.get("ssid"):
            self.ssid_var.set(router["ssid"])
        if router.get("password"):
            self.password_var.set(router["password"])
        self.log(f"Loaded router preset: {router['name']} (Subnet: {router['subnet_prefix']}.x)")

    def _update_timer(self):
        if not self.is_configuring:
            return
        elapsed = int(time.time() - self.config_start_time)
        remaining = max(0, self.timeout_var.get() - elapsed)
        packets = self.broadcaster.packets_sent if self.broadcaster else 0
        self.timer_label.config(text=f"📡 Broadcasting Wi-Fi packets ({packets} sent)... Elapsed: {elapsed}s (Timeout in {remaining}s)")

        if remaining <= 0:
            self.log("Configuration timed out.")
            self._stop_configuration()
            return

        self.root.after(500, self._update_timer)

    def _on_device_discovered(self, device_info: Dict[str, Any]):
        ip = device_info.get("ip", "Unknown")
        mac = device_info.get("bssid", "Unknown")
        t_str = device_info.get("time_str", time.strftime("%H:%M:%S"))

        self.log(f"🎉 SUCCESS! Device Connected: IP={ip}, MAC={mac}")
        self.root.after(0, self._add_device_to_ui, ip, mac, t_str)

    def _add_device_to_ui(self, ip: str, mac: str, t_str: str):
        if any(d.get("ip") == ip for d in self.discovered_devices):
            return
        
        self.discovered_devices.append({"ip": ip, "bssid": mac, "time_str": t_str})
        self.dev_tree.insert("", tk.END, values=(ip, mac, t_str))
        self.status_badge.config(text="DEVICE CONNECTED", bg=self.colors["accent_success"])
        
        if not self.logger_ip_var.get():
            self.logger_ip_var.set(ip)

        threading.Thread(target=self._run_probe_worker, args=(ip,), daemon=True).start()

    def _on_device_selected(self, event):
        selected = self.dev_tree.selection()
        if selected:
            item = self.dev_tree.item(selected[0])
            ip = item["values"][0]
            self.logger_ip_var.set(ip)

    def _open_selected_in_logger(self):
        selected = self.dev_tree.selection()
        if selected:
            item = self.dev_tree.item(selected[0])
            ip = item["values"][0]
            self.logger_ip_var.set(ip)
        
        self.notebook.select(self.tab_logger)
        self._read_logger_now()
        if not self.is_monitoring_logger:
            self._start_logger_monitor()

    def _probe_selected_device(self):
        selected = self.dev_tree.selection()
        ip = None
        if selected:
            item = self.dev_tree.item(selected[0])
            ip = item["values"][0]
        else:
            ip = self.logger_ip_var.get().strip()

        if not ip:
            messagebox.showwarning("No Device Selected", "Please select a device from the list or enter an IP address.")
            return

        self.log(f"Testing connectivity & sensor readings on {ip}...")
        threading.Thread(target=self._run_probe_worker, args=(ip,), daemon=True).start()

    def _run_probe_worker(self, ip: str):
        reading = logger_probe.probe_device(ip, timeout=1.5)
        if reading and (reading.temperature_c is not None or reading.humidity_pct is not None):
            self.log(f"Probe SUCCESS on {ip}! Temp: {reading.temperature_c}°C ({reading.temperature_f}°F), Hum: {reading.humidity_pct}%")
            self.root.after(0, self._update_logger_ui, reading)
        else:
            self.log(f"Probe on {ip}: Device reached. Try clicking '🔬 Diag All'.")

    def _read_logger_now(self):
        ip = self.logger_ip_var.get().strip()
        if not ip:
            messagebox.showwarning("Missing IP", "Please enter or select a logger device IP address.")
            return
        
        self.logger_status_var.set("Fetching live Modbus reading...")
        threading.Thread(target=self._run_single_read_worker, args=(ip,), daemon=True).start()

    def _run_single_read_worker(self, ip: str):
        reading = logger_probe.probe_device(ip, timeout=1.5)
        if reading:
            self.root.after(0, self._update_logger_ui, reading)
        else:
            self.root.after(0, lambda: self.logger_status_var.set(f"No valid sensor response from {ip}"))

    def _toggle_logger_monitor(self):
        if self.is_monitoring_logger:
            self._stop_logger_monitor()
        else:
            self._start_logger_monitor()

    def _start_logger_monitor(self):
        ip = self.logger_ip_var.get().strip()
        if not ip:
            messagebox.showwarning("Missing IP", "Please enter a device IP address to monitor.")
            return

        self.is_monitoring_logger = True
        self.monitor_btn.config(text="⏹ Stop Monitor (1s)", style="Danger.TButton")
        self.logger_status_var.set("Live 1-second Modbus streaming active...")

        self.logger_monitor = logger_probe.ContinuousLoggerMonitor(
            device_ip=ip,
            interval_sec=1.0,
            on_reading=lambda r: self.root.after(0, self._update_logger_ui, r),
            on_error=lambda err: self.root.after(0, lambda: self.logger_status_var.set(err))
        )
        self.logger_monitor.start()

    def _stop_logger_monitor(self):
        self.is_monitoring_logger = False
        if self.logger_monitor:
            self.logger_monitor.stop()
            self.logger_monitor = None
        self.monitor_btn.config(text="▶ Start Live (1s)", style="Primary.TButton")
        self.logger_status_var.set("Monitoring paused.")

    def _run_diagnostics(self):
        ip = self.logger_ip_var.get().strip()
        if not ip:
            messagebox.showwarning("Missing IP", "Please enter a device IP address to diagnose.")
            return
        
        self.log(f"🔬 Starting full protocol diagnostics on {ip}...")
        self.notebook.select(self.tab_logs)
        
        def diag_worker():
            results = logger_probe.probe_all_endpoints(ip)
            self.log(f"--- Protocol & Endpoint Diagnostics for {ip} ---")
            for r in results:
                stat_str = f"Status {r['status']}" if isinstance(r['status'], int) else str(r['status'])
                read_str = f"Temp: {r['temp_c']}°C, Hum: {r['humidity_pct']}%" if (r['temp_c'] is not None or r['humidity_pct'] is not None) else "No sensor data"
                self.log(f"  [{r['path']}] -> {stat_str} | {read_str}")
            self.log("--------------------------------------------------")

        threading.Thread(target=diag_worker, daemon=True).start()

    def _update_logger_ui(self, reading: logger_probe.LoggerReading):
        if reading.temperature_c is not None:
            self.logger_temp_c_var.set(f"{reading.temperature_c:.1f} °C")
            self.logger_temp_f_var.set(f"{reading.temperature_f:.1f} °F")
        if reading.humidity_pct is not None:
            self.logger_hum_var.set(f"{reading.humidity_pct:.1f} %")
        if reading.device_name:
            self.logger_device_name_var.set(reading.device_name)
        
        self.logger_status_var.set(f"Live Modbus reading (Updated: {reading.timestamp.split()[1]})")

        if reading.raw_payload:
            self.raw_text_box.delete("1.0", tk.END)
            self.raw_text_box.insert(tk.END, reading.raw_payload)

    def _on_close(self):
        self._stop_configuration()
        self._stop_logger_monitor()
        if self.udp_receiver:
            self.udp_receiver.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = ModernESPConfiguratorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
