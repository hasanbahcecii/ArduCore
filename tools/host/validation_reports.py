"""Bounded read-only viewer for all-profile simulation/stack evidence."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORT = ROOT / "docs/evidence/profile-matrix.json"
MAX_BYTES = 1024 * 1024
PROFILES = ("full", "uart", "distance", "temperature", "buzzer", "servo")


def number(value, label, maximum=1048576):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Invalid report field: " + label)
    return value


def digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Missing or invalid artifact SHA-256")
    return value


def load_report(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("Report must be a regular file")
    with path.open("rb") as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Report exceeds 1 MiB")
    try:
        data = json.loads(raw)
        if data["kind"] != "all_profile_instruction_and_stack_scenarios":
            raise ValueError("Unsupported report kind")
        budget = number(data["minimum_gap_budget"], "gap budget")
        if not budget:
            raise ValueError("Missing gap budget")
        runner = digest(data["runner_sha256"])
        profiles = data["profiles"]
        if not isinstance(profiles, list) or len(profiles) != 6:
            raise ValueError("Expected exactly six profile observations")
        rows = {}
        for item in profiles:
            name = item["profile"]
            if name not in PROFILES or name in rows or type(item["profile_id"]) is not int or item["profile_id"] != PROFILES.index(name):
                raise ValueError("Duplicate or mismatched profile")
            memory = item["memory"]
            values = [number(memory[key], key) for key in
                      ("static_bytes", "observed_stack_bytes", "minimum_gap_bytes")]
            sram = number(memory["sram_bytes"], "SRAM")
            if not sram or sum(values) > sram:
                raise ValueError("Inconsistent memory observation")
            checks = number(item["state_checkpoints"], "checkpoints", 10000)
            if not checks:
                raise ValueError("Missing state checkpoints")
            rows[name] = (name, checks, *values, digest(item["elf_sha256"]))
        return {"path": path, "budget": budget, "runner": runner,
                "rows": [rows[name] for name in PROFILES]}
    except (KeyError, TypeError, AttributeError, UnicodeError, RecursionError) as exc:
        raise ValueError("Malformed simulation report") from exc


def show_report(root, path=DEFAULT_REPORT):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    window = tk.Toplevel(root)
    window.title("ArduCore | Yazilim dogrulama raporu")
    window.geometry("850x440")
    window.minsize(750, 400)
    title = ttk.Label(window, text="Gozlemlenen AVR test / SRAM sonuclari", font=("", 14, "bold"))
    title.pack(anchor="w", padx=18, pady=(18, 8))
    provenance = ttk.Label(window, wraplength=800)
    provenance.pack(anchor="w", padx=18, pady=(0, 10))
    columns = ("profile", "checks", "static", "stack", "gap", "elf")
    table = ttk.Treeview(window, columns=columns, show="headings", height=6)
    for key, label, width in zip(columns, ("Profil", "Kontrol", "Statik B", "Stack B", "Bosluk B", "ELF SHA-256"),
                                  (100, 80, 90, 90, 90, 300)):
        table.heading(key, text=label)
        table.column(key, width=width, minwidth=65, stretch=key == "elf")
    table.tag_configure("low", foreground="#bd2845")
    table.pack(fill="both", expand=True, padx=18)
    summary = ttk.Label(window, wraplength=800)
    summary.pack(anchor="w", padx=18, pady=10)
    ttk.Label(window, text="Kayitli yazilim gozlemi; guncel CI durumu veya fiziksel dogrulama degildir.",
              wraplength=800).pack(anchor="w", padx=18, pady=(0, 8))

    def render(selected):
        report = load_report(selected)
        table.delete(*table.get_children())
        for row in report["rows"]:
            table.insert("", "end", values=row[:-1] + (row[-1][:24] + "...",),
                         tags=("low",) if row[4] < report["budget"] else ())
        provenance.configure(text=str(report["path"]))
        summary.configure(text="Bosluk butcesi: %d B | Runner SHA-256: %s" %
                          (report["budget"], report["runner"]))
        return report

    def choose():
        selected = filedialog.askopenfilename(parent=window, title="Profil raporu ac",
                                               filetypes=(("JSON", "*.json"),))
        if selected:
            try:
                render(selected)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Rapor", str(exc), parent=window)

    ttk.Button(window, text="Baska rapor ac", command=choose).pack(anchor="w", padx=18, pady=(0, 14))
    try:
        render(path)
    except (OSError, ValueError):
        window.destroy()
        raise
    return window
