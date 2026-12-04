#!/usr/bin/env python3
"""ArduCore telemetry replay and virtual-device desktop panel. No physical ports."""
import argparse
from bisect import bisect_right
from datetime import datetime, timezone
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import session_log as logs
from dashboard_source import VirtualDevice, EventRecorder
from virtual_scenarios import available
from validation_reports import show_report
from automatic_test import AutomaticTest, DEFAULT_OUTPUT
from automatic_panel import AutomaticPanel
from acceptance_reports import load_acceptance, read_document
from acceptance_batches import show_batch

BG = "#0b1220"
PANEL = "#131e30"
EDGE = "#26354b"
TEXT = "#e6edf7"
MUTED = "#91a3ba"
TEAL = "#3bd4bf"
AMBER = "#f3b45b"
RED = "#fb7185"
STATES = ("IDLE", "AUTO", "MANUAL", "ALARM", "FAULT")


def clock_text(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


class Dashboard:
    def __init__(self, root, session=None):
        self.root = root
        self.closed = False
        self.virtual = None
        self.recorder = None
        self.auto_run = None
        self.auto_panel = None
        self.auto_signature = None
        self.loader_cancel = threading.Event()
        self.loader_results = queue.Queue(maxsize=1)
        self.loading = False
        self.view = []
        self.times = []
        self.visible_ids = set()
        self.suppress_seek = False
        self.tick_id = None
        self.plot_id = None
        self.live_clock = None
        self.root.title("ArduCore | Telemetry Studio")
        self.root.geometry("1280x940")
        self.root.minsize(1000, 820)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.style()
        self.build()
        self.set_session(session or logs.demo_session())
        self.root.bind("<space>", lambda _event: self.toggle_play())
        self.tick_id = self.root.after(100, self.tick)

    def style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=PANEL, background=EDGE,
                        foreground=TEXT, bordercolor=EDGE, arrowcolor=TEXT)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)],
                  foreground=[("readonly", TEXT)], selectbackground=[("readonly", EDGE)])
        style.configure("Horizontal.TScale", background=PANEL, troughcolor=EDGE)

    def label(self, parent, text="", size=11, color=TEXT, bold=False, **kwargs):
        return tk.Label(parent, text=text, fg=color, bg=parent["bg"],
                        font=("DejaVu Sans", size, "bold" if bold else "normal"), **kwargs)

    def button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                         bg=TEAL if primary else EDGE, fg=BG if primary else TEXT,
                         activebackground="#58dfce" if primary else "#344963",
                         activeforeground=BG if primary else TEXT, cursor="hand2",
                         padx=13, pady=8, font=("DejaVu Sans", 10, "bold"))

    def combo(self, parent, variable, values, width, command):
        box = ttk.Combobox(parent, textvariable=variable, values=values, state="readonly", width=width)
        box.bind("<<ComboboxSelected>>", lambda _event: command())
        return box

    def build(self):
        header = tk.Frame(self.root, bg=PANEL, padx=24, pady=15)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=PANEL)
        brand.pack(side="left")
        self.label(brand, "ARDUCORE", 18, TEAL, True).pack(anchor="w")
        self.label(brand, "TELEMETRY STUDIO", 8, MUTED).pack(anchor="w")
        self.source_badge = self.label(header, "DEMO", 10, AMBER, True, padx=18)
        self.source_badge.pack(side="left", padx=24)
        self.button(header, "Kay\u0131t A\u00e7", self.choose_file, True).pack(side="right")
        self.button(header, "Demo", self.show_demo).pack(side="right", padx=8)
        self.virtual_button = self.button(header, "Sanal Cihaz", self.choose_virtual)
        self.virtual_button.pack(side="right")
        reports = tk.Menubutton(header, text="Raporlar", bg=EDGE, fg=TEXT, relief="flat",
                                padx=13, pady=8, font=("DejaVu Sans", 10, "bold"))
        menu = tk.Menu(reports, tearoff=False)
        menu.add_command(label="AVR / SRAM raporu", command=self.show_validation)
        menu.add_command(label="Kayitli otomatik test ac", command=self.choose_acceptance_report)
        from report_compare import show_comparison
        menu.add_command(label="Iki kabul raporunu karsilastir", command=lambda: show_comparison(self.root))
        reports.configure(menu=menu)
        reports.pack(side="right", padx=8)
        main = tk.Frame(self.root, bg=BG, padx=24, pady=16)
        main.pack(fill="both", expand=True)
        intro = tk.Frame(main, bg=BG)
        intro.pack(fill="x")
        self.label(intro, "Oturum Analizi", 22, TEXT, True).pack(side="left")
        self.dataset_label = self.label(intro, "", 10, MUTED)
        self.dataset_label.pack(side="right", pady=10)
        self.label(main, "Kay\u0131tlar\u0131 incele, filtrele ve yeniden oynat. Fiziksel ba\u011flant\u0131 a\u00e7\u0131lmaz.",
                   10, MUTED).pack(anchor="w", pady=(3, 14))
        filters = tk.Frame(main, bg=BG)
        filters.pack(fill="x", pady=(0, 14))
        self.profile = tk.StringVar(value="T\u00fcm profiller")
        self.mode = tk.StringVar(value="T\u00fcm durumlar")
        self.alarms_only = tk.BooleanVar()
        self.combo(filters, self.profile, ("T\u00fcm profiller", "full", "uart", "distance", "temperature", "buzzer", "servo", "legacy"),
                   18, self.apply_filters).pack(side="left")
        self.combo(filters, self.mode, ("T\u00fcm durumlar",) + STATES, 17, self.apply_filters).pack(side="left", padx=10)
        tk.Checkbutton(filters, text="Yaln\u0131zca alarm", variable=self.alarms_only,
                       command=self.apply_filters, bg=BG, fg=TEXT, activebackground=BG,
                       activeforeground=TEXT, selectcolor=PANEL, font=("DejaVu Sans", 10)).pack(side="left")
        self.button(filters, "JSONL D\u0131\u015fa Aktar", lambda: self.export("jsonl")).pack(side="right")
        self.button(filters, "CSV", lambda: self.export("csv")).pack(side="right", padx=8)
        cards = tk.Frame(main, bg=BG)
        cards.pack(fill="x", pady=(0, 14))
        self.card_values, self.card_details = {}, {}
        for column, (key, title, color) in enumerate((("dist", "MESAFE", TEAL), ("temp", "SICAKLIK", AMBER),
                                                    ("state", "S\u0130STEM DURUMU", TEXT), ("alarm", "ALARM / HATALAR", TEXT))):
            cards.columnconfigure(column, weight=1, uniform="cards")
            frame = tk.Frame(cards, bg=PANEL, padx=17, pady=13)
            frame.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 10, 0))
            self.label(frame, title, 9, MUTED, True).pack(anchor="w")
            self.card_values[key] = self.label(frame, "--", 25, color, True)
            self.card_values[key].pack(anchor="w", pady=5)
            self.card_details[key] = self.label(frame, "", 9, MUTED)
            self.card_details[key].pack(anchor="w")
        middle = tk.Frame(main, bg=BG)
        self.middle = middle
        middle.pack(fill="both", expand=True)
        middle.columnconfigure(0, weight=1)
        middle.columnconfigure(1, weight=0, minsize=278)
        middle.rowconfigure(0, weight=1)
        graphs = tk.Frame(middle, bg=BG)
        graphs.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        graphs.rowconfigure(0, weight=1)
        graphs.rowconfigure(1, weight=1)
        graphs.columnconfigure(0, weight=1)
        self.graphs = {}
        for row, key in enumerate(("dist", "temp")):
            canvas = tk.Canvas(graphs, bg=PANEL, highlightthickness=0, height=145)
            canvas.grid(row=row, column=0, sticky="nsew", pady=(0, 12 if row == 0 else 0))
            canvas.bind("<Configure>", lambda _event: self.schedule_plot())
            canvas.bind("<Button-1>", self.graph_seek)
            self.graphs[key] = canvas
        side = tk.Frame(middle, bg=PANEL, padx=16, pady=13)
        side.grid(row=0, column=1, sticky="nsew")
        self.label(side, "Olay Ak\u0131\u015f\u0131", 13, TEXT, True).pack(anchor="w")
        self.label(side, "Se\u00e7ili ana kadar durum de\u011fi\u015fimleri", 8, MUTED).pack(anchor="w", pady=(5, 10))
        self.events = tk.Listbox(side, bg=PANEL, fg=TEXT, bd=0, highlightthickness=0,
                                 activestyle="none", height=8, font=("DejaVu Sans", 9), width=29,
                                 selectbackground=EDGE, selectforeground=TEXT)
        self.events.pack(fill="both", expand=True)
        self.summary_label = self.label(side, "", 9, MUTED, justify="left", wraplength=245)
        self.summary_label.pack(anchor="w", pady=(14, 0))
        player = tk.Frame(main, bg=PANEL, padx=16, pady=11)
        self.player_frame = player
        player.pack(fill="x", pady=(14, 0), side="bottom", before=middle)
        timeline = tk.Frame(player, bg=PANEL)
        timeline.pack(fill="x")
        self.position_label = self.label(timeline, "00:00:00", 10, TEXT, True)
        self.position_label.pack(side="left")
        self.scale = ttk.Scale(timeline, from_=0, to=180, command=self.seek_from_scale)
        self.scale.pack(side="left", fill="x", expand=True, padx=14)
        self.duration_label = self.label(timeline, "00:03:00", 10, MUTED)
        self.duration_label.pack(side="right")
        controls = tk.Frame(player, bg=PANEL)
        controls.pack(fill="x", pady=(9, 0))
        self.rewind_button = self.button(controls, "|<", self.rewind)
        self.rewind_button.pack(side="left")
        self.play_button = self.button(controls, "Ba\u015flat", self.toggle_play, True)
        self.play_button.pack(side="left", padx=8)
        self.step_button = self.button(controls, "+5 sn", lambda: self.seek_relative(5))
        self.step_button.pack(side="left")
        self.speed = tk.StringVar(value="1x")
        self.speed_box = self.combo(controls, self.speed, ("0.25x", "0.5x", "1x", "2x", "4x", "8x"),
                                    6, self.change_speed)
        self.speed_box.pack(side="left", padx=12)
        self.status = self.label(controls, "Haz\u0131r", 9, MUTED)
        self.status.pack(side="left", padx=8)
        self.record_button = self.button(controls, "Sanal Ak\u0131\u015f\u0131 Kaydet", self.toggle_record)
        self.record_button.pack(side="right")
        self.virtual_controls = tk.Frame(main, bg=BG)
        command_row = tk.Frame(self.virtual_controls, bg=BG)
        command_row.pack(fill="x")
        self.command_buttons = []
        for title, command, data in (("STATUS", 3, 0), ("IDLE", 1, 0), ("AUTO", 1, 1), ("ALARM", 1, 3), ("RESET", 255, 0)):
            button = self.button(command_row, title, lambda c=command, d=data: self.send_virtual(c, d))
            button.pack(side="left", padx=(0, 8))
            self.command_buttons.append(button)
        self.auto_button = self.button(command_row, "Oto Test", self.toggle_auto_test)
        self.auto_button.pack(side="left", padx=12)
        self.label(command_row, "Yeni sanal oturum", 9, MUTED).pack(side="left")
        scenario_row = tk.Frame(self.virtual_controls, bg=BG)
        scenario_row.pack(fill="x", pady=(8, 0))
        self.label(scenario_row, "Sanal sensor girdileri:", 10, MUTED).pack(side="left")
        self.scenario = tk.StringVar()
        self.scenario_box = self.combo(scenario_row, self.scenario, (), 32, lambda: None)
        self.scenario_box.pack(side="left", padx=10)
        self.scenario_button = self.button(scenario_row, "Uygula", self.apply_virtual_scenario)
        self.scenario_button.pack(side="left")
        self.scenario_note = self.label(scenario_row, "RESET otomatik gonderilmez", 9, AMBER)
        self.scenario_note.pack(side="left", padx=12)
        self.scenario_choices = {}
        footer = tk.Frame(self.root, bg=BG, padx=24, pady=8)
        footer.pack(fill="x", side="bottom", before=main)
        self.label(footer, "ARDUCORE v0.8  /  Kay\u0131t ve sanal cihaz \u00e7al\u0131\u015fma alan\u0131", 8, MUTED).pack(side="left")
        self.label(footer, "Fiziksel test: yap\u0131lmad\u0131", 8, AMBER).pack(side="right")
        self.plot_pending = False

    def set_session(self, session):
        self.session = session
        self.player = logs.Playback(session.duration)
        self.speed.set("1x")
        self.speed_box.configure(state="readonly")
        self.rewind_button.configure(state="normal")
        self.step_button.configure(state="normal")
        self.scale.configure(state="normal")
        if session.records:
            self.player.seek(session.records[0].elapsed)
        self.profile.set("T\u00fcm profiller")
        self.mode.set("T\u00fcm durumlar")
        self.alarms_only.set(False)
        self.scale.configure(to=max(0.001, session.duration))
        self.duration_label.configure(text=clock_text(session.duration))
        badge = "DEMO / SENTET\u0130K" if session.synthetic else "KAYIT / SIMAVR" if session.source == "simavr" else "KAYIT / \u00c7EVR\u0130MDI\u015eI"
        self.source_badge.configure(text=badge, fg=AMBER if session.synthetic else TEAL)
        self.dataset_label.configure(text=session.name[:55])
        self.record_button.configure(state="disabled")
        self.virtual_controls.pack_forget()
        self.apply_filters()

    def matches(self, record):
        profile = self.profile.get()
        if profile == "legacy" and record.data.get("profile") is not None:
            return False
        if profile in logs.host.PROFILES.values():
            identity = next(key for key, value in logs.host.PROFILES.items() if value == profile)
            if record.data.get("profile") != identity:
                return False
        if self.mode.get() in STATES and record.data["state"] != STATES.index(self.mode.get()):
            return False
        return not self.alarms_only.get() or record.data["alarm"]

    def apply_filters(self):
        self.view = [r for r in self.session.records if self.matches(r)]
        self.times = [r.elapsed for r in self.view]
        self.visible_ids = {id(r) for r in self.view}
        self.stats = logs.statistics(self.view)
        self.transitions = []
        previous = None
        for record in self.view:
            state = record.data["state"]
            if state != previous:
                self.transitions.append((record.elapsed, state))
                previous = state
        self.transition_times = [t for t, _ in self.transitions]
        summary = self.stats
        parts = [f"{len(self.view):,} / {len(self.session.records):,} \u00f6rnek",
                 f"Alarm \u00f6rne\u011fi: {summary['alarm_records']}",
                 f"Ge\u00e7ersiz mesafe: {summary['dist']['unavailable']}",
                 f"Ge\u00e7ersiz s\u0131cakl\u0131k: {summary['temp']['unavailable']}"]
        for key, title in (("dist", "Mesafe"), ("temp", "S\u0131cakl\u0131k")):
            values = summary[key]
            if values["min"] is not None:
                parts.append(f"{title} min / max: {values['min']:.1f} / {values['max']:.1f}")
        if self.session.queue_drops:
            parts.append(f"Panel kuyruk atlamas\u0131: {self.session.queue_drops}")
        if self.session.invalid_lines:
            parts.append(f"Ge\u00e7ersiz veri / sat\u0131r: {self.session.invalid_lines}")
        if self.session.estimated_timing:
            parts.append("Zaman aral\u0131\u011f\u0131 tahmini: 0.5 sn")
        if self.session.clock_corrections:
            parts.append(f"Zaman d\u00fczeltmesi: {self.session.clock_corrections}")
        self.summary_label.configure(text="\n".join(parts))
        self.last_event_index = None
        self.schedule_plot()
        self.update_position()

    def schedule_plot(self):
        if not self.plot_pending and not self.closed:
            self.plot_pending = True
            self.plot_id = self.root.after(80, self.draw_graphs)

    def draw_graphs(self):
        self.plot_pending = False
        if self.plot_id:
            try:
                self.root.after_cancel(self.plot_id)
            except tk.TclError:
                pass
        self.plot_id = None
        if self.closed:
            return
        for key, canvas in self.graphs.items():
            canvas.delete("all")
            width, height = max(200, canvas.winfo_width()), max(100, canvas.winfo_height())
            left, right, top, bottom = 53, width - 18, 43, height - 27
            color = TEAL if key == "dist" else AMBER
            title = "Mesafe / HC-SR04" if key == "dist" else "S\u0131cakl\u0131k / LM35"
            unit = "cm" if key == "dist" else "\u00b0C"
            canvas.create_text(17, 18, text=title, fill=TEXT, anchor="w", font=("DejaVu Sans", 11, "bold"))
            canvas.create_text(right, 18, text=unit, fill=color, anchor="e", font=("DejaVu Sans", 10))
            upper = max(60 if key == "dist" else 40,
                        10 * int((self.stats[key]["max"] or 0) / 10 + 1))
            duration = max(0.001, self.session.duration)
            for i in range(5):
                y = bottom - (bottom - top) * i / 4
                canvas.create_line(left, y, right, y, fill=EDGE)
                canvas.create_text(left - 9, y, text=f"{upper * i / 4:g}", fill=MUTED,
                                   anchor="e", font=("DejaVu Sans", 8))
                x = left + (right - left) * i / 4
                canvas.create_text(x, bottom + 15, text=clock_text(duration * i / 4)[3:] if duration < 3600 else clock_text(duration * i / 4),
                                   fill=MUTED, font=("DejaVu Sans", 8))
            threshold = 20 if key == "dist" else 35
            y = bottom - threshold / upper * (bottom - top)
            canvas.create_line(left, y, right, y, fill="#6b4859", dash=(4, 4))
            canvas.create_text(right - 4, y - 8, text=f"Alarm {'<' if key == 'dist' else '>'} {threshold}",
                               anchor="e", fill="#b88795", font=("DejaVu Sans", 8))
            segments = logs.chart_segments(self.session.records, key, 1000,
                                            lambda record: id(record) in self.visible_ids)
            for part in segments:
                coordinates = []
                for elapsed, value in part:
                    coordinates.extend((left + elapsed / duration * (right - left),
                                        bottom - value / upper * (bottom - top)))
                if len(part) > 1:
                    canvas.create_line(*coordinates, fill=color, width=2, joinstyle="round")
                elif part:
                    x, y = coordinates
                    canvas.create_oval(x - 1.5, y - 1.5, x + 1.5, y + 1.5, fill=color, outline="")
            if not segments:
                canvas.create_text((left + right) / 2, (top + bottom) / 2,
                                   text="Bu filtrede ge\u00e7erli \u00f6l\u00e7\u00fcm yok", fill=MUTED,
                                   font=("DejaVu Sans", 10))
            canvas.create_line(left, top, left, bottom, fill=TEXT, dash=(2, 3), tags="cursor")
        self.update_cursor()

    def update_cursor(self):
        for canvas in self.graphs.values():
            width, height = max(200, canvas.winfo_width()), max(100, canvas.winfo_height())
            x = 53 + self.player.position / max(0.001, self.session.duration) * (width - 71)
            canvas.coords("cursor", x, 43, x, height - 27)

    def update_position(self):
        position = self.player.position
        self.suppress_seek = True
        if abs(self.scale.get() - position) > 0.0001:
            self.scale.set(position)
        self.suppress_seek = False
        self.position_label.configure(text=clock_text(position))
        self.duration_label.configure(text=clock_text(self.session.duration))
        self.play_button.configure(text="Duraklat" if self.player.playing else "Ba\u015flat",
                                   state="disabled" if self.virtual else "normal")
        record = logs.current_record(self.view, self.times, position)
        for key, unit in (("dist", "cm"), ("temp", "\u00b0C")):
            value = record.data[key] if record else -1
            self.card_values[key].configure(text=f"{value:.1f} {unit}" if value >= 0 else "--")
            self.card_details[key].configure(text="Se\u00e7ili \u00f6rnek" if value >= 0 else "\u00d6l\u00e7\u00fcm yok / ge\u00e7ersiz")
        if record:
            data = record.data
            state = data["state"]
            self.card_values["state"].configure(text=STATES[state], fg=RED if state in (3, 4) else TEAL)
            self.card_details["state"].configure(text="Profil: " + logs.host.PROFILES.get(data.get("profile"), "legacy"))
            self.card_values["alarm"].configure(text="AKT\u0130F" if data["alarm"] else "KAPALI",
                                                fg=RED if data["alarm"] else TEAL)
            self.card_details["alarm"].configure(text=f"RX hata: {data.get('rx_errors', '?')}  /  TX atlanan: {data.get('tx_dropped', '?')}")
        else:
            for key in ("state", "alarm"):
                self.card_values[key].configure(text="--", fg=MUTED)
                self.card_details[key].configure(text="Se\u00e7ili anda veri yok")
        index = bisect_right(self.transition_times, position)
        if index != self.last_event_index:
            self.events.delete(0, "end")
            for elapsed, state in self.transitions[max(0, index - 12):index]:
                self.events.insert("end", f"{clock_text(elapsed)}   {STATES[state]}")
                self.events.itemconfig("end", fg=RED if state in (3, 4) else TEAL)
            if not index:
                self.events.insert("end", "Hen\u00fcz durum olay\u0131 yok")
            self.last_event_index = index
        self.update_cursor()

    def graph_seek(self, event):
        if not self.virtual:
            ratio = (event.x - 53) / max(1, event.widget.winfo_width() - 71)
            self.player.seek(ratio * self.session.duration)
            self.update_position()

    def seek_from_scale(self, value):
        if not self.suppress_seek and not self.virtual:
            self.player.seek(float(value))
            self.update_position()

    def seek_relative(self, delta):
        if not self.virtual:
            self.player.seek(self.player.position + delta)
            self.update_position()

    def rewind(self):
        if not self.virtual:
            self.player.pause()
            self.player.seek(self.session.records[0].elapsed if self.session.records else 0)
            self.update_position()

    def toggle_play(self):
        if self.virtual or len(self.session.records) < 2:
            return
        if self.player.playing:
            self.player.pause()
        else:
            if self.player.position >= self.player.duration:
                self.player.seek(self.session.records[0].elapsed)
            self.player.play()
        self.update_position()

    def change_speed(self):
        self.player.set_speed(float(self.speed.get().rstrip("x")))

    def choose_file(self):
        path = filedialog.askopenfilename(title="Telemetri kayd\u0131 a\u00e7",
                                          filetypes=(("JSONL / LOG", "*.jsonl *.log *.txt"), ("T\u00fcm dosyalar", "*")))
        if path:
            self.load_file(path)

    def load_file(self, path):
        if self.loading:
            self.status.configure(text="Bir kay\u0131t zaten y\u00fckleniyor", fg=AMBER)
            return
        self.stop_virtual()
        self.stop_recording()
        self.player.pause()
        self.loading = True
        self.loader_cancel = threading.Event()
        self.status.configure(text="Kay\u0131t y\u00fckleniyor...", fg=MUTED)
        def load():
            try:
                item = ("loaded", logs.load_session(path, self.loader_cancel))
            except Exception as exc:
                item = ("load_error", str(exc))
            try:
                self.loader_results.put_nowait(item)
            except queue.Full:
                pass
        self.loader_thread = threading.Thread(target=load, daemon=True)
        self.loader_thread.start()

    def show_demo(self):
        if self.loading:
            return
        self.stop_virtual()
        self.stop_recording()
        self.set_session(logs.demo_session())
        self.status.configure(text="Sentetik demo; donan\u0131m a\u00e7\u0131lmad\u0131", fg=MUTED)

    def export(self, format):
        if not self.view:
            self.status.configure(text="Bu filtrede d\u0131\u015fa aktar\u0131lacak veri yok", fg=AMBER)
            return
        path = filedialog.asksaveasfilename(title="Filtrelenmi\u015f \u00f6l\u00e7\u00fcmleri aktar",
                                           defaultextension="." + format,
                                           filetypes=((format.upper(), "*." + format),))
        if path:
            try:
                logs.export_records(path, self.view, self.session.synthetic, format,
                                    source=self.session.source,
                                    estimated_timing=self.session.estimated_timing,
                                    clock_corrections=self.session.clock_corrections,
                                    queue_drops=self.session.queue_drops)
                self.status.configure(text=f"{len(self.view)} \u00f6rnek aktar\u0131ld\u0131", fg=TEAL)
            except (OSError, ValueError) as exc:
                messagebox.showerror("D\u0131\u015fa aktarma", str(exc))

    def open_acceptance_report(self, path):
        if read_document(path).get("kind") == "virtual_acceptance_batch":
            return show_batch(self.root, path, self.open_acceptance_report)
        recorded = load_acceptance(path)
        return AutomaticPanel(self.root, recorded, lambda: None,
                              replay=self.load_file, archived=True)

    def choose_acceptance_report(self):
        path = filedialog.askopenfilename(title="Kayitli otomatik test raporu",
                                          initialdir=str(DEFAULT_OUTPUT) if DEFAULT_OUTPUT.is_dir() else None,
                                          filetypes=(("JSON", "*.json"),))
        if path:
            try:
                self.open_acceptance_report(path)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Kayitli rapor", str(exc))

    def show_validation(self):
        try:
            return show_report(self.root)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Test raporu", str(exc))
            return None

    def update_scenarios(self):
        choices = available(self.virtual.profile) if self.virtual else {}
        self.scenario_choices = {value.label: name for name, value in choices.items()}
        labels = tuple(self.scenario_choices)
        active = self.auto_run is not None and self.auto_run.active
        self.scenario_box.configure(values=labels, state="readonly" if labels and not active else "disabled")
        self.scenario_button.configure(state="normal" if labels and not active else "disabled")
        for button in self.command_buttons:
            button.configure(state="disabled" if active else "normal")
        self.auto_button.configure(text="Testi Durdur" if active else "Oto Test",
                                   state="normal" if active or (self.virtual and self.virtual.profile in logs.host.PROFILES and not self.recorder) else "disabled")
        self.record_button.configure(state="normal" if self.virtual and not active else "disabled")
        if self.scenario.get() not in self.scenario_choices:
            self.scenario.set(labels[0] if labels else "Bu profilde aktif sensor yok / veri bekleniyor")

    def apply_virtual_scenario(self):
        if self.auto_run and self.auto_run.active:
            return False
        if not self.virtual:
            return False
        try:
            name = self.scenario_choices.get(self.scenario.get())
            self.virtual.apply_scenario(name)
            self.status.configure(text="Sanal girdi kuyrukta; telemetriyi izleyin", fg=MUTED)
            return True
        except (ValueError, RuntimeError) as exc:
            self.status.configure(text=str(exc), fg=RED)
            return False

    def toggle_auto_test(self):
        if self.auto_run and self.auto_run.active:
            self.cancel_auto_test()
            return
        try:
            DEFAULT_OUTPUT.mkdir(parents=True, exist_ok=True)
            self.start_auto_test(DEFAULT_OUTPUT)
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror("Otomatik test", str(exc))

    def start_auto_test(self, directory):
        if self.auto_run and self.auto_run.active:
            raise RuntimeError("A virtual test is already running")
        if not self.virtual or self.virtual.profile not in logs.host.PROFILES:
            raise ValueError("Automatic testing requires a connected known profile")
        if self.recorder:
            raise ValueError("Stop the manual capture before starting automatic testing")
        runner, elf = self.virtual.runner, self.virtual.elf
        profile = logs.host.PROFILES[self.virtual.profile]
        if self.auto_panel and self.auto_panel.window.winfo_exists():
            self.auto_panel.window.destroy()
        self.start_virtual(runner, elf)  # A fresh MCU gives a reproducible baseline.
        if not self.virtual:
            raise RuntimeError("Could not restart the virtual device")
        try:
            self.auto_run = AutomaticTest(self.virtual, directory, profile=profile)
            self.auto_panel = AutomaticPanel(self.root, self.auto_run, self.cancel_auto_test)
        except (OSError, ValueError, RuntimeError):
            self.stop_virtual()
            raise
        self.auto_signature = None
        self.refresh_auto()
        self.update_scenarios()
        return self.auto_run

    def cancel_auto_test(self):
        if self.auto_run and self.auto_run.active:
            self.auto_run.cancel()
            self.stop_virtual()  # Do not leave queued test actions running after cancel.
            self.refresh_auto()

    def refresh_auto(self):
        if not self.auto_run:
            return
        run = self.auto_run
        run.tick()
        if self.auto_panel:
            self.auto_panel.render()
        signature = (run.status, run.index, run.reason)
        if signature != self.auto_signature:
            self.auto_signature = signature
            if run.active:
                text = "Oto test %d/%d" % (max(0, run.index + 1), len(run.results))
                color = AMBER
            else:
                passed = sum(item["status"] == "passed" for item in run.results)
                text = "Oto test: %s (%d/%d)" % (run.status, passed, len(run.results))
                color = TEAL if run.status == "passed" else RED
            self.status.configure(text=text, fg=color)
            self.update_scenarios()

    def choose_virtual(self):
        if self.loading:
            return
        if self.virtual:
            self.stop_virtual()
            self.status.configure(text="Sanal cihaz durduruldu; kay\u0131t incelenebilir", fg=MUTED)
            return
        runner = filedialog.askopenfilename(title="simavr runner y\u00fcr\u00fct\u00fclebilir dosyas\u0131")
        if not runner:
            return
        elf = filedialog.askopenfilename(title="Arduino ELF dosyas\u0131", filetypes=(("ELF", "*.elf"),))
        if elf:
            self.start_virtual(runner, elf)

    def start_virtual(self, runner, elf):
        self.stop_virtual()
        self.stop_recording()
        self.set_session(logs.Session(name="Sanal cihaz / " + Path(elf).name, source="simavr"))
        self.live_clock = None
        try:
            device = VirtualDevice(runner, elf)
            device.start()
            self.virtual = device
            self.root.minsize(1000, 900)
            self.update_scenarios()
            self.virtual_button.configure(text="Sanal\u0131 Durdur")
            self.speed_box.configure(state="disabled")
            self.rewind_button.configure(state="disabled")
            self.step_button.configure(state="disabled")
            self.scale.configure(state="disabled")
            self.source_badge.configure(text="SIMAVR / SANAL C\u0130HAZ", fg=TEAL)
            self.virtual_controls.pack(fill="x", pady=(10, 0), side="bottom", before=self.player_frame)
            self.record_button.configure(state="normal")
            self.status.configure(text="Sanal cihaz ba\u015flat\u0131l\u0131yor...", fg=MUTED)
            self.update_position()
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.configure(text=str(exc), fg=RED)

    def stop_virtual(self):
        if self.auto_run and self.auto_run.active:
            self.auto_run.cancel()
        if self.virtual:
            self.stop_recording()
            device = self.virtual
            device.stop()
            if not device.join(3):
                self.status.configure(text="Sanal cihaz kapanmay\u0131 bekliyor", fg=AMBER)
            self.virtual = None
            self.root.minsize(1000, 820)
            self.update_scenarios()
            self.virtual_button.configure(text="Sanal Cihaz")
            self.speed_box.configure(state="readonly")
            self.rewind_button.configure(state="normal")
            self.step_button.configure(state="normal")
            self.scale.configure(state="normal")
            self.player.pause()
            self.virtual_controls.pack_forget()
            self.record_button.configure(state="disabled")
            self.source_badge.configure(text="KAYIT / SIMAVR", fg=AMBER)

    def send_virtual(self, command, data=0):
        if self.auto_run and self.auto_run.active:
            return False
        if not self.virtual:
            self.status.configure(text="Komutlar yaln\u0131zca sanal cihazda kullan\u0131l\u0131r", fg=AMBER)
            return False
        try:
            self.virtual.send(command, data)
            self.status.configure(text="Sanal komut kuyrukta; ACK de\u011fil", fg=MUTED)
            return True
        except (ValueError, RuntimeError) as exc:
            self.status.configure(text=str(exc), fg=RED)
            return False

    def toggle_record(self):
        if self.auto_run and self.auto_run.active:
            return
        if self.recorder:
            self.stop_recording()
            return
        if not self.virtual:
            return
        path = filedialog.asksaveasfilename(title="Sanal ak\u0131\u015f\u0131 kaydet", defaultextension=".jsonl",
                                           filetypes=(("JSONL", "*.jsonl"),))
        if path:
            try:
                self.recorder = EventRecorder(path, "simavr")
                self.record_button.configure(text="Kayd\u0131 Durdur", bg=RED, fg=BG)
                self.status.configure(text="Sanal ak\u0131\u015f kaydediliyor", fg=TEAL)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Kay\u0131t", str(exc))

    def stop_recording(self):
        if self.recorder:
            recorder = self.recorder
            self.recorder = None
            try:
                recorder.write("metadata", {"source": "simavr", "queue_drops": self.session.queue_drops})
            except (OSError, ValueError) as exc:
                self.status.configure(text=str(exc), fg=RED)
            finally:
                try:
                    recorder.close()
                except OSError as exc:
                    self.status.configure(text=str(exc), fg=RED)
            self.record_button.configure(text="Sanal Ak\u0131\u015f\u0131 Kaydet", bg=EDGE, fg=TEXT)

    def ingest_virtual(self):
        changed = False
        device = self.virtual
        self.update_scenarios()
        self.session.queue_drops = device.dropped
        for kind, data in device.poll():
            if self.auto_run and self.auto_run.active:
                self.auto_run.feed(kind, data)
            if self.recorder:
                try:
                    self.recorder.write(kind, data)
                except (OSError, ValueError) as exc:
                    self.stop_recording()
                    self.status.configure(text="Kay\u0131t durdu: " + str(exc), fg=RED)
            if kind == "telemetry":
                if self.live_clock is None:
                    self.live_clock = time.monotonic()
                elapsed = time.monotonic() - self.live_clock
                self.session.records.append(logs.Record(elapsed, logs.canonical(data),
                                                       datetime.now(timezone.utc).isoformat()))
                if len(self.session.records) > 3600:
                    del self.session.records[:-3600]
                changed = True
            elif kind == "scenario":
                self.status.configure(text="Sanal girdiler uygulandi; FAULT icin RESET gerekebilir", fg=AMBER)
            elif kind == "invalid":
                self.session.invalid_lines += 1
                self.status.configure(text="Ge\u00e7ersiz sanal veri atland\u0131", fg=AMBER)
                changed = True
            elif kind == "error":
                self.status.configure(text="Sanal cihaz: " + str(data), fg=RED)
            elif kind == "sent":
                self.status.configure(text="Sanal komut g\u00f6nderildi; telemetriyi izleyin", fg=MUTED)
            elif kind == "connected":
                self.status.configure(text="Sanal ak\u0131\u015f a\u00e7\u0131k; fiziksel port yok", fg=TEAL)
            elif kind == "disconnected":
                self.stop_recording()
                self.stop_virtual()
        if self.virtual is device and device.thread and not device.thread.is_alive():
            self.stop_virtual()
        if changed:
            self.player.duration = self.session.duration
            self.player.seek(self.session.duration)
            self.scale.configure(to=max(0.001, self.session.duration))
            self.apply_filters()

    def tick(self):
        if self.closed:
            return
        if self.loading:
            try:
                kind, value = self.loader_results.get_nowait()
                self.loading = False
                if kind == "loaded":
                    self.set_session(value)
                    self.status.configure(text="Kay\u0131t haz\u0131r", fg=TEAL)
                else:
                    self.status.configure(text=value[:100], fg=RED)
            except queue.Empty:
                pass
        if self.virtual:
            self.ingest_virtual()
        else:
            self.player.tick()
        self.refresh_auto()
        self.update_position()
        self.tick_id = self.root.after(100, self.tick)

    def close(self):
        if self.closed:
            return
        self.loader_cancel.set()
        self.stop_virtual()
        self.stop_recording()
        self.closed = True
        for pending in (self.tick_id, self.plot_id):
            if pending:
                try:
                    self.root.after_cancel(pending)
                except tk.TclError:
                    pass
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--file", type=Path, help="Recorded JSONL or raw telemetry")
    source.add_argument("--report", type=Path, help="Read-only recorded acceptance JSON")
    source.add_argument("--demo", action="store_true", help="Synthetic offline demo (default)")
    parser.add_argument("--runner", type=Path, help="Optional headless simulator executable")
    parser.add_argument("--elf", type=Path, help="ELF for the explicitly selected virtual device")
    args = parser.parse_args(argv)
    if bool(args.runner) != bool(args.elf):
        parser.error("--runner and --elf must be provided together")
    if args.runner and (args.file or args.demo or args.report):
        parser.error("Choose a recording/demo or a virtual device, not both")
    if args.runner and (not args.runner.is_file() or not args.elf.is_file()):
        parser.error("Simulator runner and ELF must exist")
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        parser.exit(1, "Desktop display / Tk unavailable: " + str(exc) + "\n")
    app = Dashboard(root)
    if args.report:
        try:
            app.open_acceptance_report(args.report)
        except (OSError, ValueError) as exc:
            app.close()
            parser.exit(1, "Report: " + str(exc) + "\n")
    elif args.file:
        app.load_file(args.file)
    elif args.runner:
        app.start_virtual(args.runner, args.elf)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
