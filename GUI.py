"""
gui_app.py

  python gui_app.py                 -> PRODUCTION (English): real drives only,
                                       no simulation, no graph button.
  python gui_app.py --lang de       -> PRODUCTION (German)
  python gui_app.py --dev           -> DEV MODE: adds a "Simulation mode"
                                       checkbox (fake drives from
                                       sim_backend.py) and a "Show graph" button.
  python gui_app.py --dev --lang de -> DEV MODE in German

The language can be switched at any time with the language button in the
top-right corner of the window (not while a cycle is running). The choice is
saved per user and restored at the next start:
    Windows : %APPDATA%\\TorqueMeasurementApp\\settings.json
    macOS   : ~/Library/Application Support/TorqueMeasurementApp/settings.json
    Linux   : ~/.config/TorqueMeasurementApp/settings.json
Start-up language priority: --lang  >  saved choice  >  environment variable
TORQUE_APP_LANG  >  English.

In production mode sim_backend.py is never imported, so you can leave
that file out of the production install entirely.
"""
import argparse
import json
import os
import queue
import re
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

# ------------------------------------------------------------------ language
LANG = "en"  # set in __main__ from --lang / TORQUE_APP_LANG

# The application name is NOT translated (same in every language).
APP_NAME = "Torque Measurement App"

STRINGS = {
    "en": {
        "dev_pill": "DEV MODE",
        "sim_check": "Simulation mode (no hardware)",
        "transfer_btn": "Transfer to Excel",
        "show_graph": "Show graph",
        "needle_box": "Needle Configuration & Limits",
        "option": "Option {n}:",
        "fast_limit": "Fast limit:",
        "target": "Target:",
        "cycle_box": "Cycle Control",
        "start": "\u25B6   Start",
        "stop": "\u25A0   Stop",
        "progress_fmt": "Cycle Progress: {text}",
        "ready": "Ready",
        "results_box": "Measurement Results",
        "assembly_torque": "Assembly torque:",
        "removal_torque": "Removal torque:",
        "stopping": "Stopping...",
        "kind_assembly": "Assembly torque",
        "kind_assembly_mid": "assembly torque",
        "kind_disassembly": "Disassembly torque",
        "kind_disassembly_mid": "disassembly torque",
        "sending": "Sending {kind} to Excel...",
        "torque_ready": "{kind} ready \u2014 transfer to Excel.",
        "transferred": "{kind} {value:.4f} Nm transferred to Excel.",
        "xfer_failed_title": "Excel transfer failed",
        "xfer_failed_msg": "The {kind} ({value:.4f} Nm) could not be "
                           "transferred.\n\n{err}",
        "error_title": "Error",
        "confirm_title": "Confirm",
        # >>> The ONE confirmation text, shown for BD and CF needles alike.
        "confirm_question": "Has the dosing been completed?\n\n"
                            "Continue with the process?",
        "running_title": "Running",
        "running_msg": "Press Stop and wait for the process to finish "
                       "before closing.",
        "stopped_error": "Stopped due to an error.",
        "ok": "OK",
        "err_xlwings": "Excel transfer requires xlwings. Install it with "
                       "'python -m pip install xlwings', keep Excel open, "
                       "then retry.",
        "err_no_excel": "No running Excel instance was found.",
        "err_excel_access": "Could not access Excel. Open the workbook in "
                            "desktop Excel, select one destination cell, "
                            "and try again.",
        "err_no_cell": "Excel does not currently have a worksheet cell "
                       "selected. Select one cell and click Transfer to "
                       "Excel again.",
        "err_one_cell": "Select exactly one Excel cell before transferring "
                        "the torque.",
        "err_write": "Excel could not write to the selected cell. Check that "
                     "the workbook and worksheet are editable, then retry.",
    },
    "de": {
        "dev_pill": "DEV-MODUS",
        "sim_check": "Simulationsmodus (keine Hardware)",
        "transfer_btn": "Nach Excel \u00fcbertragen",
        "show_graph": "Diagramm anzeigen",
        "needle_box": "Nadelkonfiguration & Grenzwerte",
        "option": "Option {n}:",
        "fast_limit": "Schnellgrenze:",
        "target": "Ziel:",
        "cycle_box": "Zyklussteuerung",
        "start": "\u25B6   Start",
        "stop": "\u25A0   Stopp",
        "progress_fmt": "Zyklusfortschritt: {text}",
        "ready": "Bereit",
        "results_box": "Messergebnisse",
        "assembly_torque": "Montagedrehmoment:",
        "removal_torque": "Demontagedrehmoment:",
        "stopping": "Wird gestoppt...",
        "kind_assembly": "Montagedrehmoment",
        "kind_assembly_mid": "Montagedrehmoment",
        "kind_disassembly": "Demontagedrehmoment",
        "kind_disassembly_mid": "Demontagedrehmoment",
        "sending": "{kind} wird an Excel gesendet...",
        "torque_ready": "{kind} bereit \u2013 nach Excel \u00fcbertragen.",
        "transferred": "{kind} {value:.4f} Nm nach Excel \u00fcbertragen.",
        "xfer_failed_title": "Excel-\u00dcbertragung fehlgeschlagen",
        "xfer_failed_msg": "Das {kind} ({value:.4f} Nm) konnte nicht "
                           "\u00fcbertragen werden.\n\n{err}",
        "error_title": "Fehler",
        "confirm_title": "Best\u00e4tigen",
        # >>> The ONE confirmation text, shown for BD and CF needles alike.
        "confirm_question": "Wurde die Dosierung abgeschlossen?\n\n"
                            "Mit dem Prozess fortfahren?",
        "running_title": "L\u00e4uft",
        "running_msg": "Bitte \u201eStopp\u201c dr\u00fccken und warten, bis der "
                       "Prozess beendet ist, bevor das Fenster geschlossen "
                       "wird.",
        "stopped_error": "Wegen eines Fehlers gestoppt.",
        "ok": "OK",
        "err_xlwings": "F\u00fcr die Excel-\u00dcbertragung wird xlwings "
                       "ben\u00f6tigt. Installation mit "
                       "'python -m pip install xlwings', Excel ge\u00f6ffnet "
                       "lassen und erneut versuchen.",
        "err_no_excel": "Es wurde keine laufende Excel-Instanz gefunden.",
        "err_excel_access": "Auf Excel konnte nicht zugegriffen werden. "
                            "Arbeitsmappe in der Desktop-Version von Excel "
                            "\u00f6ffnen, eine Zielzelle ausw\u00e4hlen und "
                            "erneut versuchen.",
        "err_no_cell": "In Excel ist derzeit keine Tabellenzelle "
                       "ausgew\u00e4hlt. Eine Zelle ausw\u00e4hlen und erneut "
                       "auf \u201eNach Excel \u00fcbertragen\u201c klicken.",
        "err_one_cell": "Vor der \u00dcbertragung des Drehmoments genau eine "
                        "Excel-Zelle ausw\u00e4hlen.",
        "err_write": "Excel konnte nicht in die ausgew\u00e4hlte Zelle "
                     "schreiben. Pr\u00fcfen, ob Arbeitsmappe und "
                     "Tabellenblatt bearbeitbar sind, und erneut versuchen.",
    },
}

# Optional: texts that come from process.py (status line / error popups) are
# English. Add exact-match translations here; anything not listed is shown
# unchanged. Example:  "Homing...": "Referenzfahrt...",
PROCESS_TEXT = {
    "de": {
    },
}


LANGUAGE_NAMES = {"en": "English", "de": "Deutsch"}


def T(key, **kw):
    s = STRINGS.get(LANG, STRINGS["en"]).get(key)
    if s is None:
        s = STRINGS["en"][key]
    return s.format(**kw) if kw else s


def tr_process(text):
    """Translate a text coming from process.py (falls back to the original)."""
    return PROCESS_TEXT.get(LANG, {}).get(text, text)


def kind_name(kind, mid=False):
    return T(f"kind_{kind}" + ("_mid" if mid else ""))


def display_name(name):
    """Needle name as shown on screen ('BD needle' -> 'BD-Nadel' in German).
    The original name stays the internal key."""
    if LANG == "de":
        return re.sub(r"\s*needle", " Nadel", name, flags=re.I)
    return name


# ------------------------------------------------- saved language preference
def settings_path():
    """Per-user settings file (never inside the install folder, which may be
    read-only, e.g. C:\\Program Files)."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home())
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "TorqueMeasurementApp" / "settings.json"


def load_saved_language():
    try:
        lang = json.loads(settings_path().read_text(encoding="utf-8")).get("language")
        return lang if lang in STRINGS else None
    except (OSError, ValueError, AttributeError):
        return None


def save_language(lang):
    try:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"language": lang}), encoding="utf-8")
    except OSError:
        pass  # not fatal: the language simply is not remembered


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
        self.status_var = tk.StringVar(value=T("ready"))
        self.progress_text_var = tk.StringVar(
            value=T("progress_fmt", text=T("ready")))
        self.percent_var = tk.StringVar(value="0%")
        self._progress = 0.0

        self._build_ui()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(50, self._poll)

    # ------------------------------------------------------------ build UI
    def _build_ui(self):
        """(Re)build every widget in the current language. Called once at
        start-up and again after each language change; all state lives in
        self / the tk variables, so nothing is lost."""
        root = self.root
        dev_mode = self.dev_mode
        for w in root.winfo_children():
            if not isinstance(w, tk.Toplevel):  # keep open popups alone
                w.destroy()
        self.cards = {}
        self.torque_btns = {}
        root.title(APP_NAME + ("  [DEV MODE]" if dev_mode else ""))
        P = self.PAD

        # ================= BOTTOM (packed first so it stays at the edge)
        ttk.Label(root, textvariable=self.status_var, style="Status.TLabel",
                  anchor="w").pack(side="bottom", fill="x")

        bottom = tk.Frame(root, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=P, pady=(6, 12))
        self.transfer_btn = ColorButton(
            bottom, text=T("transfer_btn"), width=200, height=46,
            command=self.transfer_to_excel, bg=SLATE, state="disabled",
            font=(FONT, 12))
        self.transfer_btn.pack(side="left")
        if dev_mode:
            self.graph_btn = ColorButton(
                bottom, text=T("show_graph"), width=190, height=46,
                command=self.show_graph, bg=SLATE, state="disabled",
                font=(FONT, 12))
            self.graph_btn.pack(side="left", padx=(14, 0))
        tk.Label(bottom, textvariable=self.excel_var, bg=BG, fg=TXT,
                 font=(FONT, 10), anchor="w", wraplength=380,
                 justify="left").pack(side="left", padx=(16, 0))

        # ================= TOP BAR
        top = tk.Frame(root, bg=BG)
        top.pack(side="top", fill="x", padx=P, pady=(12, 4))
        # Language button: shows the language it will switch TO.
        self.lang_btn = ColorButton(
            top, text=LANGUAGE_NAMES.get(self._next_lang(), self._next_lang()),
            command=self.switch_language, bg=SLATE, width=120, height=36,
            font=(FONT, 11))
        self.lang_btn.pack(side="right", padx=(10, 0))
        if dev_mode:
            ttk.Checkbutton(top, text=T("sim_check"),
                            variable=self.sim_var,
                            style="Big.TCheckbutton").pack(side="left")
            pill = tk.Canvas(top, width=132, height=40, bg=BG,
                             highlightthickness=0)
            _round_rect(pill, 1, 1, 131, 39, 18, fill=AMBER, outline=AMBER)
            pill.create_text(66, 20, text=T("dev_pill"), fill="white",
                             font=(FONT, 12, "bold"))
            pill.pack(side="right")

        # ================= NEEDLE CONFIGURATION & LIMITS
        needle_box = ttk.LabelFrame(root, text=T("needle_box"),
                                    style="Group.TLabelframe", padding=(14, 6, 14, 14))
        needle_box.pack(side="top", fill="x", padx=P, pady=(4, 0))
        needle_box.columnconfigure(0, weight=1, uniform="cards")
        needle_box.columnconfigure(1, weight=1, uniform="cards")
        needle_box.rowconfigure(0, weight=1)
        self._build_needle_cards(needle_box)

        # ================= CYCLE CONTROL
        cycle_box = ttk.LabelFrame(root, text=T("cycle_box"),
                                   style="Group.TLabelframe", padding=(14, 6, 14, 12))
        cycle_box.pack(side="top", fill="x", padx=P, pady=(12, 0))
        self.start_btn = ColorButton(cycle_box, text=T("start"),
                                     command=self.start, bg=GREEN,
                                     width=126, height=52)
        self.start_btn.grid(row=0, column=0, rowspan=2, padx=(0, 14))
        self.stop_btn = ColorButton(cycle_box, text=T("stop"),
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
        res_box = ttk.LabelFrame(root, text=T("results_box"),
                                 style="Group.TLabelframe", padding=(14, 4, 14, 8))
        res_box.pack(side="top", fill="x", padx=P, pady=(12, 0))
        res_box.columnconfigure(0, minsize=290)  # label column (fixed)
        res_box.columnconfigure(1, minsize=150)  # value column (fixed)
        res_box.columnconfigure(2, minsize=40)  # unit column  (fixed)
        label_font = (FONT, 16, "bold")
        self._torque_row(res_box, 0, T("assembly_torque"),
                         self.assembly_value_var, label_font)
        self._torque_row(res_box, 1, T("removal_torque"),
                         self.removal_value_var, label_font)

        self._refresh_cards()

        # restore button / progress states (matters after a language change)
        self._set_progress(self._progress)
        self.start_btn.config(state="disabled" if self.running else "normal")
        self.stop_btn.config(state="normal" if self.running else "disabled")
        self.lang_btn.config(state="disabled" if self.running else "normal")
        self.transfer_btn.config(
            state="normal" if self.transfer_kind else "disabled")
        if self.graph_btn:
            self.graph_btn.config(
                state="normal" if (not self.running and
                                   (self.graph or self.png_path)) else "disabled")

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
        title = tk.Label(head, text=display_name(bd_name), font=(FONT, 16, "bold"))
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
                body, text=T("option", n=r + 1), variable=self.torque_var,
                value=key, font=(FONT, 12), anchor="w", bd=0,
                highlightthickness=0, command=lambda k=key: self.select_torque_option(k))
            rb.grid(row=r, column=0, sticky="w", pady=2)
            self.torque_btns[key] = rb
            lab = []
            for col, (t, bold) in enumerate((
                    (T("fast_limit"), False),
                    (f"{cfg['fast_torque']:g} Nm", True),
                    (T("target"), False),
                    (f"{cfg['target_force']:g} Nm", True)), start=1):
                w = tk.Label(body, text=t, anchor="w",
                             font=(FONT, 12, "bold" if bold else "normal"))
                w.grid(row=r, column=col, sticky="w", padx=(0, 10), pady=2)
                lab.append(w)
            body_labels.append(lab)
        self.cards[bd_name] = dict(
            frame=card, icon=icon, title=title, kind="bd",
            frames=[head, body], labels=[title] + [w for l in body_labels for w in l])

        # ---------- fixed (CF) card  (only the first non-BD needle is shown)
        for n in other[:1]:
            card = tk.Frame(parent, highlightthickness=2, bd=0)
            card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
            head = tk.Frame(card)
            head.pack(fill="x", padx=14, pady=(10, 10))
            icon = tk.Canvas(head, width=24, height=24, highlightthickness=0)
            icon.pack(side="left")
            title = tk.Label(head, text=display_name(n), font=(FONT, 16, "bold"))
            title.pack(side="left", padx=(8, 0))
            self.cards[n] = dict(
                frame=card, icon=icon, title=title, kind="fixed", chips=[],
                frames=[head], labels=[title])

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
        self._progress = frac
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
        self.lang_btn.config(state="disabled")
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

    @staticmethod
    def _next_lang():
        langs = list(STRINGS)
        return langs[(langs.index(LANG) + 1) % len(langs)]

    def switch_language(self):
        """Switch to the next language, remember it and rebuild the window.
        Locked while a cycle is running."""
        global LANG
        if self.running:
            return
        status_was_ready = self.status_var.get() == T("ready")
        LANG = self._next_lang()
        save_language(LANG)
        self.excel_var.set("")
        if status_was_ready:
            self.status_var.set(T("ready"))
            self.progress_text_var.set(T("progress_fmt", text=T("ready")))
        # Rebuild after the click handler has returned (the clicked button
        # is destroyed by the rebuild).
        self.root.after(10, self._build_ui)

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
        self.status_var.set(T("stopping"))

    @staticmethod
    def _write_to_selected_excel_cell(value):
        """Write a numeric torque value to Excel's current single-cell selection."""
        try:
            import xlwings as xw
        except ImportError as exc:
            raise RuntimeError(T("err_xlwings")) from exc

        try:
            if xw.apps.count == 0:
                raise RuntimeError(T("err_no_excel"))
            try:
                app = xw.apps.active
            except Exception:
                app = xw.apps[0]
            selection = app.selection
        except Exception as exc:
            raise RuntimeError(T("err_excel_access")) from exc

        if not isinstance(selection, xw.Range):
            raise RuntimeError(T("err_no_cell"))
        try:
            if selection.count != 1:
                raise RuntimeError(T("err_one_cell"))

            selection.value = round(float(value), 4)

            # Move the selection one cell down
            app.selection.offset(1, 0).select()
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(T("err_write")) from exc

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
        self.excel_var.set(T("sending", kind=kind_name(kind, mid=True)))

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
        ttk.Button(win, text=T("ok"), width=10,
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
            messagebox.showwarning(T("running_title"), T("running_msg"))
            return
        self.root.destroy()

    # ------------------------------------------------------ worker thread
    def _ask_yes_no(self, _question=None):
        """Called from the worker thread; the popup is shown by the GUI thread.

        The question text coming from process.py is deliberately ignored:
        the confirmation always shows the same text (T('confirm_question')),
        regardless of needle type and in the selected language."""
        box = {"event": threading.Event(), "answer": False}
        self.q.put(("ask", T("confirm_question"), box))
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
            self.q.put(("status", T("stopped_error")))
            self.q.put(("error", f"{type(e).__name__}: {e}"))
            self.q.put(("done", (None, None)))

    # --------------------------------------------------------- GUI thread
    def _poll(self):
        try:
            while True:
                kind, *data = self.q.get_nowait()
                if kind == "status":
                    text = tr_process(data[0])
                    self.status_var.set(text)
                    self.progress_text_var.set(T("progress_fmt", text=text))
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
                        T("torque_ready", kind=kind_name(torque_kind)))
                elif kind == "excel_result":
                    torque_kind, value, err = data
                    if err is None:
                        self.excel_var.set(
                            T("transferred", kind=kind_name(torque_kind),
                              value=value))
                    else:
                        self.excel_var.set("")
                        self._show_error_popup(
                            T("xfer_failed_title"),
                            T("xfer_failed_msg",
                              kind=kind_name(torque_kind, mid=True),
                              value=value, err=err))
                        # Re-arm for a manual retry, unless a newer torque
                        # is already waiting.
                        if self.transfer_kind is None and not self.stop_event.is_set():
                            self.transfer_kind = torque_kind
                            self.transfer_value = value
                            self.transfer_btn.config(state="normal")
                elif kind == "error":
                    self._show_error_popup(T("error_title"), tr_process(data[0]))
                elif kind == "ask":
                    # Shown after the loop, and only once no error popup is open.
                    self._pending_asks.append(
                        (data[0], data[1], time.monotonic() + self.CONFIRM_DELAY_S))
                elif kind == "done":
                    self.running = False
                    self.graph, self.png_path = data[0]
                    self.start_btn.config(state="normal")
                    self.stop_btn.config(state="disabled")
                    self.lang_btn.config(state="normal")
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
                T("confirm_title"), question, parent=self.root)
            box["event"].set()

        self.root.after(50, self._poll)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true",
                        help="dev mode: enables simulation checkbox and graph button")
    parser.add_argument("--lang", choices=sorted(STRINGS), default=None,
                        help="start-up language (en / de); overrides the "
                             "saved choice")
    args = parser.parse_args()
    env_lang = os.environ.get("TORQUE_APP_LANG", "").lower()
    LANG = (args.lang or load_saved_language()
            or (env_lang if env_lang in STRINGS else None) or "en")

    root = tk.Tk()
    App(root, dev_mode=args.dev)
    root.mainloop()