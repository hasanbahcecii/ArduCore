"""Read-only batch index. Report references cannot escape the batch directory."""
from pathlib import Path

from acceptance_plan import PROFILES
from acceptance_reports import read_document, integer, text, load_acceptance


def load_batch(path):
    path = Path(path)
    data = read_document(path)
    try:
        if (data["kind"] != "virtual_acceptance_batch" or type(data["schema_version"]) is not int or
            data["schema_version"] != 1 or data["source"] != "simavr" or data["hardware_verified"] is not False):
            raise ValueError("Unsupported batch report")
        profiles = data["profiles"]
        if (not isinstance(profiles, list) or not 1 <= len(profiles) <= 6 or
            any(profile not in PROFILES for profile in profiles) or len(set(profiles)) != len(profiles)):
            raise ValueError("Invalid batch profile list")
        repeat = integer(data["repeat"], 20)
        if not repeat:
            raise ValueError("Missing batch repetitions")
        status = data["status"]
        if status not in ("running", "passed", "failed", "cancelled"):
            raise ValueError("Invalid batch status")
        expected = {(iteration, profile) for iteration in range(1, repeat+1) for profile in profiles}
        runs, not_run = data["runs"], data["not_run"]
        if not isinstance(runs, list) or not isinstance(not_run, list) or len(runs)+len(not_run) > 120:
            raise ValueError("Invalid batch entries")
        entries, seen = [], set()
        for item, missing in [(item, False) for item in runs] + [(item, True) for item in not_run]:
            iteration = integer(item["iteration"], repeat)
            profile = item["profile"]
            key = (iteration, profile)
            if key not in expected or key in seen:
                raise ValueError("Duplicate or unrequested batch entry")
            seen.add(key)
            outcome = "not_run" if missing else item["status"]
            if outcome not in ("passed", "failed", "cancelled", "not_run"):
                raise ValueError("Invalid batch entry result")
            reason = text(item.get("reason", ""))
            reference = item.get("report")
            if reference is not None:
                reference = text(reference, 1024)
                relative = Path(reference)
                if relative.is_absolute() or ".." in relative.parts or relative.name != "report.json":
                    raise ValueError("Unsafe batch report reference")
                resolved = (path.parent / relative).resolve()
                if not resolved.is_relative_to(path.parent.resolve()):
                    raise ValueError("Batch report reference escapes its directory")
            passed = integer(item.get("passed_steps", 0), 64)
            total = integer(item.get("applicable_steps", 0), 64)
            if passed > total or (outcome == "passed" and (not total or passed != total or not reference)):
                raise ValueError("Passed entry has incomplete evidence")
            entries.append({"iteration": iteration, "profile": profile, "status": outcome,
                            "reason": reason, "passed": passed, "total": total,
                            "path": path.parent / reference if reference else None})
        if status == "passed" and (seen != expected or any(item["status"] != "passed" for item in entries)):
            raise ValueError("Passed batch has incomplete results")
        for iteration, profile in sorted(expected - seen):
            entries.append({"iteration": iteration, "profile": profile, "status": "incomplete",
                            "reason": "No checkpoint saved for this requested task",
                            "passed": 0, "total": 0, "path": None})
        return {"path": path, "status": "incomplete" if status == "running" else status,
                "entries": sorted(entries, key=lambda item: (item["iteration"], PROFILES.index(item["profile"])))}
    except (KeyError, TypeError, AttributeError, RecursionError, RuntimeError) as exc:
        raise ValueError("Malformed batch report") from exc


def show_batch(root, path, open_run):
    import tkinter as tk
    from tkinter import ttk, messagebox
    batch = load_batch(path)
    window = tk.Toplevel(root)
    window.title("ArduCore | Kayitli toplu test")
    window.geometry("920x500")
    passed = sum(item["status"] == "passed" for item in batch["entries"])
    heading = "Toplu test / %s | %d/%d kosu gecti" % (batch["status"], passed, len(batch["entries"]))
    ttk.Label(window, text=heading, font=("", 14, "bold")).pack(anchor="w", padx=16, pady=12)
    ttk.Label(window, text="Kayitli yazilim gozlemi; guncel CI veya fiziksel dogrulama degildir.").pack(anchor="w", padx=16)
    value = tk.StringVar(value=str(path))
    window.report_path_variable = value
    ttk.Entry(window, textvariable=value, state="readonly").pack(fill="x", padx=16, pady=8)
    frame = ttk.Frame(window)
    frame.pack(fill="both", expand=True, padx=16)
    table = ttk.Treeview(frame, columns=("iteration", "profile", "status", "checks", "reason"), show="headings")
    for key, label, width in (("iteration", "Tur", 50), ("profile", "Profil", 100),
                              ("status", "Sonuc", 110), ("checks", "Kontrol", 80), ("reason", "Aciklama", 500)):
        table.heading(key, text=label)
        table.column(key, width=width, minwidth=40)
    scrollbar = ttk.Scrollbar(frame, command=table.yview)
    table.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    table.pack(side="left", fill="both", expand=True)
    table.tag_configure("passed", foreground="#087f66")
    table.tag_configure("failed", foreground="#be2348")
    for index, item in enumerate(batch["entries"]):
        table.insert("", "end", iid=str(index), values=(item["iteration"], item["profile"], item["status"],
                     "%d/%d" % (item["passed"], item["total"]), item["reason"]), tags=(item["status"],))
    def choose(_event=None):
        selection = table.selection()
        if selection:
            selected = batch["entries"][int(selection[0])]
            if selected["path"] is None:
                messagebox.showinfo("Rapor", selected["reason"] or "Bu adimda rapor olusmadi", parent=window)
                return
            try:
                recorded = load_acceptance(selected["path"])
                if recorded.profile != selected["profile"]:
                    raise ValueError("Individual report profile contradicts batch index")
                if selected["status"] == "passed" and (recorded.status != "passed" or
                    len(recorded.results) != selected["total"] or
                    sum(row["status"] == "passed" for row in recorded.results) != selected["passed"]):
                    raise ValueError("Individual result contradicts passed batch entry")
                open_run(selected["path"])
            except (OSError, ValueError) as exc:
                messagebox.showerror("Rapor", str(exc), parent=window)
    table.bind("<Double-1>", choose)
    ttk.Button(window, text="Secili kosuyu ac", command=choose).pack(anchor="w", padx=16, pady=12)
    window.report_table = table
    return window
