"""Progress or archived evidence window; no background timers or transport."""
import json
import tkinter as tk
from tkinter import ttk, messagebox

NAMES = {0: "IDLE", 1: "AUTO", 2: "MANUAL", 3: "ALARM", 4: "FAULT"}
STATUS = {"pending": "Bekliyor", "running": "Calisiyor", "passed": "Gecti",
          "failed": "Kaldi", "cancelled": "Iptal", "incomplete": "Tamamlanmamis"}


class AutomaticPanel:
    def __init__(self, root, run, cancel, replay=None, archived=False):
        self.window = tk.Toplevel(root)
        self.window.title("ArduCore | " + ("Kayitli oto test" if archived else "Otomatik sanal test"))
        self.window.geometry("890x700")
        self.window.minsize(800, 640)
        self.run, self.last = run, None
        self.variables = []
        ttk.Label(self.window, text=run.profile + " / " + ("kayitli test" if archived else "otomatik sanal test"),
                  font=("", 14, "bold")).pack(anchor="w", padx=16, pady=(16, 8))
        description = ("Kayitli yazilim gozlemi; guncel CI durumu veya fiziksel dogrulama degildir." if archived else
                       "Gercek ELF, sanal girdiler. Fiziksel dogrulama degildir. RESET adimlari bu teste dahildir.")
        ttk.Label(self.window, text=description, wraplength=850).pack(anchor="w", padx=16, pady=(0, 8))
        for key, label in (("elf_sha256", "ELF SHA-256"), ("runner_sha256", "Runner SHA-256")):
            value = tk.StringVar(value=label + ": " + run.provenance[key])
            self.variables.append(value)
            ttk.Entry(self.window, textvariable=value, state="readonly").pack(fill="x", padx=16, pady=1)

        plan_value = tk.StringVar(value="Plan SHA-256: " + (run.plan_sha256 or "eski kayitta yok"))
        self.variables.append(plan_value)
        ttk.Entry(self.window, textvariable=plan_value, state="readonly").pack(fill="x", padx=16, pady=1)

        footer = ttk.Frame(self.window)
        footer.pack(fill="x", side="bottom", padx=16, pady=(8, 12))
        self.detail = ttk.Label(footer, wraplength=850)
        self.detail.pack(anchor="w", pady=(0, 8))
        self.summary = ttk.Label(footer, wraplength=850)
        self.summary.pack(anchor="w", pady=(0, 8))
        path = getattr(run, "path", run.directory / "report.json")
        self.path_variable = tk.StringVar(value=str(path))
        ttk.Entry(footer, textvariable=self.path_variable, state="readonly").pack(fill="x")
        buttons = ttk.Frame(footer)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Atlanan kontroller", command=self.skipped,
                   state="normal" if run.skipped else "disabled").pack(side="left")
        self.replay_button = None
        if archived and replay:
            def open_capture():
                try:
                    replay(run.capture())
                except (OSError, ValueError) as exc:
                    messagebox.showerror("Telemetri", str(exc), parent=self.window)
            self.replay_button = ttk.Button(buttons, text="Telemetriyi ac", command=open_capture)
            self.replay_button.pack(side="left", padx=10)
            label = "Log SHA-256 kayitli" if run.telemetry_sha256 else "Eski kayit: log SHA-256 yok"
            ttk.Label(buttons, text=label).pack(side="left")

        table_frame = ttk.Frame(self.window)
        table_frame.pack(fill="both", expand=True, padx=16)
        self.table = ttk.Treeview(table_frame, columns=("step", "expected", "observed", "status"), show="headings", height=11)
        for name, title, width in (("step", "Adim", 245), ("expected", "Beklenen durum", 120),
                                   ("observed", "Gozlenen / cm / C", 260), ("status", "Sonuc", 100)):
            self.table.heading(name, text=title)
            self.table.column(name, width=width, minwidth=80)
        self.table.tag_configure("passed", foreground="#087f66")
        self.table.tag_configure("failed", foreground="#be2348")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _event: self.details())

        def close():
            cancel()
            self.window.destroy()
        self.window.protocol("WM_DELETE_WINDOW", close)
        self.render()

    def skipped(self):
        messagebox.showinfo("Atlanan kontroller",
                            "\n\n".join(item["name"] + ": " + item["reason"] for item in self.run.skipped),
                            parent=self.window)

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
        self.summary.configure(text="%s | %d/%d gecti | Atlanan grup: %d\n%s" %
                               (STATUS[run.status], passed, len(run.results), len(run.skipped), run.reason[:300]))
        self.details()
