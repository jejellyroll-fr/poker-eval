"""Tk front end for the bounded synthetic PLO4 lock study."""
import json
from pathlib import Path
import subprocess  # nosec B404
import sys
import tempfile

from studio_plo4_locks import Study, NativeTextures, TURNS, RIVERS
from studio_strategy_locks import write_once


def load_texture_provider(library, choose, factory=NativeTextures):
    """Reuse a selected library when previewing or reopening a texture study."""
    path = library or choose()
    if not path:
        return None, None
    return path, factory(path)


def reset_selection(state):
    """Release the preview only after pending locks and solves are cleared."""
    if state["process"] or state["locks"]:
        return False
    state.update(preview=None, result=None, scenario=None)
    state["undo"].clear()
    return True


def save_pair(directory, name, scenario, result):
    scenario_path = directory / (name + ".scenario.json")
    created = write_once(scenario_path, scenario)
    try:
        write_once(directory / (name + ".result.json"), result)
    except (OSError, ValueError):
        if created:
            scenario_path.unlink(missing_ok=True)
        raise


def format_comparison(result):
    """Render root and selected-hand comparisons using only published metrics."""
    modes = result["modes"]
    baseline = modes["baseline"]["root_oop_ev_bb"]
    lines = []
    for name in ("baseline", "flop_resolve", "frozen_oop_response"):
        row = modes[name]
        root = row["root_oop_ev_bb"]
        lines.append(f"{name}: root OOP {root:.6g} bb · delta {root - baseline:+.6g} bb · "
                     f"locked NashConv {row['oop_locked_nashconv_bb']:.6g} · "
                     f"unrestricted {row['unrestricted_nashconv_bb']:.6g} · {row['quality_status']}")
        for street, value in row["street_decision_values"].items():
            lines.append(f"  {street} conditional decision EV {value['conditional_decision_ev_bb']:.5g} bb")
    for lock in result["lock_audit"]:
        actions = lock["actions"]
        def mix(values):
            return " / ".join(f"{action} {100 * p:.4g}%" for action, p in zip(actions, values))
        lines.append(f"{lock['turn']} {lock['river']} · {' '.join(lock['hand'])} · "
                     f"requested {mix(lock['requested'])}")
        for name in ("baseline", "flop_resolve", "frozen_oop_response"):
            decision = next((r for r in modes[name]["selected_rows"]
                             if r["turn"] == lock["turn"] and r["river"] == lock["river"]
                             and tuple(r["hand"]) == tuple(lock["hand"])), None)
            ev = "unavailable" if decision is None else " / ".join(
                f"{action} {value:.5g} bb" for action, value in
                zip(actions, decision["conditional_action_ev"]))
            lines.append(f"  {name}: {mix(lock[name])} · conditional action EV {ev}")
    return "\n".join(lines) + "\n"


def stop_worker(proc):
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def launch(library=None):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    study = Study()
    root = tk.Tk()
    root.title("Poker Eval — PLO4 runout locks")
    root.geometry("1000x720")
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Synthetic HU PLO4 high · pot 10 bb · stacks 100 bb · no rake").pack(anchor="w")
    ttk.Label(frame, text="Restricted turn and river cards · OOP facing IP pot after five checks").pack(anchor="w")
    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=6)
    boards = [(t, r) for t in TURNS for r in RIVERS]
    mode = tk.StringVar(value="single")
    board = tk.StringVar(value=" ".join(boards[0]))
    library_var = tk.StringVar(value=library or "")
    mode_control = ttk.Combobox(controls, textvariable=mode, values=("single", "texture", "all"),
                                state="readonly", width=10)
    mode_control.pack(side="left")
    board_control = ttk.Combobox(controls, textvariable=board, values=[" ".join(b) for b in boards],
                                 state="readonly", width=10)
    board_control.pack(side="left", padx=5)
    status = tk.StringVar(value="Choose a runout selection and preview it.")
    ttk.Label(frame, textvariable=status, wraplength=950).pack(anchor="w")
    state = {"preview": None, "locks": {}, "undo": [], "process": None,
             "temp": None, "result": None, "scenario": None}

    table = ttk.Treeview(frame, columns=("board", "hand", "baseline", "reach", "lock"),
                         show="headings", selectmode="extended", height=12)
    for col, width in (("board", 100), ("hand", 140), ("baseline", 220), ("reach", 100), ("lock", 200)):
        table.heading(col, text=col.title())
        table.column(col, width=width)
    table.pack(fill="both", expand=True)
    edit = ttk.Frame(frame)
    edit.pack(fill="x", pady=5)
    ttk.Label(edit, text="Fold / call / pot raise %").pack(side="left")
    mix_vars = [tk.StringVar() for _ in range(3)]
    for var in mix_vars:
        ttk.Entry(edit, textvariable=var, width=7).pack(side="left", padx=3)
    log = tk.Text(frame, height=9, wrap="word")
    log.pack(fill="both", expand=True)
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=5)

    def invalidate():
        state["result"] = state["scenario"] = None

    def refresh():
        selection_state = "disabled" if state["preview"] else "readonly"
        mode_control.configure(state=selection_state)
        board_control.configure(state=selection_state)
        table.delete(*table.get_children())
        if state["preview"]:
            for i, row in enumerate(state["preview"]["rows"]):
                key = (row["infoset"], row["combo"])
                lock = state["locks"].get(key)
                fmt = lambda xs: " / ".join(f"{100*p:.2f}" for p in xs)
                table.insert("", "end", iid=str(i), values=(
                    row["turn"] + " " + row["river"], " ".join(row["hand"]),
                    fmt(row["baseline"]), f"{row['reach']:.6g}", fmt(lock) if lock else "unlocked"))

    def texture_provider():
        if mode.get() != "texture":
            return None
        path, texture = load_texture_provider(library_var.get(),
            lambda: filedialog.askopenfilename(title="Select built poker-eval shared library"))
        if path:
            library_var.set(path)
        return texture

    def preview():
        if state["process"] or state["locks"]:
            messagebox.showwarning("Preview", "Cancel the solve or clear existing locks first.")
            return
        try:
            texture = texture_provider()
            if mode.get() == "texture" and texture is None:
                return
            pair = tuple(board.get().split())
            textures = (texture(study.snapshot.flop + pair),) if texture else ()
            selection = study.selection(mode.get(), (pair,) if mode.get() == "single" else (), textures)
            state["preview"] = study.preview(selection, texture)
            invalidate()
            state["undo"].clear()
            refresh()
            resolution = state["preview"]["resolution"]
            status.set(f"Preview {mode.get()} · {len(state['preview']['rows'])} hands · "
                       f"selected reach {resolution['mass']['selected']:.6g} · "
                       f"excluded reach {resolution['mass']['excluded']:.6g} within the restricted game.")
        except (ValueError, OSError) as exc:
            messagebox.showerror("Preview failed", str(exc))

    def apply():
        if state["process"] or not state["preview"]:
            return
        try:
            mix = [float(v.get()) / 100 for v in mix_vars]
            rows = [state["preview"]["rows"][int(i)] for i in table.selection()]
            if not rows:
                raise ValueError("Select explicit hands in the preview")
            keys = [(r["infoset"], r["combo"]) for r in rows]
            if any(k in state["locks"] for k in keys):
                raise ValueError("Selection overlaps existing locks. Undo or clear first.")
            proposed = dict(state["locks"])
            proposed.update({k: mix for k in keys})
            study.scenario(state["preview"], proposed)
            if not messagebox.askokcancel("Confirm explicit locks",
                    f"Apply {mix} to {len(keys)} selected hands?"):
                return
            state["undo"].append(dict(state["locks"]))
            state["locks"] = proposed
            invalidate()
            refresh()
        except (ValueError, TypeError) as exc:
            messagebox.showerror("Invalid mix", str(exc))

    def undo():
        if not state["process"] and state["undo"]:
            state["locks"] = state["undo"].pop()
            invalidate()
            refresh()

    def clear():
        if not state["process"]:
            state["undo"].append(dict(state["locks"]))
            state["locks"] = {}
            invalidate()
            refresh()

    def new_selection():
        if not reset_selection(state):
            messagebox.showwarning("Selection", "Cancel the solve and clear locks before changing selection.")
            return
        log.delete("1.0", "end")
        status.set("Choose a runout selection and preview it.")
        refresh()

    def cleanup():
        state["process"] = None
        if state["temp"]:
            state["temp"].cleanup()
            state["temp"] = None

    def poll():
        proc = state["process"]
        if proc is None:
            return
        if proc.poll() is None:
            root.after(150, poll)
            return
        directory = Path(state["temp"].name)
        try:
            if proc.returncode:
                raise ValueError((directory / "error.log").read_text()[-1500:] or "Worker failed")
            result = json.loads((directory / "result.json").read_text())
            if result["scenario_digest"] != state["scenario"]["digest"]:
                raise ValueError("Result identity mismatch")
            state["result"] = result
            log.delete("1.0", "end")
            log.insert("end", format_comparison(result))
            status.set("Completed. Flop re-solve permits both seats to change except explicit locks. "
                       "Frozen response fixes all OOP baseline decisions with the locks applied.")
        except (ValueError, OSError, KeyError) as exc:
            state["result"] = None
            messagebox.showerror("Solve failed", str(exc))
        finally:
            cleanup()

    def solve():
        if state["process"] or not state["preview"] or not state["locks"]:
            return
        try:
            doc = study.scenario(state["preview"], state["locks"])
            temp = tempfile.TemporaryDirectory(prefix="pe-studio-plo4-")
            directory = Path(temp.name)
            (directory / "scenario.json").write_text(json.dumps(doc))
            command = [sys.executable, str(Path(__file__).with_name("studio_plo4_locks.py")),
                       "--worker", str(directory / "scenario.json"), "--output", str(directory / "result.json")]
            if library_var.get():
                command += ["--library", library_var.get()]
            with (directory / "error.log").open("w") as err:
                # nosemgrep
                proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=err)  # nosec B603
            state.update(process=proc, temp=temp, scenario=doc, result=None)
            status.set("Solving a copy. Cancel discards the temporary result.")
            root.after(150, poll)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Cannot solve", str(exc))

    def cancel():
        proc = state["process"]
        if proc:
            stop_worker(proc)
            cleanup()
            invalidate()
            status.set("Cancelled. No partial result published.")

    def save():
        if state["process"] or not state["result"]:
            return
        folder = filedialog.askdirectory(title="Choose dedicated output directory")
        if folder:
            try:
                doc = state["scenario"]
                name = doc["digest"].replace(":", "-")
                save_pair(Path(folder), name, doc, state["result"])
                status.set("Saved immutable scenario and result.")
            except (OSError, ValueError) as exc:
                messagebox.showerror("Save failed", str(exc))

    def reopen():
        if state["process"] or state["locks"]:
            return
        path = filedialog.askopenfilename(filetypes=[("Scenario JSON", "*.json")])
        if not path:
            return
        try:
            doc = json.loads(Path(path).read_text())
            request = doc["body"]["selection"]
            texture = None
            if request["mode"] == "texture":
                library, texture = load_texture_provider(library_var.get(),
                    lambda: filedialog.askopenfilename(title="Select poker-eval shared library"))
                if not library:
                    return
                library_var.set(library)
            previewed = study.preview(study.selection(**request), texture)
            restored = study.reopen(previewed, doc)
            state.update(preview=previewed, locks=restored)
            state["undo"].clear()
            invalidate()
            mode.set(request["mode"])
            if request["runouts"]:
                board.set(" ".join(request["runouts"][0]))
            refresh()
            status.set("Scenario reopened. Re-solve to compare.")
        except (ValueError, OSError, KeyError, TypeError) as exc:
            messagebox.showerror("Cannot reopen", str(exc))

    ttk.Button(controls, text="Preview", command=preview).pack(side="left")
    ttk.Button(controls, text="New selection", command=new_selection).pack(side="left", padx=5)
    ttk.Button(edit, text="Apply to selected", command=apply).pack(side="left", padx=5)
    for text, callback in (("Undo", undo), ("Clear", clear), ("Re-solve", solve),
                           ("Cancel", cancel), ("Save", save), ("Reopen", reopen)):
        ttk.Button(buttons, text=text, command=callback).pack(side="left", padx=3)
    def native_river():
        from studio_plo4_native_ui import launch as launch_native
        launch_native(root)
    ttk.Button(frame, text="Native fixed-bet river", command=native_river).pack(anchor="w")
    def close():
        cancel()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()
