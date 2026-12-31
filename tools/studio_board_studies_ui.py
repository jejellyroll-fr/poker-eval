"""Optional Tk interface for local Studio board studies."""
import json
from pathlib import Path
import queue
import threading

import studio_board_studies as study


def launch():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("Poker Studio · Board studies")
    root.geometry("850x600")
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(6, weight=1)
    fields = {}
    events = queue.Queue()
    cancel = threading.Event()
    state = {"preview": None, "status": None, "busy": False, "closing": False, "generation": 0}
    names = ("Board study plan", "Solver binary directory",
             "Study output directory", "Memory budget (MiB)")

    def invalidate(*_):
        state["generation"] += 1
        state["preview"] = None
        state["status"] = None
        refresh_buttons()

    def browse(name):
        if name in ("Solver binary directory", "Study output directory"):
            path = filedialog.askdirectory(mustexist=name == "Solver binary directory")
        else:
            path = filedialog.askopenfilename()
        if path:
            fields[name].set(path)

    for row, name in enumerate(names):
        ttk.Label(frame, text=name).grid(row=row, column=0, sticky="w", padx=4, pady=4)
        variable = tk.StringVar(value="1024" if row == 3 else "")
        fields[name] = variable
        ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=4)
        if row != 3:
            ttk.Button(frame, text="Browse", command=lambda n=name: browse(n)).grid(row=row, column=2)
        variable.trace_add("write", invalidate)

    bar = ttk.Frame(frame)
    bar.grid(row=4, column=0, columnspan=3, sticky="w", pady=8)
    display = tk.Text(frame, wrap="word", state="disabled")
    display.grid(row=6, column=0, columnspan=3, sticky="nsew")
    caption = ttk.Label(frame, text="Select a local campaign and matching estimates, then preview.")
    caption.grid(row=5, column=0, columnspan=3, sticky="w")

    def show(value):
        display.configure(state="normal")
        display.delete("1.0", "end")
        display.insert("end", value)
        display.configure(state="disabled")

    def inputs():
        values = [fields[n].get().strip() for n in names]
        if not all(values):
            raise ValueError("Fill in all fields.")
        return (*values[:3], int(values[3]) * 1024 * 1024)

    def refresh_buttons():
        if "buttons" not in locals_outer:
            return
        preview_button, run_button, resume_button, stop_button, export_button = locals_outer["buttons"]
        preview_button.configure(state="disabled" if state["busy"] else "normal")
        ready = bool(state["preview"]) and not state["busy"]
        run_button.configure(state="normal" if ready else "disabled")
        resume_button.configure(state="normal" if ready else "disabled")
        stop_button.configure(state="normal" if state["busy"] else "disabled")
        export_button.configure(state="normal" if state["status"] else "disabled")

    locals_outer = {}

    def background(action, resume=False):
        if state["busy"]:
            return
        try:
            values = inputs()
        except (ValueError, OSError) as error:
            messagebox.showerror("Board studies", str(error))
            return
        if action == "run" and not messagebox.askyesno(
                "Board studies", "Start or resume this local study in the selected directory?"):
            return
        state["busy"] = True
        generation = state["generation"]
        state["status"] = None
        cancel.clear()
        refresh_buttons()
        caption.configure(text="Validating local inputs…")

        def work():
            try:
                data = study.preview(values[0], values[1], values[3], cancel.is_set)
                if action == "preview":
                    events.put(("preview", (generation, data)))
                else:
                    if data["identity"] != expected:
                        raise ValueError("Inputs changed after preview. Preview again.")
                    study.run_study(values[0], values[1], data, values[2], resume, cancel.is_set,
                                    lambda report: events.put(("status", (generation, report))))
            except Exception as error:
                events.put(("error", str(error)))
            finally:
                events.put(("done", None))

        expected = state["preview"]["identity"] if state["preview"] else None
        threading.Thread(target=work, daemon=False).start()

    def export():
        path = filedialog.asksaveasfilename(defaultextension=".json")
        if path and state["status"]:
            try:
                with Path(path).open("x", encoding="utf-8") as stream:
                    stream.write(json.dumps(state["status"], indent=2) + "\n")
            except OSError as error:
                messagebox.showerror("Board studies", str(error))

    buttons = [
        ttk.Button(bar, text="Preview", command=lambda: background("preview")),
        ttk.Button(bar, text="Run fresh", command=lambda: background("run")),
        ttk.Button(bar, text="Resume", command=lambda: background("run", True)),
        ttk.Button(bar, text="Cancel", command=cancel.set),
        ttk.Button(bar, text="Export status", command=export),
    ]
    for button in buttons:
        button.pack(side="left", padx=3)
    locals_outer["buttons"] = buttons
    refresh_buttons()

    def poll():
        try:
            while True:
                kind, value = events.get_nowait()
                if kind in ("preview", "status"):
                    generation, value = value
                    if generation != state["generation"]:
                        continue
                if kind == "preview":
                    state["preview"] = value
                    show(json.dumps(value, indent=2))
                    caption.configure(text="Preview validated. Estimates are synthetic river estimates.")
                elif kind == "status":
                    state["status"] = value
                    show(json.dumps(value, indent=2))
                    caption.configure(text="Local study status")
                elif kind == "error":
                    state["preview"] = None
                    show(value)
                    caption.configure(text="Study blocked or failed.")
                elif kind == "done":
                    state["busy"] = False
                    refresh_buttons()
        except queue.Empty:
            pass
        if state["closing"] and not state["busy"]:
            root.destroy()
        else:
            root.after(100, poll)

    def close():
        state["closing"] = True
        cancel.set()
        if not state["busy"]:
            root.destroy()
        else:
            caption.configure(text="Stopping this study before closing…")

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()
