import csv
import json
import queue
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import serial
import serial.tools.list_ports


class MediPulseDashboard:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("MediPulse | Elderly Voice Reminder Serial Dashboard")
        self.root.geometry("1160x730")
        self.root.minsize(1020, 660)

        # --- Unique Color Palette (Deep Abyssal Navy, Electric Mint, Cyber Cyan, Neon Coral & Gold) ---
        self.BG_MAIN = "#070D19"
        self.BG_CARD = "#0F1B2E"
        self.BG_PANEL = "#13233C"
        self.ACCENT_MINT = "#00F5D4"
        self.ACCENT_CYAN = "#00BBF9"
        self.ACCENT_CORAL = "#FF4D6D"
        self.ACCENT_AMBER = "#FFB703"
        self.ACCENT_VIOLET = "#C77DFF"
        self.TEXT_PRIMARY = "#F1F5F9"
        self.TEXT_MUTED = "#94A3B8"
        self.BORDER_COLOR = "#1E3A5F"

        self.root.configure(bg=self.BG_MAIN)

        # --- State Variables ---
        self.serial_conn = None
        self.is_connected = False
        self.stop_event = threading.Event()
        self.data_queue = queue.Queue()

        self.telemetry_logs = []      # Every parsed serial packet
        self.event_history = []       # Milestone events (Scheduled, Triggered, Confirmed)
        self.last_rem_sig = ""
        self.last_status = ""

        self.port_var = tk.StringVar()
        self.baud_var = tk.StringVar(value="115200")
        self.rtc_time_var = tk.StringVar(value="--:--:--")
        self.rem_time_var = tk.StringVar(value="Not Set")
        self.adherence_var = tk.StringVar(value="100.0%")
        self.adherence_sub_var = tk.StringVar(value="0 Confirmed / 0 Alerts")
        self.packet_count_var = tk.StringVar(value="0")
        self.banner_var = tk.StringVar(value="⚪ DISCONNECTED — Enter or select your ESP32 COM Port above and click Connect")

        self._configure_styles()
        self._build_ui()
        self.refresh_ports()

        # Start periodic UI queue polling
        self.root.after(200, self._process_serial_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _configure_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(
            "Treeview",
            background=self.BG_CARD,
            foreground=self.TEXT_PRIMARY,
            fieldbackground=self.BG_CARD,
            borderwidth=0,
            rowheight=28,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Treeview.Heading",
            background=self.BG_PANEL,
            foreground=self.ACCENT_MINT,
            font=("Segoe UI", 10, "bold"),
            borderwidth=1,
            relief="flat",
        )
        style.map("Treeview", background=[("selected", "#1D3557")], foreground=[("selected", self.ACCENT_MINT)])

        style.configure(
            "TCombobox",
            fieldbackground=self.BG_PANEL,
            background=self.BG_PANEL,
            foreground=self.TEXT_PRIMARY,
            arrowcolor=self.ACCENT_MINT,
        )

    def _build_ui(self):
        # === TOP HEADER & COM PORT PROVISION BAR ===
        header = tk.Frame(self.root, bg=self.BG_CARD, highlightbackground=self.BORDER_COLOR, highlightthickness=1)
        header.pack(fill="x", padx=16, pady=(14, 8))

        title_box = tk.Frame(header, bg=self.BG_CARD)
        title_box.pack(side="left", padx=16, pady=12)

        tk.Label(
            title_box,
            text="💊 MediPulse — Elderly Voice Reminder Telemetry",
            font=("Segoe UI", 16, "bold"),
            fg=self.ACCENT_MINT,
            bg=self.BG_CARD,
        ).pack(anchor="w")

        tk.Label(
            title_box,
            text="Real-Time ESP32 RTC Monitoring • Voice Alert Tracking • Exportable Patient Logs",
            font=("Segoe UI", 9),
            fg=self.TEXT_MUTED,
            bg=self.BG_CARD,
        ).pack(anchor="w")

        # COM Port Control Area (Supports both dropdown selection & direct typing e.g. COM3)
        conn_box = tk.Frame(header, bg=self.BG_CARD)
        conn_box.pack(side="right", padx=16, pady=12)

        tk.Label(conn_box, text="COM Port:", font=("Segoe UI", 10, "bold"), fg=self.TEXT_PRIMARY, bg=self.BG_CARD).grid(row=0, column=0, padx=(0, 6))

        self.port_combo = ttk.Combobox(conn_box, textvariable=self.port_var, width=12, font=("Consolas", 11, "bold"))
        self.port_combo.grid(row=0, column=1, padx=4)

        tk.Button(
            conn_box,
            text="🔄",
            command=self.refresh_ports,
            bg=self.BG_PANEL,
            fg=self.ACCENT_CYAN,
            activebackground="#1E3A5F",
            activeforeground="white",
            relief="flat",
            font=("Segoe UI", 10, "bold"),
            padx=8,
            cursor="hand2",
        ).grid(row=0, column=2, padx=4)

        tk.Label(conn_box, text="Baud:", font=("Segoe UI", 10, "bold"), fg=self.TEXT_PRIMARY, bg=self.BG_CARD).grid(row=0, column=3, padx=(8, 4))

        baud_combo = ttk.Combobox(conn_box, textvariable=self.baud_var, values=["115200", "9600"], width=8, state="readonly", font=("Consolas", 10))
        baud_combo.grid(row=0, column=4, padx=4)

        self.connect_btn = tk.Button(
            conn_box,
            text="▶ Connect",
            command=self.toggle_connection,
            bg=self.ACCENT_MINT,
            fg="#041019",
            activebackground=self.ACCENT_CYAN,
            activeforeground="#041019",
            relief="flat",
            font=("Segoe UI", 10, "bold"),
            padx=14,
            pady=4,
            cursor="hand2",
        )
        self.connect_btn.grid(row=0, column=5, padx=(10, 0))

        # === DYNAMIC LIVE STATUS BANNER ===
        self.banner_frame = tk.Frame(self.root, bg=self.BG_PANEL, highlightbackground=self.ACCENT_CYAN, highlightthickness=1)
        self.banner_frame.pack(fill="x", padx=16, pady=6)

        self.banner_label = tk.Label(
            self.banner_frame,
            textvariable=self.banner_var,
            font=("Segoe UI", 11, "bold"),
            fg=self.TEXT_PRIMARY,
            bg=self.BG_PANEL,
            anchor="w",
            padx=14,
            pady=10,
        )
        self.banner_label.pack(fill="x")

        # === 4 KPI METRIC CARDS ===
        kpi_row = tk.Frame(self.root, bg=self.BG_MAIN)
        kpi_row.pack(fill="x", padx=16, pady=6)

        self._create_kpi_card(kpi_row, "🕒 ESP32 RTC CLOCK", self.rtc_time_var, "Live DS3231 Hardware Time", self.ACCENT_MINT, 0)
        self._create_kpi_card(kpi_row, "⏰ NEXT MEDICINE DOSE", self.rem_time_var, "24-Hour Scheduled Time", self.ACCENT_CYAN, 1)
        self._create_kpi_card(kpi_row, "💜 DOSE ADHERENCE", self.adherence_var, self.adherence_sub_var, self.ACCENT_VIOLET, 2, is_sub_var=True)
        self._create_kpi_card(kpi_row, "📡 SERIAL PACKETS", self.packet_count_var, "Live Telemetry Frames", self.ACCENT_AMBER, 3)

        for col in range(4):
            kpi_row.columnconfigure(col, weight=1)

        # === MIDDLE SPLIT: EVENT HISTORY TABLE (LEFT) + VISUAL ADHERENCE METER (RIGHT) ===
        mid_frame = tk.Frame(self.root, bg=self.BG_MAIN)
        mid_frame.pack(fill="both", expand=True, padx=16, pady=6)
        mid_frame.columnconfigure(0, weight=3)
        mid_frame.columnconfigure(1, weight=2)
        mid_frame.rowconfigure(0, weight=1)

        # Left Panel: Event Table
        table_card = tk.Frame(mid_frame, bg=self.BG_CARD, highlightbackground=self.BORDER_COLOR, highlightthickness=1)
        table_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        tk.Label(
            table_card,
            text="📋 Medicine Reminder Event Log",
            font=("Segoe UI", 12, "bold"),
            fg=self.ACCENT_MINT,
            bg=self.BG_CARD,
        ).pack(anchor="w", padx=14, pady=(10, 6))

        cols = ("Date", "Event Time", "Scheduled", "Event Status", "Medicine Message")
        self.tree = ttk.Treeview(table_card, columns=cols, show="headings")
        col_widths = {"Date": 95, "Event Time": 90, "Scheduled": 85, "Event Status": 150, "Medicine Message": 230}
        for c in cols:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=col_widths[c], anchor="center" if c != "Medicine Message" else "w")

        scrollbar = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(12, 0), pady=(0, 12))
        scrollbar.pack(side="right", fill="y", padx=(0, 8), pady=(0, 12))

        # Right Panel: Custom Bioluminescent Visual Chart + Live Raw Monitor
        right_card = tk.Frame(mid_frame, bg=self.BG_CARD, highlightbackground=self.BORDER_COLOR, highlightthickness=1)
        right_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        tk.Label(
            right_card,
            text="🎨 Adherence Breakdown & Live Feed",
            font=("Segoe UI", 12, "bold"),
            fg=self.ACCENT_CYAN,
            bg=self.BG_CARD,
        ).pack(anchor="w", padx=14, pady=(10, 4))

        self.chart_canvas = tk.Canvas(right_card, height=175, bg=self.BG_CARD, highlightthickness=0)
        self.chart_canvas.pack(fill="x", padx=14, pady=4)
        self._draw_chart(0, 0, 0)

        tk.Label(
            right_card,
            text="🖥️ Live Serial Stream:",
            font=("Segoe UI", 9, "bold"),
            fg=self.TEXT_MUTED,
            bg=self.BG_CARD,
        ).pack(anchor="w", padx=14, pady=(4, 2))

        self.raw_text = tk.Text(
            right_card,
            height=7,
            bg="#060B14",
            fg=self.ACCENT_MINT,
            font=("Consolas", 9),
            relief="flat",
            padx=8,
            pady=6,
            state="disabled",
        )
        self.raw_text.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        # === BOTTOM ACTION BAR: DOWNLOADS & DEMO TOOLS ===
        footer = tk.Frame(self.root, bg=self.BG_CARD, highlightbackground=self.BORDER_COLOR, highlightthickness=1)
        footer.pack(fill="x", padx=16, pady=(6, 14))

        tk.Button(
            footer,
            text="⬇️ Download Reminder Events (CSV)",
            command=self.download_events_csv,
            bg=self.ACCENT_MINT,
            fg="#041019",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=(14, 8), pady=10)

        tk.Button(
            footer,
            text="⬇️ Download Full Telemetry (CSV)",
            command=self.download_full_csv,
            bg=self.ACCENT_CYAN,
            fg="#041019",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=6, pady=10)

        tk.Button(
            footer,
            text="⬇️ Download Report (JSON)",
            command=self.download_json,
            bg=self.ACCENT_VIOLET,
            fg="#041019",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=6, pady=10)

        tk.Button(
            footer,
            text="🗑️ Clear Logs",
            command=self.clear_logs,
            bg=self.BG_PANEL,
            fg=self.ACCENT_CORAL,
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="right", padx=(6, 14), pady=10)

        tk.Button(
            footer,
            text="🧪 Load Sample Data",
            command=self.load_sample_data,
            bg=self.BG_PANEL,
            fg=self.ACCENT_AMBER,
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="right", padx=6, pady=10)

    def _create_kpi_card(self, parent, title, main_var, sub_info, accent_color, col_idx, is_sub_var=False):
        card = tk.Frame(parent, bg=self.BG_CARD, highlightbackground=accent_color, highlightthickness=1)
        card.grid(row=0, column=col_idx, sticky="nsew", padx=6 if col_idx in (1, 2) else (0 if col_idx == 0 else 6, 0 if col_idx == 3 else 6))

        tk.Label(card, text=title, font=("Segoe UI", 9, "bold"), fg=self.TEXT_MUTED, bg=self.BG_CARD).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(card, textvariable=main_var, font=("Segoe UI", 20, "bold"), fg=accent_color, bg=self.BG_CARD).pack(anchor="w", padx=14)

        if is_sub_var:
            tk.Label(card, textvariable=sub_info, font=("Segoe UI", 9), fg=self.TEXT_PRIMARY, bg=self.BG_CARD).pack(anchor="w", padx=14, pady=(2, 10))
        else:
            tk.Label(card, text=sub_info, font=("Segoe UI", 9), fg=self.TEXT_PRIMARY, bg=self.BG_CARD).pack(anchor="w", padx=14, pady=(2, 10))

    # --- COM Port Handling ---
    def refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_combo["values"] = ports
        if ports and not self.port_var.get():
            self.port_var.set(ports[0])
        elif not ports and not self.port_var.get():
            self.port_var.set("COM3")  # Default editable placeholder

    def toggle_connection(self):
        if not self.is_connected:
            port = self.port_var.get().strip().upper()
            if not port:
                messagebox.showwarning("COM Port Required", "Please select or type your ESP32 COM port (e.g., COM3).")
                return
            try:
                baud = int(self.baud_var.get())
                self.serial_conn = serial.Serial(port, baud, timeout=1)
                time.sleep(1.0)
                self.stop_event.clear()
                self.is_connected = True

                threading.Thread(target=self._serial_reader_thread, daemon=True).start()

                self.connect_btn.configure(text="⏹ Disconnect", bg=self.ACCENT_CORAL, fg="white")
                self.port_combo.configure(state="disabled")
                self._set_banner(f"🟢 CONNECTED TO {port} @ {baud} BAUD — Listening for ESP32 Telemetry...", self.ACCENT_MINT)
            except Exception as e:
                messagebox.showerror(
                    "Connection Failed",
                    f"Could not open {port}.\n\nMake sure:\n1. ESP32 is plugged in.\n2. Arduino IDE Serial Monitor is CLOSED.\n\nDetails: {e}",
                )
        else:
            self._disconnect_serial()

    def _disconnect_serial(self):
        self.stop_event.set()
        self.is_connected = False
        if self.serial_conn and self.serial_conn.is_open:
            try:
                self.serial_conn.close()
            except Exception:
                pass
        self.connect_btn.configure(text="▶ Connect", bg=self.ACCENT_MINT, fg="#041019")
        self.port_combo.configure(state="normal")
        self._set_banner("⚪ DISCONNECTED — Select your ESP32 COM Port and click Connect", self.ACCENT_CYAN)

    def _serial_reader_thread(self):
        while not self.stop_event.is_set():
            try:
                if self.serial_conn and self.serial_conn.in_waiting > 0:
                    line = self.serial_conn.readline().decode("utf-8", errors="ignore").strip()
                    if line:
                        self.data_queue.put(line)
                else:
                    time.sleep(0.05)
            except Exception as e:
                self.data_queue.put(f"__SERIAL_ERROR__:{e}")
                break

    # --- Data Parsing & UI Updating ---
    def _process_serial_queue(self):
        while not self.data_queue.empty():
            line = self.data_queue.get()

            if line.startswith("__SERIAL_ERROR__:"):
                self._disconnect_serial()
                messagebox.showerror("Serial Disconnected", f"ESP32 connection lost:\n{line.split(':', 1)[1]}")
                continue

            self._append_raw_console(line)

            if line.startswith("TIME:"):
                parsed = self._parse_line(line)
                if parsed:
                    self._ingest_packet(parsed)

        self.root.after(200, self._process_serial_queue)

    def _parse_line(self, line: str):
        try:
            parts = line.split(",", 3)
            kv = {}
            for part in parts:
                k, v = part.split(":", 1)
                kv[k.strip()] = v.strip()

            if all(k in kv for k in ("TIME", "REMINDER", "STATUS", "MSG")):
                return {
                    "Date": datetime.now().strftime("%Y-%m-%d"),
                    "RTC_Time": kv["TIME"],
                    "Reminder_Time": "Not Set" if kv["REMINDER"] == "-1:-1" else kv["REMINDER"],
                    "Status": kv["STATUS"],
                    "Medicine_Message": kv["MSG"],
                }
        except Exception:
            return None
        return None

    def _ingest_packet(self, pkt: dict):
        self.telemetry_logs.append(pkt)
        self.rtc_time_var.set(pkt["RTC_Time"])
        self.rem_time_var.set(pkt["Reminder_Time"])
        self.packet_count_var.set(str(len(self.telemetry_logs)))

        status = pkt["Status"]
        msg = pkt["Medicine_Message"]

        if status in ("REMINDER_TRIGGERED", "ALERTING_WAITING"):
            self._set_banner(f"🚨 ACTIVE VOICE ALERT — Scheduled: {pkt['Reminder_Time']} | \"{msg}\" (Press GPIO 23 Button)", self.ACCENT_CORAL)
        elif status in ("USER_RESPONDED", "COMPLETED"):
            self._set_banner(f"✅ DOSE CONFIRMED — User acknowledged \"{msg}\"", self.ACCENT_VIOLET)
        else:
            self._set_banner(f"🟢 SYSTEM STANDBY — Current Reminder Message: \"{msg}\"", self.ACCENT_MINT)

        # Log distinct schedule changes
        rem_sig = f"{pkt['Reminder_Time']}|{msg}"
        if pkt["Reminder_Time"] != "Not Set" and rem_sig != self.last_rem_sig:
            self.last_rem_sig = rem_sig
            self._add_event_row(pkt["Date"], pkt["RTC_Time"], pkt["Reminder_Time"], "REMINDER_SCHEDULED", msg)

        # Log trigger and acknowledgement transitions
        if status != self.last_status:
            self.last_status = status
            if status in ("REMINDER_TRIGGERED", "USER_RESPONDED"):
                self._add_event_row(pkt["Date"], pkt["RTC_Time"], pkt["Reminder_Time"], status, msg)

    def _add_event_row(self, date_str, evt_time, sched_time, evt_status, msg):
        row = {
            "Date": date_str,
            "Event_Time": evt_time,
            "Scheduled_Time": sched_time,
            "Event_Status": evt_status,
            "Medicine_Message": msg,
        }
        self.event_history.append(row)
        self.tree.insert("", 0, values=(date_str, evt_time, sched_time, evt_status, msg))
        self._recalculate_analytics()

    def _recalculate_analytics(self):
        sched = sum(1 for e in self.event_history if e["Event_Status"] == "REMINDER_SCHEDULED")
        trig = sum(1 for e in self.event_history if e["Event_Status"] == "REMINDER_TRIGGERED")
        conf = sum(1 for e in self.event_history if e["Event_Status"] == "USER_RESPONDED")

        rate = round((conf / trig) * 100, 1) if trig > 0 else 100.0
        self.adherence_var.set(f"{rate}%")
        self.adherence_sub_var.set(f"{conf} Confirmed / {trig} Alerts")
        self._draw_chart(sched, trig, conf)

    def _draw_chart(self, sched: int, trig: int, conf: int):
        c = self.chart_canvas
        c.delete("all")
        w = 390
        max_val = max(sched, trig, conf, 1)

        bars = [
            ("Scheduled Doses", sched, self.ACCENT_CYAN, 25),
            ("Voice Alerts Fired", trig, self.ACCENT_CORAL, 75),
            ("Confirmed by User", conf, self.ACCENT_MINT, 125),
        ]

        for label, val, color, y in bars:
            c.create_text(10, y, text=label, anchor="w", fill=self.TEXT_PRIMARY, font=("Segoe UI", 9, "bold"))
            c.create_text(w - 10, y, text=str(val), anchor="e", fill=color, font=("Segoe UI", 10, "bold"))
            # Track background
            c.create_rectangle(10, y + 12, w - 10, y + 26, fill="#08101E", outline=self.BORDER_COLOR)
            # Filled bar
            fill_w = int(((w - 20) * val) / max_val) if val > 0 else 4
            c.create_rectangle(10, y + 12, 10 + fill_w, y + 26, fill=color, outline="")

    def _set_banner(self, text: str, border_color: str):
        self.banner_var.set(text)
        self.banner_frame.configure(highlightbackground=border_color)
        self.banner_label.configure(fg=border_color)

    def _append_raw_console(self, text: str):
        self.raw_text.configure(state="normal")
        self.raw_text.insert("end", text + "\n")
        self.raw_text.see("end")
        # Keep console trimmed to last 100 lines
        lines = int(self.raw_text.index("end-1c").split(".")[0])
        if lines > 100:
            self.raw_text.delete("1.0", "2.0")
        self.raw_text.configure(state="disabled")

    # --- Download & Utility Actions ---
    def download_events_csv(self):
        if not self.event_history:
            messagebox.showinfo("No Data", "No medicine reminder events to download yet.")
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            initialfile=f"medicine_reminder_events_{stamp}.csv",
            filetypes=[("CSV Files", "*.csv")],
        )
        if path:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=["Date", "Event_Time", "Scheduled_Time", "Event_Status", "Medicine_Message"])
                writer.writeheader()
                writer.writerows(self.event_history)
            messagebox.showinfo("Export Complete", f"Saved reminder events to:\n{path}")

    def download_full_csv(self):
        if not self.telemetry_logs:
            messagebox.showinfo("No Data", "No serial telemetry packets recorded yet.")
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            initialfile=f"esp32_full_telemetry_{stamp}.csv",
            filetypes=[("CSV Files", "*.csv")],
        )
        if path:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=["Date", "RTC_Time", "Reminder_Time", "Status", "Medicine_Message"])
                writer.writeheader()
                writer.writerows(self.telemetry_logs)
            messagebox.showinfo("Export Complete", f"Saved full telemetry log to:\n{path}")

    def download_json(self):
        if not self.event_history:
            messagebox.showinfo("No Data", "No medicine reminder events to export yet.")
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            initialfile=f"medicine_adherence_report_{stamp}.json",
            filetypes=[("JSON Files", "*.json")],
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.event_history, f, indent=2)
            messagebox.showinfo("Export Complete", f"Saved JSON report to:\n{path}")

    def load_sample_data(self):
        samples = [
            ("2026-11-28", "08:00:00", "08:00", "REMINDER_SCHEDULED", "Morning Blood Pressure Pill"),
            ("2026-11-28", "08:00:00", "08:00", "REMINDER_TRIGGERED", "Morning Blood Pressure Pill"),
            ("2026-11-28", "08:00:12", "08:00", "USER_RESPONDED", "Morning Blood Pressure Pill"),
            ("2026-11-28", "13:30:00", "13:30", "REMINDER_TRIGGERED", "After Lunch Vitamin D"),
            ("2026-11-28", "13:30:08", "13:30", "USER_RESPONDED", "After Lunch Vitamin D"),
        ]
        for row in samples:
            self._add_event_row(*row)
        self.rtc_time_var.set("13:55:00")
        self.rem_time_var.set("20:00")
        self._set_banner("🧪 DEMO MODE — Sample Medicine Adherence Data Loaded", self.ACCENT_AMBER)

    def clear_logs(self):
        self.telemetry_logs.clear()
        self.event_history.clear()
        self.last_rem_sig = ""
        self.last_status = ""
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.packet_count_var.set("0")
        self.adherence_var.set("100.0%")
        self.adherence_sub_var.set("0 Confirmed / 0 Alerts")
        self._draw_chart(0, 0, 0)

    def _on_close(self):
        self._disconnect_serial()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = MediPulseDashboard(root)
    root.mainloop()
