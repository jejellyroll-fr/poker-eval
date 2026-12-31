#!/usr/bin/env python3
"""Offline Studio editor for the bounded HU NLHE river fixture (#788)."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import os
import subprocess  # nosec B404
import tempfile

IDENTITY = {
    "game": "HU NLHE river",
    "board": ["2c", "7d", "Th", "Js", "Qc"],
    "tree": "P0 check/bet 5bb; P1 fold/call",
    "ranges": [["AsKs", "2h2s"], ["Kc9d", "AhAd"]],
    "weights": [[0.5, 0.5], [0.5, 0.5]],
    "pot_bb": 10, "rake": 0, "units": "bb",
    "actions": [["check", "bet:5bb"], ["fold", "call"]],
    "keys": [100, 101, 200, 201],
}
HANDS = IDENTITY["ranges"][0] + IDENTITY["ranges"][1]
ACTIONS = IDENTITY["actions"][0:1] * 2 + IDENTITY["actions"][1:2] * 2

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

def validate_locks(rows):
    if not isinstance(rows, list) or len(rows) != 4:
        raise ValueError("Expected four explicit hand slots")
    result = []
    for row in rows:
        if row is None:
            result.append(None)
            continue
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("Expected a two-action mix")
        if any(isinstance(x, bool) or not isinstance(x, (int, float))
               or not math.isfinite(x) or not 0 <= x <= 1 for x in row):
            raise ValueError("Probabilities must be finite and between 0 and 1")
        if abs(sum(row) - 1) > 1e-10:
            raise ValueError("Probabilities must sum to one")
        result.append([float(row[0]), float(row[1])])
    return result

def apply_selection(locks, indices, mix):
    """Preview and apply an explicit selection as one operation."""
    locks = validate_locks(locks)
    if not indices or len(set(indices)) != len(indices) or any(
            type(i) is not int or not 0 <= i < 4 for i in indices):
        raise ValueError("Select distinct, explicit hands")
    if len({i // 2 for i in indices}) != 1:
        raise ValueError("Select hands from one actor and node at a time")
    mix = validate_locks([mix, None, None, None])[0]
    for i in indices:
        if locks[i] is not None:
            raise ValueError("Selection overlaps an existing lock; undo or clear first")
    for i in indices:
        locks[i] = mix[:]
    return locks

def scenario(baseline, locks):
    locks = validate_locks(locks)
    body = {"schema": "pe-studio-lock-scenario/v1", "identity": IDENTITY,
            "baseline": baseline, "baseline_digest": digest([IDENTITY, baseline]),
            "locks": [{"key": IDENTITY["keys"][i], "hand": HANDS[i],
                       "actions": ACTIONS[i], "mix": mix}
                      for i, mix in enumerate(locks) if mix is not None]}
    return {"body": body, "digest": digest(body)}

def reopen(doc, baseline):
    if not isinstance(doc, dict) or set(doc) != {"body", "digest"}:
        raise ValueError("Invalid scenario envelope")
    body = doc["body"]
    if not isinstance(body, dict) or digest(body) != doc["digest"]:
        raise ValueError("Scenario digest mismatch")
    if (body.get("schema") != "pe-studio-lock-scenario/v1" or
        body.get("identity") != IDENTITY or body.get("baseline") != baseline or
        body.get("baseline_digest") != digest([IDENTITY, baseline])):
        raise ValueError("Stale baseline or changed tree, ranges, units or actions")
    locks = [None] * 4
    if not isinstance(body.get("locks"), list):
        raise ValueError("Invalid lock list")
    for row in body["locks"]:
        if not isinstance(row, dict) or set(row) != {"key", "hand", "actions", "mix"}:
            raise ValueError("Invalid lock identity")
        if row["key"] not in IDENTITY["keys"]:
            raise ValueError("Unknown infoset")
        i = IDENTITY["keys"].index(row["key"])
        if locks[i] is not None or row["hand"] != HANDS[i] or row["actions"] != ACTIONS[i]:
            raise ValueError("Duplicate or changed action mapping")
        locks[i] = row["mix"]
    locks = validate_locks(locks)
    if scenario(baseline, locks) != doc:
        raise ValueError("Noncanonical scenario")
    return locks

def write_once(path, data):
    """Never replace a baseline or an existing artifact."""
    content = canonical(data) + b"\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            try:
                os.link(temporary, path)
                return True
            except FileExistsError:
                if path.read_bytes() != content:
                    raise ValueError("An existing artifact has different content")
                return False
        finally:
            temporary.unlink(missing_ok=True)

def stop_solver(proc):
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()


def command(solver, locks):
    locks = validate_locks(locks)
    return [str(solver)] + [str(m[1] if m is not None else -1) for m in locks]

def decode(raw):
    obj = json.loads(raw)
    if obj.get("schema") != "pe-studio-lock-result/v1":
        raise ValueError("Unexpected solver output")
    for name in ("baseline", "constrained"):
        p = obj[name]["mix"]
        if len(p) != 4 or any(not math.isfinite(x) or not 0 <= x <= 1 for x in p):
            raise ValueError("Invalid solver policy")
    return obj

def gui(solver):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("Poker Eval — Explicit strategy locks")
    root.geometry("850x680")
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="HU NLHE river · board 2c 7d Th Js Qc · pot 10 bb · no rake").pack(anchor="w")
    ttk.Label(frame, text="Synthetic ranges · P0 check / bet 5 bb · P1 fold / call").pack(anchor="w")
    proc = None
    locks = [None] * 4
    undo = []
    baseline = None
    result = None
    pending = None
    selected = [tk.BooleanVar(value=False) for _ in range(4)]
    percent = tk.StringVar(value="62")
    status = tk.StringVar(value="Loading baseline…")
    ttk.Label(frame, textvariable=status).pack(anchor="w", pady=6)
    table = ttk.Frame(frame)
    table.pack(fill="x")
    rows = []
    for i in range(4):
        line = ttk.Frame(table)
        line.pack(fill="x")
        ttk.Checkbutton(line, variable=selected[i]).pack(side="left")
        label = ttk.Label(line, width=70)
        label.pack(side="left")
        rows.append(label)
    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=8)
    ttk.Label(controls, text="Second action %").pack(side="left")
    ttk.Entry(controls, textvariable=percent, width=7).pack(side="left", padx=5)
    log = tk.Text(frame, height=16, wrap="word")
    log.pack(fill="both", expand=True, pady=6)
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")

    def refresh():
        for i, label in enumerate(rows):
            p = baseline["mix"][i] if baseline else 0
            lock = locks[i]
            who = "P0 root" if i < 2 else "P1 after bet"
            label.config(text=f"{who} · {HANDS[i]} · {ACTIONS[i][1]} baseline {100*p:.2f}%"
                         + (f" · lock {100*lock[1]:.2f}%" if lock else " · unlocked"))
        solve_button.config(state="normal" if proc is None else "disabled")
        save_button.config(state="normal" if result and proc is None else "disabled")

    def show(obj):
        log.delete("1.0", "end")
        for name in ("baseline", "constrained"):
            p = obj[name]
            log.insert("end", f"{name.title()} — root EV {p['root_ev']:.5f} bb\n"
                       f"  Unrestricted NashConv {p['unrestricted_nashconv']:.6f} bb\n"
                       f"  Constrained NashConv {p['constrained_nashconv']:.6f} bb\n"
                       f"  Quality: {'within' if p['constrained_nashconv'] <= 0.05 else 'above'} "
                       "the demo's 0.05 bb constrained gap threshold\n")
            for i, prob in enumerate(p["mix"]):
                ev = p["hero_action_ev"][i] if i < 2 else p["villain_action_ev"][i-2]
                evtext = "unavailable (zero reach)" if ev is None else f"{ev[0]:.4f} / {ev[1]:.4f} bb"
                log.insert("end", f"  {HANDS[i]} {ACTIONS[i][1]} {prob*100:.3f}% · action EV {evtext}\n")
        log.insert("end", "Constrained NashConv restricts best responses to the saved locks. "
                   "Unrestricted NashConv permits deviations from them.\n")

    def poll():
        nonlocal proc, baseline, result, pending
        if proc is None:
            return
        if proc.poll() is None:
            root.after(100, poll)
            return
        raw, err = proc.communicate()
        code = proc.returncode
        proc = None
        try:
            if code:
                raise ValueError("Solver failed: " + err.decode(errors="replace")[-500:])
            obj = decode(raw)
            if baseline is not None and obj["baseline"] != baseline:
                raise ValueError("Baseline changed; reopen the editor")
            baseline = obj["baseline"]
            result = obj
            show(obj)
            status.set("Solve finished. Save to publish an immutable scenario.")
        except (ValueError, KeyError, TypeError) as e:
            result = None
            status.set(str(e))
        pending = None
        refresh()

    def run():
        nonlocal proc, pending, result
        if proc is not None:
            return
        try:
            pending = validate_locks(locks)
            # nosemgrep: python.lang.security.audit.subprocess-shell-true
            proc = subprocess.Popen(command(solver, pending), stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # nosec B603
            result = None
            status.set("Solving locally…")
            refresh()
            root.after(100, poll)
        except (OSError, ValueError) as e:
            status.set(str(e))

    def preview():
        if proc is not None:
            return
        try:
            x = float(percent.get()) / 100
            ids = [i for i, var in enumerate(selected) if var.get()]
            proposed = apply_selection(locks, ids, [1-x, x])
            text = "\n".join(f"{HANDS[i]} · {ACTIONS[i][0]} {(1-x)*100:.2f}% / "
                             f"{ACTIONS[i][1]} {x*100:.2f}%" for i in ids)
            if not messagebox.askokcancel("Preview explicit locks", text + f"\n\nAffected hands: {len(ids)}"):
                return
            undo.append(locks[:])
            locks[:] = proposed
            for var in selected:
                var.set(False)
            invalidate()
        except ValueError as e:
            messagebox.showerror("Invalid selection", str(e))

    def invalidate():
        nonlocal result
        result = None
        log.delete("1.0", "end")
        status.set("Locks changed. Re-solve before saving.")
        refresh()

    def undo_action():
        if proc is None and undo:
            locks[:] = undo.pop()
            invalidate()

    def clear():
        if proc is not None:
            return
        undo.append(locks[:])
        locks[:] = [None] * 4
        invalidate()

    def save():
        if result is None or baseline is None:
            return
        folder = filedialog.askdirectory(title="Choose dedicated scenario output directory")
        if not folder:
            return
        try:
            doc = scenario(baseline, locks)
            directory = Path(folder)
            name = doc["digest"]
            write_once(directory / (name + ".scenario.json"), doc)
            write_once(directory / (name + ".result.json"),
                       {"scenario_digest": name, "result": result})
            status.set("Saved immutable scenario and result in " + str(directory))
        except (OSError, ValueError) as e:
            messagebox.showerror("Save failed", str(e))

    def open_scenario():
        if proc is not None or baseline is None:
            return
        filename = filedialog.askopenfilename(title="Open saved scenario", filetypes=[("JSON", "*.json")])
        if not filename:
            return
        try:
            restored = reopen(json.loads(Path(filename).read_text()), baseline)
            undo.append(locks[:])
            locks[:] = restored
            invalidate()
            status.set("Scenario reopened. Re-solve to compare.")
        except (OSError, ValueError, KeyError, TypeError) as e:
            messagebox.showerror("Cannot reopen", str(e))

    def cancel():
        nonlocal proc, pending, result
        if proc is not None:
            stop_solver(proc)
            proc = pending = result = None
            status.set("Cancelled. No partial result published.")
            refresh()

    def close():
        cancel()
        root.destroy()

    ttk.Button(controls, text="Preview and lock", command=preview).pack(side="left", padx=4)
    ttk.Button(controls, text="Undo", command=undo_action).pack(side="left")
    ttk.Button(controls, text="Clear", command=clear).pack(side="left")
    solve_button = ttk.Button(buttons, text="Re-solve", command=run)
    solve_button.pack(side="left")
    ttk.Button(buttons, text="Cancel", command=cancel).pack(side="left")
    save_button = ttk.Button(buttons, text="Save scenario", command=save)
    save_button.pack(side="left")
    ttk.Button(buttons, text="Reopen", command=open_scenario).pack(side="left")
    root.protocol("WM_DELETE_WINDOW", close)
    refresh()
    run()
    root.mainloop()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--solver", required=True, type=Path)
    args = parser.parse_args()
    gui(args.solver.resolve())
