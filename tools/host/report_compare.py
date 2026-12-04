"""Read-only comparison of validated acceptance reports; never opens a device."""
import argparse
import json
import hashlib
from pathlib import Path
from types import SimpleNamespace
from acceptance_reports import load_acceptance, read_document, integer
from acceptance_batches import load_batch
from validation_reports import digest


def read_run(path):
    data = read_document(path)
    if data.get("kind") == "virtual_acceptance_run":
        run = load_acceptance(path)
        run.kind = data["kind"]
        return run
    if (data.get("kind") not in ("simavr_instruction_soak", "simavr_boundary_sweep") or
        type(data.get("schema_version")) is not int or data["schema_version"] != 2 or
        data.get("source") != "simavr" or data.get("hardware_accessed") is not False or data.get("gpu_used") is not False or
        data.get("profile") not in ("full", "uart", "distance", "temperature", "buzzer", "servo") or
        data.get("status") not in ("passed", "failed", "cancelled", "running")):
        raise ValueError("Unsupported scenario report")
    definition = digest(data.get("definition_sha256"))
    plan = digest(data.get("plan_sha256"))
    computed = hashlib.sha256(json.dumps({"kind": data["kind"], "profile": data["profile"],
        "parameters": data.get("parameters"), "definition_sha256": definition}, sort_keys=True).encode()).hexdigest()
    if plan != computed:
        raise ValueError("Scenario plan hash contradicts its definition")
    assertions = integer(data.get("assertions", 0), 100000)
    integer(data.get("operations", 0), 100000)
    if data["status"] == "passed" and (not assertions or not data.get("trace_sha256")):
        raise ValueError("Passing scenario requires assertions and a trace hash")
    if data.get("trace_sha256"):
        digest(data["trace_sha256"])
    return SimpleNamespace(kind=data["kind"], profile=data["profile"], status=data["status"],
        plan_sha256=plan, provenance={key: digest(data.get(key)) for key in ("runner_sha256", "firmware_sha256")},
        results=[{"name": "scenario", "status": data["status"], "observed": {"assertions": assertions}}])


def compare_runs(baseline, candidate):
    before, after = read_run(baseline), read_run(candidate)
    comparable = bool(before.plan_sha256 and before.plan_sha256 == after.plan_sha256
                      and before.profile == after.profile and before.kind == after.kind)
    rows = []
    for index in range(max(len(before.results), len(after.results))):
        old = before.results[index] if index < len(before.results) else {}
        new = after.results[index] if index < len(after.results) else {}
        first, second = old.get("status", "missing"), new.get("status", "missing")
        outcome = "informational"
        if comparable:
            outcome = "unchanged"
            if second not in ("passed", "failed"):
                outcome = "missing_evidence"
            elif second == "failed":
                outcome = "regression" if first == "passed" else "unchanged_failure"
            elif first != "passed":
                outcome = "improvement"
        old_observed, new_observed = old.get("observed") or {}, new.get("observed") or {}
        deltas = {key: new_observed[key] - value for key, value in old_observed.items()
                  if type(value) in (int, float) and type(new_observed.get(key)) in (int, float)}
        rows.append({"name": new.get("name", old.get("name", "")),
                     "baseline": first, "candidate": second, "outcome": outcome,
                     "baseline_observed": old.get("observed"), "candidate_observed": new.get("observed"),
                     "observed_deltas": deltas})
    return {"kind": "acceptance_comparison", "schema_version": 1,
            "comparable": comparable, "profile": after.profile,
            "baseline_profile": before.profile, "baseline_status": before.status,
            "candidate_status": after.status, "baseline_plan": before.plan_sha256,
            "candidate_plan": after.plan_sha256,
            "artifacts_changed": before.provenance != after.provenance,
            "baseline_artifacts": before.provenance, "candidate_artifacts": after.provenance,
            "verdict": "incomparable" if not comparable else "passed" if after.status == "passed" else "failed",
            "rows": rows}


def compare(baseline, candidate):
    first = read_document(baseline)
    second = read_document(candidate)
    batches = [item.get("kind") == "virtual_acceptance_batch" for item in (first, second)]
    if any(batches) and not all(batches):
        raise ValueError("Choose two individual reports or two batches")
    if not any(batches):
        return compare_runs(baseline, candidate)
    before, after = load_batch(baseline), load_batch(candidate)
    indexed = [{(entry["iteration"], entry["profile"]): entry for entry in batch["entries"]} for batch in (before, after)]
    comparable = indexed[0].keys() == indexed[1].keys()
    rows, changed = [], False
    for key in sorted(indexed[0].keys() | indexed[1].keys()):
        old, new = (mapping.get(key) for mapping in indexed)
        if old and new and old["path"] and new["path"]:
            result = compare_runs(old["path"], new["path"])
            for entry in (old, new):
                recorded = load_acceptance(entry["path"])
                if (recorded.profile != entry["profile"] or recorded.status != entry["status"] or
                    len(recorded.results) != entry["total"] or
                    sum(row["status"] == "passed" for row in recorded.results) != entry["passed"]):
                    raise ValueError("Individual report contradicts batch index")
            comparable = comparable and result["comparable"]
            changed = changed or result["artifacts_changed"]
            rows.extend(dict(row, name="%s/%s: %s" % (*key, row["name"])) for row in result["rows"])
        else:
            comparable = False
            rows.append({"name": "%s/%s" % key, "baseline": old["status"] if old else "missing",
                         "candidate": new["status"] if new else "missing", "outcome": "missing_or_failed_evidence"})
    return {"kind": "batch_comparison", "schema_version": 1, "comparable": comparable,
            "profile": "batch", "baseline_profile": "batch", "artifacts_changed": changed,
            "candidate_status": after["status"], "baseline_status": before["status"],
            "verdict": "incomparable" if not comparable else "passed" if after["status"] == "passed" else "failed",
            "rows": rows}


def show_comparison(parent):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    baseline = filedialog.askopenfilename(parent=parent, title="Onceki kabul raporu", filetypes=[("JSON", "*.json")])
    if not baseline:
        return
    candidate = filedialog.askopenfilename(parent=parent, title="Yeni kabul raporu", filetypes=[("JSON", "*.json")])
    if not candidate:
        return
    try:
        data = compare(baseline, candidate)
    except (OSError, ValueError) as exc:
        messagebox.showerror("Rapor karsilastirma", str(exc), parent=parent)
        return
    window = tk.Toplevel(parent)
    window.title("Kabul raporu karsilastirma")
    window.geometry("900x500")
    text = ("Sonuc: %s | Profil: %s -> %s | Firmware/runner farkli: %s\nOnceki durum: %s | Yeni durum: %s\n"
            "Onceki: %s\nYeni: %s" % (data["verdict"], data["baseline_profile"], data["profile"],
                data["artifacts_changed"], data["baseline_status"], data["candidate_status"], baseline, candidate))
    tk.Label(window, text=text, anchor="w", justify="left", wraplength=860).pack(fill="x", padx=12, pady=12)
    table = ttk.Treeview(window, columns=("step", "before", "after", "result"), show="headings")
    for column, label in zip(table["columns"], ("Adim", "Onceki", "Yeni", "Degisim")):
        table.heading(column, text=label)
    table.tag_configure("regression", foreground="#be2348")
    table.tag_configure("improvement", foreground="#087f66")
    table.tag_configure("missing_evidence", foreground="#9c6500")
    scrollbar = ttk.Scrollbar(window, command=table.yview)
    table.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    for index, row in enumerate(data["rows"]):
        table.insert("", "end", iid=str(index), values=tuple(row[key] for key in ("name", "baseline", "candidate", "outcome")), tags=(row["outcome"],))
    table.pack(fill="both", expand=True, padx=12, pady=12)
    details = tk.Text(window, height=6, wrap="word", state="disabled")
    details.pack(fill="x", padx=12)
    def selection(_event=None):
        selected = table.selection()
        if selected:
            details.configure(state="normal")
            details.delete("1.0", "end")
            details.insert("1.0", json.dumps(data["rows"][int(selected[0])], indent=2))
            details.configure(state="disabled")
    table.bind("<<TreeviewSelect>>", selection)
    def export():
        destination = filedialog.asksaveasfilename(parent=window, title="Karsilastirmayi kaydet", defaultextension=".json")
        if destination:
            try:
                with Path(destination).open("x") as stream:
                    json.dump(data, stream, indent=2, allow_nan=False)
            except OSError as exc:
                messagebox.showerror("Kayit", str(exc), parent=window)
    ttk.Button(window, text="JSON disa aktar", command=export).pack(pady=8)
    return window


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        data = compare(args.baseline, args.candidate)
        rendered = json.dumps(data, indent=2, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x") as stream:
                stream.write(rendered)
        print(rendered, end="")
        return 3 if not data["comparable"] else 0 if data["verdict"] == "passed" else 1
    except (OSError, ValueError) as exc:
        parser.exit(2, str(exc) + "\n")
