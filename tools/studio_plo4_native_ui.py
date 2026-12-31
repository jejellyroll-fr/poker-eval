"""Studio window for the bounded native fixed-bet river bridge."""
import json
from pathlib import Path
import queue
import threading

import studio_plo4_native as native
from studio_strategy_locks import write_once


def launch(parent):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    win = tk.Toplevel(parent)
    win.title("PLO4 native fixed-bet river locks")
    frame = ttk.Frame(win, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Fixed-bet river · explicit hand locks · unrestricted BR reported").pack(anchor="w")
    status = tk.StringVar(value="Load a synthetic native configuration.")
    ttk.Label(frame, textvariable=status, wraplength=680).pack(anchor="w", pady=6)
    key = tk.StringVar(value="1")
    ttk.Label(frame, text="Infoset: 0 P0 open, 1 P0 facing, 2 P1 open, 3 P1 facing").pack(anchor="w")
    ttk.Combobox(frame, textvariable=key, values=("0", "1", "2", "3"), state="readonly").pack(anchor="w")
    ttk.Label(frame, text="Action 0 probabilities in range order (check or fold). Use - for free hands.").pack(anchor="w")
    mix = tk.StringVar()
    ttk.Entry(frame, textvariable=mix, width=65).pack(fill="x")
    pending = {}
    pending_text = tk.StringVar(value="No pending range locks.")
    ttk.Label(frame, textvariable=pending_text, wraplength=680).pack(anchor="w", pady=4)
    lock_controls = ttk.Frame(frame)
    lock_controls.pack(fill="x")
    details = tk.Text(frame, width=85, height=14)
    details.pack(fill="both", expand=True, pady=6)
    controls = ttk.Frame(frame)
    controls.pack(fill="x")
    state = {"config": None, "baseline": None, "scenario": None, "result": None, "cancel": None}
    messages = queue.Queue()

    def display(value):
        details.delete("1.0", "end")
        details.insert("end", json.dumps(value, indent=2))

    def show_pending():
        pending_text.set("Pending infosets: " + ", ".join(map(str, sorted(pending)))
                         if pending else "No pending range locks.")

    def add_lock():
        if not state["baseline"] or state["cancel"]:
            return
        try:
            values = [None if p.strip() == "-" else float(p.strip()) for p in mix.get().split(",")]
            item = {"key": int(key.get()), "action0": values}
            native.checked_locks(state["config"], item)
            pending[item["key"]] = item
            show_pending()
            edited()
            status.set("Range lock added to the pending scenario.")
        except (ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Lock", str(exc), parent=win)

    def remove_lock():
        if state["cancel"]:
            return
        pending.pop(int(key.get()), None)
        show_pending()
        edited()

    def clear_locks():
        if state["cancel"]:
            return
        pending.clear()
        show_pending()
        edited()

    def preview(*unused):
        if state["cancel"]:
            state["cancel"].set()
        existing = pending.get(int(key.get()))
            mix.set(", ".join("-" if p is None else str(p) for p in existing["action0"]) if existing else "")
        if state["baseline"]:
            k = int(key.get())
            display({"board": state["config"]["board"], "range": state["config"]["ranges"][k // 2],
                     "baseline": state["baseline"]["body"]["native"]["rows"][k]})
        state["scenario"] = state["result"] = None

    def start(work, kind):
        if state["cancel"]:
            return
        event = threading.Event()
        state["cancel"] = event
        status.set("Running a copy. Cancel discards the result.")
        def worker():
            try:
                result = work(event.is_set)
                messages.put((kind, result, event))
            except Exception as exc:
                messages.put(("error", str(exc), event))
        threading.Thread(target=worker, daemon=True).start()

    def poll():
        try:
            while True:
                kind, result, event = messages.get_nowait()
                if event is not state["cancel"]:
                    continue
                state["cancel"] = None
                if event.is_set():
                    status.set("Cancelled. No result published.")
                elif kind == "error":
                    status.set("Solve failed.")
                    messagebox.showerror("Native solve", result, parent=win)
                elif kind == "baseline":
                    state["baseline"] = result
                    preview()
                    status.set("Baseline ready. Preview the range before entering a lock.")
                else:
                    state["scenario"], state["result"] = result
                    display({"baseline": state["baseline"]["body"]["native"],
                             "locked": state["result"]["body"]["native"]})
                    status.set("Completed. Metrics are unrestricted best-response gaps.")
        except queue.Empty:
            pass
        win.after(100, poll)

    def load():
        if state["cancel"]:
            return
        path = filedialog.askopenfilename(parent=win, filetypes=[("JSON", "*.json")])
        if path:
            try:
                config = json.loads(Path(path).read_text())
                native.validate(config)
                state.update(config=config, baseline=None, scenario=None, result=None)
                pending.clear()
                show_pending()
                display(config["ranges"])
                status.set("Configuration loaded. Run baseline.")
            except (ValueError, KeyError, OSError, TypeError) as exc:
                messagebox.showerror("Configuration", str(exc), parent=win)

    def baseline():
        if state["config"] and not state["cancel"]:
            state.update(baseline=None, scenario=None, result=None)
            pending.clear()
            show_pending()
            config = state["config"]
            start(lambda cancelled: native.run(config, cancelled=cancelled), "baseline")

    def solve():
        if not state["baseline"] or state["cancel"]:
            return
        try:
            config, base = state["config"], state["baseline"]
            doc = native.scenario_locks(config, base, [pending[k] for k in sorted(pending)])
            state.update(scenario=None, result=None)
            start(lambda cancelled: (doc, native.resolve(config, base, doc, cancelled)), "result")
        except (ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Lock", str(exc), parent=win)

    def cancel():
        if state["cancel"]:
            state["cancel"].set()

    def save():
        if not state["result"] or state["cancel"]:
            return
        folder = filedialog.askdirectory(parent=win)
        if folder:
            try:
                root = Path(folder)
                for name in ("baseline", "scenario", "result"):
                    value = state[name]
                    write_once(root / (value["digest"] + "." + name + ".json"), value)
                status.set("Saved immutable artifacts.")
            except (ValueError, OSError) as exc:
                messagebox.showerror("Save", str(exc), parent=win)

    def reopen():
        if not state["baseline"] or state["cancel"]:
            return
        path = filedialog.askopenfilename(parent=win, filetypes=[("JSON", "*.json")])
        if path:
            try:
                document = json.loads(Path(path).read_text())
                lock = document["body"]["lock"]
                if document != native.scenario_locks(state["config"], state["baseline"], lock):
                    raise ValueError("stale or changed scenario")
                items = native.checked_locks(state["config"], lock)
                pending.clear()
                pending.update((item["key"], item) for item in items)
                show_pending()
                key.set(str(items[0]["key"]))
                mix.set(", ".join("-" if p is None else str(p) for p in items[0]["action0"]))
                status.set("Scenario reopened. Re-solve to compare.")
            except (ValueError, OSError, KeyError, TypeError) as exc:
                messagebox.showerror("Reopen", str(exc), parent=win)

    def close():
        cancel()
        win.destroy()

    def edited(*unused):
        if state["cancel"]:
            state["cancel"].set()
        state["scenario"] = state["result"] = None

    key.trace_add("write", preview)
    mix.trace_add("write", edited)
    for label, fn in (("Add / replace", add_lock), ("Remove selected", remove_lock),
                      ("Clear locks", clear_locks)):
        ttk.Button(lock_controls, text=label, command=fn).pack(side="left", padx=2)
    for label, fn in (("Load config", load), ("Baseline", baseline), ("Preview", preview),
                      ("Re-solve", solve), ("Cancel", cancel), ("Save", save), ("Reopen", reopen)):
        ttk.Button(controls, text=label, command=fn).pack(side="left", padx=2)
    win.protocol("WM_DELETE_WINDOW", close)
    win.after(100, poll)
