"""Read-only progress window; the main dashboard owns test lifecycle/timers."""
import json
import tkinter as tk
from tkinter import ttk

NAMES = {0: "IDLE", 1: "AUTO", 2: "MANUAL", 3: "ALARM", 4: "FAULT"}
STATUS = {"pending": "Bekliyor", "running": "Calisiyor", "passed": "Gecti",
          "failed": "Kaldi", "cancelled": "Iptal"}


class AutomaticPanel:
    def __init__(self, root, run, cancel):
        self.window = tk.Toplevel(root)
        self.window.title("ArduCore | Otomatik sanal test")
        self.window.geometry("870x530")
        self.window.minsize(790, 500)
        ttk.Label(self.window, text="Full profil / otomatik sanal test", font=("", 14, "bold")).pack(anchor="w", padx=16, pady=(16, 8))
        ttk.Label(self.window, text="Gercek ELF, sanal girdiler. Fiziksel dogrulama degildir. RESET adimlari bu teste dahildir.").pack(anchor="w", padx=16, pady=(0, 10))
        self.table = ttk.Treeview(self.window, columns=("step", "expected", "observed", "status"), show="headings", height=11)
        for name, title, width in (("step", "Adim", 245), ("expected", "Beklenen durum", 120),
                                   ("observed", "Gozlenen / cm / C", 260), ("status", "Sonuc", 100)):
            self.table.heading(name, text=title)
            self.table.column(name, width=width, minwidth=80)
        self.table.tag_configure("passed", foreground="#087f66")
        self.table.tag_configure("failed", foreground="#be2348")
        self.table.pack(fill="both", expand=True, padx=16)
        self.detail = ttk.Label(self.window, wraplength=820)
        self.detail.pack(anchor="w", padx=16, pady=8)
        self.summary = ttk.Label(self.window, wraplength=820)
        self.summary.pack(anchor="w", padx=16, pady=(0, 10))
        self.run = run
        self.last = None
        self.table.bind("<<TreeviewSelect>>", lambda _event: self.details())
        def close():
            cancel()
            self.window.destroy()
        self.window.protocol("WM_DELETE_WINDOW", close)
        self.render()

    def details(self):
        selected = self.table.selection()
        if selected:
            item = self.run.results[int(selected[0])]
            observed = self.run.observed if self.run.active and int(selected[0]) == self.run.index else item.get("observed")
            self.detail.configure(text="Beklenen: " + json.dumps(item["expected"]) +
                                  "\nGozlenen: " + json.dumps(observed, ensure_ascii=False))

    def render(self):
        if not self.window.winfo_exists():
            return
        run = self.run
        signature = (run.status, run.index, run.reason, json.dumps(run.results), json.dumps(run.observed))
        if signature == self.last:
            return
        self.last = signature
        for i, item in enumerate(run.results):
            observed = run.observed if run.active and i == run.index else item["observed"]
            text = "-" if not observed else "%s / %s / %s" % (
                NAMES.get(observed.get("state"), "?"), observed.get("dist"), observed.get("temp"))
            values = (item["name"], NAMES[item["expected"]["state"]], text, STATUS[item["status"]])
            if self.table.exists(str(i)):
                self.table.item(str(i), values=values, tags=(item["status"],))
            else:
                self.table.insert("", "end", iid=str(i), values=values, tags=(item["status"],))
        passed = sum(item["status"] == "passed" for item in run.results)
        self.summary.configure(text="%s | %d/%d gecti\n%s\n%s" %
                               (STATUS[run.status], passed, len(run.results), run.reason, run.directory))
        self.details()
