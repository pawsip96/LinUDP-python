"""
gui_app.py

  python gui_app.py          -> PRODUCTION: real drives only, no simulation,
                                no graph button.
  python gui_app.py --dev    -> DEV MODE: adds a "Simulation mode" checkbox
                                (fake drives from sim_backend.py) and a
                                "Show graph" button.

In production mode sim_backend.py is never imported, so you can leave
that file out of the production install entirely.
"""
import argparse
import os
import queue
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk, messagebox
import sys

# The graph is created on the process thread and only saved to a PNG, so use
# Matplotlib's non-GUI backend. This MUST happen before CSV_Graph (pyplot)
# is imported. It avoids "Starting a Matplotlib GUI outside of the main thread".
try:
    import matplotlib

    matplotlib.use("Agg")
except ImportError:
    pass

from process import (AssemblyProcess, ROTARY_DRIVE, NEEDLE_TYPES,
                     BD_TORQUE_OPTIONS, DEFAULT_BD_TORQUE_OPTION)

# ---------------------------------------------------------------- look & feel
FONT = "Segoe UI"
BG = "#f3f3f3"  # window background
BORDER = "#d4d4d4"  # group-box borders
BLUE = "#1f6feb"
CARD_ON_BG = "#e9f4fe"
CARD_OFF_BG = "#f7f7f7"
CARD_OFF_BORDER = "#d0d0d0"
TXT = "#1a1a1a"
TXT_DIM = "#8c8c8c"
CHIP_BG = "#e9e9e9"
GREEN = "#1e8e3e"
RED = "#c9302c"
SLATE = "#5d7186"
AMBER = "#e8a317"


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def _blend(c1, c2, t):
    """Mix colour c1 into c2 by fraction t (0..1). Colours are '#rrggbb'."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(b[i] + (a[i] - b[i]) * t) for i in range(3))


def _round_rect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


class ColorButton(tk.Canvas):
    """
    Rounded coloured button drawn on a Canvas (works the same on Windows and
    macOS, where tk/ttk buttons ignore background colours).
    Supports .config(state=...). A disabled button keeps its colour but is
    washed out.
    """

    def __init__(self, parent, text, command, bg, state="normal",
                 width=130, height=44, font=(FONT, 12, "bold"), radius=8,
                 parent_bg=BG):
        super().__init__(parent, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0)
        self._color = bg
        self._command = command
        self._state = state
        self._shape = _round_rect(self, 1, 1, width - 1, height - 1, radius,
                                  fill=bg, outline=bg)
        self._label = self.create_text(width / 2, height / 2, text=text,
                                       fill="white", font=font)
        self.bind("<Button-1>", self._on_click)
        self._apply()

    def _apply(self):
        enabled = self._state == "normal"
        col = self._color if enabled else _blend(self._color, BG, 0.45)
        tk.Canvas.itemconfigure(self, self._shape, fill=col, outline=col)
        tk.Canvas.itemconfigure(self, self._label,
                                fill="white" if enabled else "#f4f4f4")
        tk.Canvas.configure(self, cursor="hand2" if enabled else "arrow")

    def _on_click(self, _event):
        if self._state == "normal":
            self._command()

    def configure(self, **kw):
        if "bg" in kw:
            self._color = kw.pop("bg")
        if "state" in kw:
            self._state = kw.pop("state")
        self._apply()
        if kw:
            tk.Canvas.configure(self, **kw)

    config = configure


class App:
    CONFIRM_DELAY_S = 1.5  # pause before the confirmation window appears
    PAD = 18  # outer margin of the window content

    def __init__(self, root, dev_mode=False):
        self.root = root
        self.dev_mode = dev_mode
        root.title("Torque Measurement App" + ("  [DEV MODE]" if dev_mode else ""))
        root.geometry("1040x600")
        try:
            root.iconbitmap(resource_path("ico/ypsn.ico"))
        except tk.TclError:
            pass
        root.resizable(False, False)
        root.configure(bg=BG)
        self._init_styles()

        self.q = queue.Queue()  # worker thread -> GUI thread
        self.stop_event = threading.Event()
        self.running = False
        self.graph = None
        self.png_path = None
        self.assembly_torque = None
        self.disassembly_torque = None
        self.transfer_kind = None
        self.transfer_value = None
        self.pending_transfer = None
        self._excel_lock = threading.Lock()  # serialise Excel writes
        self._error_windows = set()  # currently open error popups
        self._pending_asks = []  # dose questions waiting for errors
        self.sim_var = tk.BooleanVar(value=True)
        self.graph_btn = None
        self.needle = "BD needle"
        self.needle_btns = {}  # kept for compatibility (unused now)
        self.cards = {}  # needle name -> card widgets
        self.torque_option = DEFAULT_BD_TORQUE_OPTION
        self.torque_btns = {}  # option key -> radiobutton
        self.torque_var = tk.StringVar(value=self.torque_option)

        # Torque values live in read-only entries (selectable / copyable).
        self.assembly_value_var = tk.StringVar(value="--.--")
        self.removal_value_var = tk.StringVar(value="--.--")
        self.excel_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Ready")
        self.progress_text_var = tk.StringVar(value="Cycle Progress: Ready")
        self.percent_var = tk.StringVar(value="0%")

        P = self.PAD

        # ================= BOTTOM (packed first so it stays at the edge)
        ttk.Label(root, textvariable=self.status_var, style="Status.TLabel",
                  anchor="w").pack(side="bottom", fill="x")

        bottom = tk.Frame(root, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=P, pady=(6, 12))
        self.transfer_btn = ColorButton(
            bottom, text="Transfer to Excel", width=190, height=46,
            command=self.transfer_to_excel, bg=SLATE, state="disabled",
            font=(FONT, 12))
        self.transfer_btn.pack(side="left")
        if dev_mode:
            self.graph_btn = ColorButton(
                bottom, text="Show graph", width=190, height=46,
                command=self.show_graph, bg=SLATE, state="disabled",
                font=(FONT, 12))
            self.graph_btn.pack(side="left", padx=(14, 0))
        tk.Label(bottom, textvariable=self.excel_var, bg=BG, fg=TXT,
                 font=(FONT, 10), anchor="w", wraplength=380,
                 justify="left").pack(side="left", padx=(16, 0))

        # ================= TOP BAR
        top = tk.Frame(root, bg=BG)
        top.pack(side="top", fill="x", padx=P, pady=(12, 4))
        if dev_mode:
            ttk.Checkbutton(top, text="Simulation mode (no hardware)",
                            variable=self.sim_var,
                            style="Big.TCheckbutton").pack(side="left")
            pill = tk.Canvas(top, width=132, height=40, bg=BG,
                             highlightthickness=0)
            _round_rect(pill, 1, 1, 131, 39, 18, fill=AMBER, outline=AMBER)
            pill.create_text(66, 20, text="DEV MODE", fill="white",
                             font=(FONT, 12, "bold"))
            pill.pack(side="right")

        # ================= NEEDLE CONFIGURATION & LIMITS
        needle_box = ttk.LabelFrame(root, text="Needle Configuration & Limits",
                                    style="Group.TLabelframe", padding=(14, 6, 14, 14))
        needle_box.pack(side="top", fill="x", padx=P, pady=(4, 0))
        needle_box.columnconfigure(0, weight=1, uniform="cards")
        needle_box.columnconfigure(1, weight=1, uniform="cards")
        needle_box.rowconfigure(0, weight=1)
        self._build_needle_cards(needle_box)

        # ================= CYCLE CONTROL
        cycle_box = ttk.LabelFrame(root, text="Cycle Control",
                                   style="Group.TLabelframe", padding=(14, 6, 14, 12))
        cycle_box.pack(side="top", fill="x", padx=P, pady=(12, 0))
        self.start_btn = ColorButton(cycle_box, text="\u25B6   Start",
                                     command=self.start, bg=GREEN,
                                     width=126, height=52)
        self.start_btn.grid(row=0, column=0, rowspan=2, padx=(0, 14))
        self.stop_btn = ColorButton(cycle_box, text="\u25A0   Stop",
                                    command=self.stop, bg=RED,
                                    state="disabled", width=126, height=52)
        self.stop_btn.grid(row=0, column=1, rowspan=2, padx=(0, 22))
        tk.Label(cycle_box, textvariable=self.progress_text_var, bg=BG,
                 fg=TXT, font=(FONT, 11), anchor="w").grid(
            row=0, column=2, sticky="sw")
        self.bar = ttk.Progressbar(cycle_box, maximum=100,
                                   style="Cycle.Horizontal.TProgressbar")
        self.bar.grid(row=1, column=2, sticky="ew", pady=(4, 8))
        tk.Label(cycle_box, textvariable=self.percent_var, bg=BG, fg=TXT,
                 font=(FONT, 11), width=5, anchor="e").grid(
            row=1, column=3, sticky="e", pady=(4, 8))
        cycle_box.columnconfigure(2, weight=1)

        # ================= MEASUREMENT RESULTS (copyable values)
        res_box = ttk.LabelFrame(root, text="Measurement Results",
                                 style="Group.TLabelframe", padding=(14, 4, 14, 8))
        res_box.pack(side="top", fill="x", padx=P, pady=(12, 0))
        res_box.columnconfigure(0, minsize=215)  # label column (fixed)
        res_box.columnconfigure(1, minsize=150)  # value column (fixed)
        res_box.columnconfigure(2, minsize=40)  # unit column  (fixed)
        label_font = (FONT, 16, "bold")
        self._torque_row(res_box, 0, "Assembly torque:",
                         self.assembly_value_var, label_font)
        self._torque_row(res_box, 1, "Removal torque:",
                         self.removal_value_var, label_font)

        self._refresh_cards()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(50, self._poll)

    # ------------------------------------------------------------- styling
    @staticmethod
    def _init_styles():
        st = ttk.Style()
        try:
            st.theme_use("clam")  # lets us colour frames / bars everywhere
        except tk.TclError:
            pass
        st.configure(".", background=BG, font=(FONT, 11))
        st.configure("Group.TLabelframe", background=BG, bordercolor=BORDER,
                     lightcolor=BORDER, darkcolor=BORDER, relief="solid")
        st.configure("Group.TLabelframe.Label", background=BG, foreground=TXT,
                     font=(FONT, 12))
        st.configure("Status.TLabel", background=BG, foreground=TXT,
                     font=(FONT, 12), padding=(10, 5), relief="sunken",
                     bordercolor=BORDER)
        st.configure("Big.TCheckbutton", background=BG, foreground=TXT,
                     font=(FONT, 12))
        st.map("Big.TCheckbutton", background=[("active", BG)])
        st.configure("Cycle.Horizontal.TProgressbar", troughcolor="#dbe4ec",
                     background=BLUE, bordercolor="#c4cfd9",
                     lightcolor=BLUE, darkcolor=BLUE, thickness=14)

    # ------------------------------------------------------- needle cards
    @staticmethod
    def _draw_check_circle(cv, selected):
        cv.delete("all")
        if selected:
            cv.create_oval(2, 2, 22, 22, fill=BLUE, outline=BLUE)
            cv.create_line(7, 12, 10.5, 16, 17, 8, fill="white", width=2.4,
                           capstyle="round", joinstyle="round")
        else:
            cv.create_oval(2, 2, 22, 22, fill="", outline="#9a9a9a", width=2)

    @staticmethod
    def _draw_lock(cv, color):
        cv.delete("all")
        cv.create_arc(5, 2, 15, 12, start=0, extent=180, style="arc",
                      outline=color, width=2)
        cv.create_line(5, 7, 5, 10, fill=color, width=2)
        cv.create_line(15, 7, 15, 10, fill=color, width=2)
        _round_rect(cv, 2, 9, 18, 20, 3, fill=color, outline=color)

    def _build_needle_cards(self, parent):
        names = list(NEEDLE_TYPES)
        bd_name = next((n for n in names if NEEDLE_TYPES[n]["mode"] == "bd"),
                       names[0])
        other = [n for n in names if n != bd_name]

        # ---------- BD card (selectable torque options)
        card = tk.Frame(parent, highlightthickness=2, bd=0)
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        head = tk.Frame(card)
        head.pack(fill="x", padx=14, pady=(10, 2))
        icon = tk.Canvas(head, width=24, height=24, highlightthickness=0)
        icon.pack(side="left")
        title = tk.Label(head, text=bd_name, font=(FONT, 16, "bold"))
        title.pack(side="left", padx=(8, 0))
        body = tk.Frame(card)
        body.pack(fill="x", padx=14, pady=(0, 10))
        body.columnconfigure(0, minsize=100)
        body.columnconfigure(1, minsize=80)
        body.columnconfigure(2, minsize=80)
        body.columnconfigure(3, minsize=70)
        body_labels = []
        for r, (key, cfg) in enumerate(BD_TORQUE_OPTIONS.items()):
            rb = tk.Radiobutton(
                body, text=f"Option {r + 1}:", variable=self.torque_var,
                value=key, font=(FONT, 12), anchor="w", bd=0,
                highlightthickness=0, command=lambda k=key: self.select_torque_option(k))
            rb.grid(row=r, column=0, sticky="w", pady=2)
            self.torque_btns[key] = rb
            lab = []
            for col, (t, bold) in enumerate((
                    ("Fast limit:", False),
                    (f"{cfg['fast_torque']:g} Nm", True),
                    ("Target:", False),
                    (f"{cfg['target_force']:g} Nm", True)), start=1):
                w = tk.Label(body, text=t, anchor="w",
                             font=(FONT, 12, "bold" if bold else "normal"))
                w.grid(row=r, column=col, sticky="w", padx=(0, 10), pady=2)
                lab.append(w)
            body_labels.append(lab)
        self.cards[bd_name] = dict(
            frame=card, icon=icon, title=title, kind="bd",
            frames=[head, body], labels=[title] + [w for l in body_labels for w in l])

        # ---------- fixed (CF) card
        for n in other:
            cfg = NEEDLE_TYPES[n]
            fast = cfg.get("fast_torque", 0.05)
            target = cfg.get("target_force", 0.063)
            card = tk.Frame(parent, highlightthickness=2, bd=0)
            card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
            head = tk.Frame(card)
            head.pack(fill="x", padx=14, pady=(10, 2))
            icon = tk.Canvas(head, width=24, height=24, highlightthickness=0)
            icon.pack(side="left")
            title = tk.Label(head, text=n, font=(FONT, 16, "bold"))
            title.pack(side="left", padx=(8, 0))
            body = tk.Frame(card)
            body.pack(fill="x", padx=14, pady=(8, 10))
            chips, texts = [], []
            for col, (c, v) in enumerate((("Fast limit:", f"{fast:g} Nm"),
                                          ("Target:", f"{target:g} Nm"))):
                chip = tk.Label(body, text=c, font=(FONT, 12), padx=8, pady=3)
                chip.grid(row=0, column=col * 2, padx=(0, 10 if col == 0 else 8))
                val = tk.Label(body, text=v, font=(FONT, 12))
                val.grid(row=0, column=col * 2 + 1, padx=(0, 16))
                chips.append(chip)
                texts.append(val)
            self.cards[n] = dict(
                frame=card, icon=icon, title=title, kind="fixed", chips=chips,
                frames=[head, body], labels=[title] + texts)
            break  # only one fixed needle card is laid out

        # clicking anywhere on a card (except the radio buttons) selects it
        for n, c in self.cards.items():
            self._bind_click(c["frame"], n)

    def _bind_click(self, widget, name):
        if not isinstance(widget, tk.Radiobutton):
            widget.bind("<Button-1>", lambda _e, n=name: self.select_needle(n))
        for child in widget.winfo_children():
            self._bind_click(child, name)

    def _refresh_cards(self):
        """Selected card: blue border + tint. Others: flat grey."""
        for name, c in self.cards.items():
            sel = name == self.needle
            bg = CARD_ON_BG if sel else CARD_OFF_BG
            fg = TXT if sel else TXT_DIM
            c["frame"].configure(bg=bg, highlightbackground=BLUE if sel else CARD_OFF_BORDER,
                                 highlightcolor=BLUE if sel else CARD_OFF_BORDER)
            for f in c["frames"]:
                f.configure(bg=bg)
            for w in c["labels"]:
                w.configure(bg=bg, fg=fg)
            c["icon"].configure(bg=bg)
            self._draw_check_circle(c["icon"], sel) if sel else (
                c["icon"].delete("all"),
                c["icon"].create_oval(2, 2, 22, 22, outline="#9a9a9a", width=2))
            if c["kind"] == "fixed":
                for chip in c["chips"]:
                    chip.configure(bg=CHIP_BG if not sel else "#d6e7f7", fg=fg)
        self._refresh_torque_buttons()

    @staticmethod
    def _torque_row(parent, row, text, var, font):
        """One aligned row: fixed label | read-only (copyable) value | unit."""
        tk.Label(parent, text=text, font=font, anchor="w", bg=BG,
                 fg=TXT).grid(row=row, column=0, sticky="w", pady=5)
        entry = tk.Entry(parent, textvariable=var, state="readonly",
                         readonlybackground="white", fg="black",
                         font=(FONT, 14), width=10, justify="left",
                         relief="solid", bd=1)
        entry.grid(row=row, column=1, sticky="w", padx=(0, 10), pady=5, ipady=3)
        tk.Label(parent, text="Nm", font=font, bg=BG, fg=TXT).grid(
            row=row, column=2, sticky="w", pady=5)
        return entry

    def _set_progress(self, frac):
        self.bar["value"] = frac * 100
        self.percent_var.set(f"{round(frac * 100)}%")

    # ------------------------------------------------------------ buttons
    def start(self):
        self.running = True
        self.stop_event.clear()
        self.graph = None
        self.png_path = None
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        if self.graph_btn:
            self.graph_btn.config(state="disabled")
        self._set_progress(0)
        self.assembly_torque = None
        self.disassembly_torque = None
        self.assembly_value_var.set("--.--")
        self.removal_value_var.set("--.--")
        self.excel_var.set("")
        self.transfer_kind = None
        self.transfer_value = None
        self.pending_transfer = None
        self.transfer_btn.config(state="disabled")
        # simulation can only ever be requested in dev mode
        simulate = self.dev_mode and self.sim_var.get()
        threading.Thread(target=self._worker, args=(simulate, self.needle, self.torque_option),
                         daemon=True).start()

    def select_needle(self, name):
        """Choose BD / CF needle (locked while a process is running)."""
        if self.running:
            return
        self.needle = name
        self._refresh_cards()

    def select_torque_option(self, key):
        """Choose BD torque option 1 / 2 (locked while running)."""
        if self.running or NEEDLE_TYPES[self.needle]["mode"] != "bd":
            self.torque_var.set(self.torque_option)  # undo radio change
            return
        self.torque_option = key
        self.torque_var.set(key)
        self._refresh_torque_buttons()

    def _refresh_torque_buttons(self):
        """Radio buttons are only usable while the BD needle is selected."""
        bd = NEEDLE_TYPES[self.needle]["mode"] == "bd"
        bg = CARD_ON_BG if bd else CARD_OFF_BG
        for rb in self.torque_btns.values():
            rb.configure(state="normal" if bd else "disabled", bg=bg,
                         activebackground=bg, selectcolor="white",
                         fg=TXT if bd else TXT_DIM, disabledforeground=TXT_DIM)

    def stop(self):
        self.stop_event.set()
        self.stop_btn.config(state="disabled")
        # Release the worker if it is waiting for the assembly transfer button.
        if self.pending_transfer is not None:
            self.pending_transfer["transferred"] = False
            self.pending_transfer["event"].set()
            self.pending_transfer = None
        self.transfer_kind = None
        self.transfer_value = None
        self.transfer_btn.config(state="disabled")
        self.status_var.set("Stopping...")

    @staticmethod
    def _write_to_selected_excel_cell(value):
        """Write a numeric torque value to Excel's current single-cell selection."""
        try:
            import xlwings as xw
        except ImportError as exc:
            raise RuntimeError(
                "Excel transfer requires xlwings. Install it with "
                "'python -m pip install xlwings', keep Excel open, then retry."
            ) from exc

        try:
            if xw.apps.count == 0:
                raise RuntimeError("No running Excel instance was found.")
            try:
                app = xw.apps.active
            except Exception:
                app = xw.apps[0]
            selection = app.selection
        except Exception as exc:
            raise RuntimeError(
                "Could not access Excel. Open the workbook in desktop Excel, "
                "select one destination cell, and try again."
            ) from exc

        if not isinstance(selection, xw.Range):
            raise RuntimeError(
                "Excel does not currently have a worksheet cell selected. "
                "Select one cell and click Transfer to Excel again."
            )
        try:
            if selection.count != 1:
                raise RuntimeError(
                    "Select exactly one Excel cell before transferring the torque."
                )

            selection.value = round(float(value), 4)

            # Move the selection one cell down
            app.selection.offset(1, 0).select()
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(
                "Excel could not write to the selected cell. Check that the "
                "workbook and worksheet are editable, then retry."
            ) from exc

    def transfer_to_excel(self):
        """Hand the torque to a background thread and let the process continue."""
        if self.transfer_kind not in ("assembly", "disassembly"):
            return
        if self.transfer_value is None:
            return

        kind = self.transfer_kind
        value = self.transfer_value
        box = self.pending_transfer if kind == "assembly" else None

        # Clear state first so the GUI never waits on Excel.
        self.pending_transfer = None
        self.transfer_kind = None
        self.transfer_value = None
        self.transfer_btn.config(state="disabled")
        self.excel_var.set(f"Sending {kind} torque to Excel...")

        # Release the process right away, whether or not the write succeeds.
        if box is not None:
            box["transferred"] = True
            box["event"].set()

        threading.Thread(target=self._excel_worker, args=(kind, value),
                         daemon=True).start()

    def _excel_worker(self, kind, value):
        """Runs off the GUI thread; reports back through the queue."""
        with self._excel_lock:
            com_ready = False
            try:
                try:  # needed for COM on Windows
                    import pythoncom
                    pythoncom.CoInitialize()
                    com_ready = True
                except ImportError:
                    pass  # macOS / no pywin32
                self._write_to_selected_excel_cell(value)
                self.q.put(("excel_result", kind, value, None))
            except Exception as exc:
                self.q.put(("excel_result", kind, value, str(exc)))
            finally:
                if com_ready:
                    pythoncom.CoUninitialize()

    def _show_error_popup(self, title, message):
        """Non-modal error window with an OK button. It does not grab input,
        so the main window and the running process stay fully usable."""
        win = tk.Toplevel(self.root)
        win.title(title)
        win.transient(self.root)
        win.resizable(False, False)
        ttk.Label(win, text=message, wraplength=380, justify="left",
                  padding=(16, 16, 16, 8)).pack()
        ttk.Button(win, text="OK", width=10,
                   command=win.destroy).pack(pady=(0, 14))
        self._error_windows.add(win)
        win.bind("<Destroy>",
                 lambda e, w=win: self._error_windows.discard(w)
                 if e.widget is w else None)
        win.bind("<Return>", lambda _e: win.destroy())
        win.bind("<Escape>", lambda _e: win.destroy())
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2
        y = self.root.winfo_rooty() + 40
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        win.lift()

    def show_graph(self):
        """Dev mode: open the saved PNG in the system image viewer."""
        if self.png_path and os.path.exists(self.png_path):
            webbrowser.open(Path(self.png_path).resolve().as_uri())
        elif self.graph:
            self.graph.display()

    def on_close(self):
        if self.running:
            messagebox.showwarning("Running", "Press Stop and wait for the "
                                              "process to finish before closing.")
            return
        self.root.destroy()

    # ------------------------------------------------------ worker thread
    def _ask_yes_no(self, question):
        """Called from the worker thread; the popup is shown by the GUI thread."""
        box = {"event": threading.Event(), "answer": False}
        self.q.put(("ask", question, box))
        box["event"].wait()
        return box["answer"]

    def _await_assembly_transfer(self, torque):
        """Pause the worker until the assembly torque is transferred or stopped."""
        box = {"event": threading.Event(), "transferred": False}
        self.q.put(("transfer_ready", "assembly", torque, box))
        while not box["event"].wait(0.1):
            if self.stop_event.is_set():
                return False
        return box["transferred"]

    def _worker(self, simulate, needle, torque_option):
        try:
            if simulate:
                import sim_backend as sb  # dev mode only
                cmds = sb.SimCommands(speed=1.0)  # raise speed to run faster
                scope = sb.SimScope(cmds)
                graph_cls = sb.SimGraph
                waits = dict(stop_wait=0.2)
            else:
                import LinUDP_Commands as cmds
                from LinUDP_PseudoScope import PseudoScopeRecorder
                from CSV_Graph import CSV_Graph
                scope = PseudoScopeRecorder(
                    ROTARY_DRIVE,
                    channels={2: 1.0, 3: 1.0, 4: 1.0},
                    samples_per_burst=200,
                )
                graph_cls = CSV_Graph
                waits = {}

            proc = AssemblyProcess(
                cmds, scope, graph_cls,
                status=lambda t: self.q.put(("status", t)),
                progress=lambda f: self.q.put(("progress", f)),
                torque_cb=lambda v: self.q.put(("torque", v)),
                error_cb=lambda m: self.q.put(("error", m)),
                wait_for_assembly_transfer=self._await_assembly_transfer,
                disassembly_torque_ready_cb=lambda v: self.q.put(
                    ("transfer_ready", "disassembly", v, None)),
                ask_yes_no=self._ask_yes_no,
                stop_event=self.stop_event,
                needle=needle,
                torque_option=torque_option,
                **waits,
            )
            proc.run()
            self.q.put(("done", (proc.graph, proc.png_path)))
        except Exception as e:
            self.q.put(("status", "Stopped due to an error."))
            self.q.put(("error", f"{type(e).__name__}: {e}"))
            self.q.put(("done", (None, None)))

    # --------------------------------------------------------- GUI thread
    def _poll(self):
        try:
            while True:
                kind, *data = self.q.get_nowait()
                if kind == "status":
                    self.status_var.set(data[0])
                    self.progress_text_var.set(f"Cycle Progress: {data[0]}")
                elif kind == "progress":
                    self._set_progress(data[0])
                elif kind == "torque":
                    v = data[0]
                    self.disassembly_torque = v
                    self.removal_value_var.set("--.--" if v is None else f"{v:.4f}")
                elif kind == "transfer_ready":
                    torque_kind, value, box = data
                    if torque_kind == "assembly":
                        self.assembly_torque = value
                        self.assembly_value_var.set(f"{value:.4f}")
                        # A Stop request may arrive just before this queue item.
                        if self.stop_event.is_set():
                            if box is not None:
                                box["transferred"] = False
                                box["event"].set()
                            continue
                        self.pending_transfer = box
                    else:
                        self.disassembly_torque = value
                    self.transfer_kind = torque_kind
                    self.transfer_value = value
                    self.transfer_btn.config(state="normal")
                    self.status_var.set(
                        f"{torque_kind.capitalize()} torque ready — transfer to Excel.")
                elif kind == "excel_result":
                    torque_kind, value, err = data
                    if err is None:
                        self.excel_var.set(
                            f"{torque_kind.capitalize()} torque {value:.4f} Nm "
                            f"transferred to Excel.")
                    else:
                        self.excel_var.set("")
                        self._show_error_popup(
                            "Excel transfer failed",
                            f"The {torque_kind} torque ({value:.4f} Nm) "
                            f"could not be transferred.\n\n{err}")
                        # Re-arm for a manual retry, unless a newer torque
                        # is already waiting.
                        if self.transfer_kind is None and not self.stop_event.is_set():
                            self.transfer_kind = torque_kind
                            self.transfer_value = value
                            self.transfer_btn.config(state="normal")
                elif kind == "error":
                    self._show_error_popup("Error", data[0])
                elif kind == "ask":
                    # Shown after the loop, and only once no error popup is open.
                    self._pending_asks.append(
                        (data[0], data[1], time.monotonic() + self.CONFIRM_DELAY_S))
                elif kind == "done":
                    self.running = False
                    self.graph, self.png_path = data[0]
                    self.start_btn.config(state="normal")
                    self.stop_btn.config(state="disabled")
                    if self.graph_btn and (self.graph or self.png_path):  # dev only
                        self.graph_btn.config(state="normal")
        except queue.Empty:
            pass

        # Error popups always come first: the dose question waits until the
        # user has confirmed (closed) every open error window.
        if (self._pending_asks and not self._error_windows
                and time.monotonic() >= self._pending_asks[0][2]):
            question, box, _ready = self._pending_asks.pop(0)
            box["answer"] = messagebox.askyesno(
                "Confirm", question, parent=self.root)
            box["event"].set()

        self.root.after(50, self._poll)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true",
                        help="dev mode: enables simulation checkbox and graph button")
    args = parser.parse_args()

    root = tk.Tk()
    App(root, dev_mode=args.dev)
    root.mainloop()
