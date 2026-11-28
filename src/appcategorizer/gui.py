# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Desktop app: ``appcategorizer-gui`` or ``python app.py``.

One window built with Tkinter alone, styled by ``gui_theme``. Type an app name,
several separated by commas, or open a list; each result is added to the list,
which can be saved as CSV. Double-click a result to see what each source found.

Lookups run on a background event loop, so the window stays responsive. The
choices are remembered between sessions; API keys never are.
"""

import asyncio
import csv
import json
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import traceback
import webbrowser
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from tkinter import filedialog, font, ttk
from urllib.parse import urlsplit

from platformdirs import user_config_dir

from ._version import AUTHOR, PROJECT_URL, YEARS, __version__
from .api import Categorizer
from .cache import ResultCache
from .categories import DEFAULT_CATEGORIES, OTHERS, Category
from .cli import load_dotenv_file, read_names
from .gui_settings import DEFAULTS as OPTION_DEFAULTS
from .gui_settings import SettingsWindow, check_settings, days_text
from .gui_theme import (ACCENT, ACCENT_HOVER, CANVAS, DANGER, DONE, FAINT, INK, MUTED, SURFACE, WAIT, Theme,
                        match_title_bar)
from .llm import PROVIDERS, LLMError
from .results import Result
from .sources import SOURCES

STATUS_KINDS = {WAIT: "wait", DONE: "done", DANGER: "error"}  # status colour -> header label look; others idle

MODES = {  # what the menu shows -> library mode
    "On this computer (no account needed)": "local",
    "LLM provider, app name only": "llm",
    "LLM provider, app name and store data": "llm+metadata",
}
MODE_NAMES = {"local": "Local", "llm": "LLM", "llm+metadata": "LLM + data"}
PROVIDER_NAMES = {p.label: p.name for p in PROVIDERS.values()}
SERVER_PROVIDERS = ("ollama", "custom")  # the ones where the user picks the server URL
CONFIG_DIR = Path(user_config_dir("appcategorizer", appauthor=False))
SETTINGS_PATH = CONFIG_DIR / "settings.json"
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")  # what spreadsheets read as the start of a formula


def load_settings() -> dict:
    settings = {"mode": "local", "provider": "openai", "model": "", "base_url": "", "cache": True, **OPTION_DEFAULTS}
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        settings.update({key: value for key, value in saved.items() if key in settings})
    except (OSError, ValueError, AttributeError):
        pass
    if settings["mode"] not in MODE_NAMES:
        settings["mode"] = "local"
    if settings["provider"] not in PROVIDERS:
        settings["provider"] = "openai"
    return check_settings(settings)  # categories, sources and numbers


def save_settings(settings: dict) -> None:
    try:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        pass


def split_names(text: str) -> list[str]:
    """App names typed or pasted in the entry, separated by commas, semicolons or new lines."""
    return list(dict.fromkeys(part.strip() for part in re.split(r"[,;\r\n\t]", text) if part.strip()))


def shorten(text: str, limit: int = 48) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def csv_cell(value: object) -> str:
    """``value`` as a CSV cell that a spreadsheet shows as text, never runs as a formula.

    App names come from inventories and installers, so a name such as
    ``=HYPERLINK(...)`` is escaped with a leading quote.
    """
    text = str(value)
    return "'" + text if text.startswith(FORMULA_START) else text


def web_url(url: str | None) -> str | None:
    """``url`` when it is an http or https address, so safe to hand to the browser; otherwise None.

    Store pages come from remote data, which could hold ``file:`` or other links.
    """
    url = (url or "").strip()
    parts = urlsplit(url)
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def work_area(window: tk.Misc) -> tuple[int, int, int, int]:
    """Left, top, right, bottom of the usable part of the window's screen (without taskbar or dock)."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class MonitorInfo(ctypes.Structure):
                _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                            ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

            user32 = ctypes.WinDLL("user32")  # a private handle, so these prototypes stay local
            user32.MonitorFromWindow.restype = wintypes.HMONITOR
            user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
            user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]
            info = MonitorInfo(ctypes.sizeof(MonitorInfo))
            frame = int(window.winfo_toplevel().wm_frame(), 16)
            if user32.GetMonitorInfoW(user32.MonitorFromWindow(frame, 2), ctypes.byref(info)):  # 2: nearest screen
                return info.work.left, info.work.top, info.work.right, info.work.bottom
        except (AttributeError, OSError, ValueError):
            pass
    # Elsewhere Tk cannot see panels and docks, so leave some room for them.
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight() - 80


class Worker:
    """A background event loop; results are handed back to the Tk thread through a queue."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.loop = asyncio.new_event_loop()
        self._events: queue.Queue[Callable[[], None]] = queue.Queue()
        threading.Thread(target=self.loop.run_forever, name="appcategorizer-gui", daemon=True).start()
        self._poll()

    def run(self, coro, on_done: Callable[[Future], None]) -> Future:
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        future.add_done_callback(lambda f: self._events.put(lambda: on_done(f)))
        return future

    def call_soon(self, fn: Callable[[], None]) -> None:
        """Run ``fn`` on the Tk thread; safe to call from any thread."""
        self._events.put(fn)

    def _poll(self) -> None:
        try:
            while True:
                try:
                    callback = self._events.get_nowait()
                except queue.Empty:
                    break
                try:
                    callback()
                except Exception as exc:  # noqa: BLE001 - one failure must not stop the window
                    # The same handler as Tk's own callbacks: the App shows it in the window
                    self.root.report_callback_exception(type(exc), exc, exc.__traceback__)
        finally:
            self.root.after(50, self._poll)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = load_settings()
        self.worker = Worker(root)
        self.categorizer: Categorizer | None = None
        self._categorizer_key = None
        self.job: Future | None = None
        self.total = self.done = self.errors = 0
        self.results: dict[str, tuple[Result, float]] = {}  # list row -> (result, seconds)
        self.shown: Result | None = None
        self._auto_row = ""
        self._side_link = False
        self._fit_pending = False
        self.compact = False
        self.cards: list[tuple[ttk.Frame, int]] = []  # this window's cards and their inset, tightened on short screens
        self.llm_window: tk.Toplevel | None = None
        self.settings_window: SettingsWindow | None = None
        self.llm_rows: dict[str, list[tk.Widget]] = {}
        self.model_box: ttk.Combobox | None = None
        self.key_hint = tk.StringVar()

        self.theme = theme = Theme(root)
        self.px = px = theme.px
        # Spacing as seen: fields and buttons keep a ring of room around them, which counts in their gaps
        self.card_padding = (px(18), px(14))
        self.card_gap = px(10)
        self.row_gap = max(0, px(8) - 2 * theme.ring)
        theme.use_categories(self._category_names())
        root.title(f"AppCategorizer {__version__}")
        root.configure(bg=CANVAS)
        root.iconphoto(True, *theme.icons)
        root.minsize(px(520), 0)
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("tk::mac::Quit", self.close)  # Cmd+Q
        self._match_title_bar(root)

        main = tk.Frame(root, bg=CANVAS, padx=px(16) - theme.card_margin, pady=px(8))
        main.pack(fill=tk.BOTH, expand=True)
        self._build_header(main)
        self._build_footer(main)  # packed early, so it stays visible when the window is short
        self._build_form(main)
        self._build_result(main)
        self._build_list(main)
        # Started without a console, Tk's own report (a traceback on stderr) would go nowhere
        root.report_callback_exception = self._report_error

        for var in (self.mode_var, self.provider_var, self.model_var, self.url_var, self.cache_var):
            var.trace_add("write", lambda *_: self._settings_changed())
        self.provider_var.trace_add("write", lambda *_: self._provider_changed())
        self.mode_var.trace_add("write", lambda *_: self._mode_changed())
        self.key_var.trace_add("write", lambda *_: self._update_form())
        self._update_form()
        self._show(None)
        self._set_status("Ready", MUTED)
        root.bind("<Escape>", lambda _e: self.stop())
        self.names_entry.focus_set()
        self._fit_to_screen()

    # -- look --------------------------------------------------------------------

    def _dialog(self, title: str, heading: str | None = None) -> tk.Toplevel:
        """A window of this app over the main one: its background, title bar and big title."""
        theme, px = self.theme, self.px
        window = tk.Toplevel(self.root, bg=CANVAS, padx=px(16) - theme.card_margin, pady=px(12))
        window.title(title)
        window.transient(self.root)
        window.bind("<Escape>", lambda _e: window.destroy())
        self._match_title_bar(window)
        tk.Label(window, text=heading or title, bg=CANVAS, fg=INK, font=theme.title).pack(
            anchor=tk.W, padx=theme.card_margin)
        return window

    def _match_title_bar(self, window: tk.Misc) -> None:
        if sys.platform == "win32":  # once the window exists on screen
            window.bind("<Map>", lambda e: e.widget is window and match_title_bar(window), add="+")

    def _card(self, parent: tk.Misc, expand: bool = False, inset: int = 0) -> ttk.Frame:
        """A white panel with rounded corners and a soft shadow.

        ``inset``: room its outer widgets already keep around them (the focus ring
        of fields and buttons), taken off its padding so its edges look even.
        """
        margin = self.theme.card_margin  # the shadow's room, around the panel
        side, top = self.card_padding
        card = ttk.Frame(parent, style="Panel.TFrame",
                         padding=(side + margin, top + margin - inset, side + margin - inset, top + margin - inset))
        card.pack(fill=tk.BOTH if expand else tk.X, expand=expand, pady=(max(0, self.card_gap - 2 * margin), 0))
        if parent.winfo_toplevel() is self.root:
            self.cards.append((card, inset))
        return card

    def _label(self, parent: tk.Misc, text: str, row: int, top: int | None = None) -> tk.Label:
        label = tk.Label(parent, text=text, bg=SURFACE, fg=MUTED, font=self.theme.body)
        label.grid(row=row, column=0, sticky=tk.W, padx=(0, self.px(14)),
                   pady=(self.row_gap if top is None else top, 0))
        return label

    def _link(self, label: tk.Label, command: Callable[[], object], color: str = INK) -> None:
        """Make ``label`` act as a link: a hand cursor, a darker colour under the mouse."""
        label.config(fg=color, cursor="hand2")
        label.bind("<Enter>", lambda _e: label.config(fg=INK if color != INK else MUTED))
        label.bind("<Leave>", lambda _e: label.config(fg=color))
        label.bind("<Button-1>", lambda _e: command())

    # -- layout ------------------------------------------------------------------

    def _build_header(self, main: tk.Frame) -> None:
        theme, px = self.theme, self.px
        header = tk.Frame(main, bg=CANVAS)
        header.pack(fill=tk.X, padx=theme.card_margin, pady=(px(2), px(4)))
        tk.Label(header, image=theme.logo, bg=CANVAS).pack(side=tk.LEFT, padx=(0, px(10)))
        tk.Label(header, text="AppCategorizer", bg=CANVAS, fg=INK, font=theme.title).pack(side=tk.LEFT)
        self.status_label = ttk.Label(header, compound=tk.LEFT)
        self.status_label.pack(side=tk.RIGHT)
        ttk.Button(header, text="Settings", image=theme.gear, compound=tk.LEFT, style="Toolbar.TButton",
                   command=self.open_settings).pack(side=tk.RIGHT, padx=(0, px(6)))

    def _build_footer(self, main: tk.Frame) -> None:
        theme = self.theme
        footer = tk.Frame(main, bg=CANVAS)
        footer.pack(side=tk.BOTTOM, fill=tk.X, padx=theme.card_margin, pady=(self.px(6), 0))
        tk.Label(footer, text=f"© {YEARS} {AUTHOR}", bg=CANVAS, fg=FAINT, font=theme.small).pack(side=tk.LEFT)
        link = tk.Label(footer, text=PROJECT_URL.removeprefix("https://"), bg=CANVAS, font=theme.small_link)
        link.pack(side=tk.RIGHT)
        self._link(link, lambda: webbrowser.open(PROJECT_URL), FAINT)

    def _build_form(self, main: tk.Frame) -> None:
        s, theme, px, gap = self.settings, self.theme, self.px, self.row_gap
        form = self._card(main, inset=theme.ring)
        form.columnconfigure(1, weight=1)

        self._label(form, "Apps", 0, top=0)
        self.names_entry = ttk.Entry(form, font=theme.body)
        try:  # Tk 9 shows a hint in the empty field
            self.names_entry.configure(placeholder="For example: GIMP, Firefox, Slack")
        except tk.TclError:
            pass
        self.names_entry.grid(row=0, column=1, sticky=tk.EW)
        self.names_entry.bind("<Return>", lambda _e: self.start())
        self.names_entry.bind("<<Paste>>", self._paste)
        ttk.Button(form, text="Open list…", command=self.open_list).grid(row=0, column=2, sticky=tk.EW,
                                                                         padx=(px(6), 0))

        mode_label = next(label for label, mode in MODES.items() if mode == s["mode"])
        self.mode_var = tk.StringVar(value=mode_label)
        self._label(form, "Classify", 1)
        ttk.Combobox(form, textvariable=self.mode_var, values=list(MODES), state="readonly",
                     font=theme.body).grid(row=1, column=1, columnspan=2, sticky=tk.EW, pady=(gap, 0))

        # The LLM settings live in their own small window (open_llm_settings), so
        # this one keeps the same height in every mode; here, a one-line summary.
        self.provider_var = tk.StringVar(value=PROVIDERS[s["provider"]].label)
        self.model_var = tk.StringVar(value=s["model"] or PROVIDERS[s["provider"]].default_model or "")
        self.key_var = tk.StringVar()
        self.url_var = tk.StringVar(value=s["base_url"])
        self.llm_summary = tk.Label(form, bg=SURFACE, fg=INK, font=theme.body, anchor=tk.W, justify=tk.LEFT, width=1)
        self.llm_summary.grid(row=2, column=1, sticky=tk.EW, padx=(theme.ring, 0), pady=(gap, 0))
        self.llm_summary.bind("<Configure>", lambda e: self.llm_summary.config(wraplength=e.width))
        change = ttk.Button(form, text="Change…", command=self.open_llm_settings)
        change.grid(row=2, column=2, sticky=tk.EW, padx=(px(6), 0), pady=(gap, 0))
        self.llm_line = (self._label(form, "Provider", 2), self.llm_summary, change)

        # The main action closes the form, right above what it produces
        self.cache_var = tk.BooleanVar(value=bool(s["cache"]))
        self.cache_check = ttk.Checkbutton(form, text=f"Remember results for {days_text(s['cache_days'])}",
                                           variable=self.cache_var)
        self.cache_check.grid(row=3, column=0, columnspan=2, sticky=tk.W, pady=(px(10), 0))
        self.action = ttk.Button(form, text="Categorize", style="Primary.TButton", command=self.toggle, cursor="hand2")
        self.action.grid(row=3, column=2, sticky=tk.EW, padx=(px(6), 0), pady=(px(10), 0))
        # Messages come under the button, so it never moves away from the pointer
        self.message = tk.Label(form, bg=SURFACE, fg=DANGER, font=theme.body, justify=tk.LEFT, anchor=tk.W)
        self.message.grid(row=4, column=0, columnspan=3, sticky=tk.EW, pady=(px(6), theme.ring))
        self.message.grid_remove()
        form.bind("<Configure>", lambda e: self.message.config(wraplength=e.width - px(48)))
        self._provider_changed(initial=True)

    def _build_result(self, main: tk.Frame) -> None:
        theme, px = self.theme, self.px
        card = self._card(main)
        # The app, a line about the lookup, and the Details link (or the progress)
        top = tk.Frame(card, bg=SURFACE)
        top.pack(fill=tk.X)
        self.side_label = tk.Label(top, bg=SURFACE, fg=MUTED, font=theme.body)
        self.side_label.pack(side=tk.RIGHT)  # packed first: on a narrow window, the line about the lookup gives way
        self.side_label.bind("<Button-1>", lambda _e: self._side_link and self.show_details())
        self.side_label.bind("<Enter>", lambda _e: self._side_link and self.side_label.config(fg=ACCENT_HOVER))
        self.side_label.bind("<Leave>", lambda _e: self._side_link and self.side_label.config(fg=ACCENT))
        self.app_label = tk.Label(top, bg=SURFACE, fg=MUTED, font=theme.body)
        self.app_label.pack(side=tk.LEFT)
        self.meta_label = tk.Label(top, bg=SURFACE, fg=MUTED, font=theme.small)
        self.meta_label.pack(side=tk.LEFT, padx=(px(10), 0))

        # The category, as a pill in its own colour
        self.category_label = ttk.Label(card, style="Tag.TLabel", compound=tk.LEFT)
        self.category_label.pack(anchor=tk.W, pady=(px(8), 0))
        # How sure, as a bar in the same colour, and in figures
        sure = tk.Frame(card, bg=SURFACE)
        sure.pack(fill=tk.X, pady=(px(8), 0))
        sure.columnconfigure(0, weight=1)
        self.confidence_bar = ttk.Progressbar(sure, orient=tk.HORIZONTAL, maximum=100, style=theme.bar(None))
        self.confidence_bar.grid(row=0, column=0, sticky=tk.EW)
        self.confidence_label = tk.Label(sure, bg=SURFACE, fg=INK, font=theme.number, width=5, anchor=tk.E)
        self.confidence_label.grid(row=0, column=1, sticky=tk.E, padx=(px(8), 0))

    def _build_list(self, main: tk.Frame) -> None:
        theme, px = self.theme, self.px
        card = self._card(main, expand=True)
        top = tk.Frame(card, bg=SURFACE)
        top.pack(fill=tk.X)
        self.list_title = tk.Label(top, text="Results", bg=SURFACE, fg=INK, font=theme.strong)
        self.list_title.pack(side=tk.LEFT)
        ttk.Button(top, text="Clear", style="Small.Quiet.TButton", command=self.clear_results).pack(side=tk.RIGHT)
        ttk.Button(top, text="Save CSV…", style="Small.TButton", command=self.save_csv).pack(side=tk.RIGHT,
                                                                                         padx=(0, px(2)))

        body = tk.Frame(card, bg=SURFACE)
        body.pack(fill=tk.BOTH, expand=True, pady=(px(4), 0))
        measure = font.Font(root=self.root, font=theme.body).measure
        widths = (measure("Visual Studio Code"), max(measure(c) for c in Category), measure("Confidence"))
        self.tree = self._table(body, zip(("app", "category", "confidence"), ("App", "Category", "Confidence"), widths),
                                5, dots=True)
        self.tree.column("confidence", anchor=tk.E, stretch=False)
        self.tree.heading("confidence", anchor=tk.E)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _e: self.show_details())

    def _table(self, parent: tk.Misc, columns, height: int, dots: bool = False) -> ttk.Treeview:
        """A list; ``columns`` holds (name, title, text width in pixels). ``dots`` adds a first column for category dots.

        Its scroll bar shows only when the rows do not all fit.
        """
        px = self.px
        columns = list(columns)
        tree = ttk.Treeview(parent, columns=[c[0] for c in columns], show="tree headings" if dots else "headings",
                            height=height, selectmode="browse")
        if dots:
            tree.column("#0", width=px(26), minwidth=px(26), stretch=False, anchor=tk.CENTER)
        for name, title, width in columns:
            tree.heading(name, text=title, anchor=tk.W)
            tree.column(name, width=width + px(24), minwidth=px(60), anchor=tk.W)
        tree.tag_configure("error", foreground=DANGER)
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        tree.grid(row=0, column=0, sticky=tk.NSEW)
        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=tree.yview, style="Slim.Vertical.TScrollbar")
        scrollbar.grid(row=0, column=1, sticky=tk.NS, padx=(px(4), 0))
        # Its room stays reserved, so the window keeps its size when it shows or hides
        parent.columnconfigure(1, minsize=scrollbar.winfo_reqwidth() + px(4))

        def scrolled(first: str, last: str) -> None:
            scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scrollbar.grid_remove()
            else:
                scrollbar.grid()

        tree.configure(yscrollcommand=scrolled)
        return tree

    # -- small helpers -----------------------------------------------------------

    def _set_status(self, text: str, color: str) -> None:
        style, dot = self.theme.status(STATUS_KINDS.get(color, "idle"))
        self.status_label.config(text=text, style=style, image=dot)

    def _set_message(self, text: str = "", color: str = DANGER) -> None:
        self.message.config(text=text, fg=color)
        if text:
            self.message.grid()
        else:
            self.message.grid_remove()
        self._fit_to_screen()

    def _report_error(self, exc: type[BaseException], value: BaseException, tb) -> None:
        """A bug in a window callback: printed to the console, if any, and shown in the window."""
        if sys.stderr is not None:
            traceback.print_exception(exc, value, tb)
        try:
            self._set_message(f"Something went wrong: {exc.__name__}: {value}")
        except tk.TclError:  # the window is closing
            pass

    def _fit_to_screen(self) -> None:
        """Soon (once the layout has settled), keep the whole window on its screen."""
        if not self._fit_pending:
            self._fit_pending = True
            self.root.after_idle(self._do_fit)

    def _do_fit(self) -> None:
        # The window may not be taller than the usable screen; when its content
        # needs more, the results list (packed last) gets fewer rows, and on short
        # screens the layout gets tighter. A window hanging below the taskbar is moved up.
        self._fit_pending = False
        root = self.root
        root.update_idletasks()  # let the new layout settle before measuring it
        if not root.winfo_ismapped():
            root.after(50, self._fit_to_screen)
            return
        left, top, right, bottom = work_area(root)
        title = root.winfo_rooty() - root.winfo_y()  # title bar and top border
        border = root.winfo_rootx() - root.winfo_x()
        max_height = bottom - top - title - border
        # Losing a row or two of the list is fine; more than that, tighten the layout.
        if root.winfo_reqheight() - max_height > 2 * self.theme.row_height and not self.compact:
            self._make_compact()
            root.update_idletasks()
        root.maxsize(right - left - 2 * border, max_height)
        height = min(root.winfo_reqheight(), max_height)
        y = max(top, min(root.winfo_y(), bottom - border - height - title))
        if y != root.winfo_y():
            root.geometry(f"+{root.winfo_x()}+{y}")

    def _make_compact(self) -> None:
        """For short screens: tighter cards."""
        self.compact = True
        px, margin = self.px, self.theme.card_margin
        side, top = self.card_padding[0], px(9)
        for card, inset in self.cards:
            card.configure(padding=(side + margin, top + margin - inset, side + margin - inset, top + margin - inset))
            card.pack_configure(pady=(max(0, px(6) - 2 * margin), 0))

    def _set_side(self, text: str, link: bool = False) -> None:
        self._side_link = link
        self.side_label.config(text=text, fg=ACCENT if link else MUTED, cursor="hand2" if link else "",
                               font=self.theme.link if link else self.theme.body)

    def _paste(self, event: tk.Event) -> str:
        """Pasting several lines puts them on one line, separated by commas."""
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            return "break"
        entry = event.widget
        if entry.selection_present():
            entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
        entry.insert(tk.INSERT, re.sub(r"\s*[\r\n]+\s*", ", ", text.strip()))
        return "break"

    # -- settings ----------------------------------------------------------------

    def _mode(self) -> str:
        return MODES[self.mode_var.get()]

    def _provider(self):
        return PROVIDERS[PROVIDER_NAMES[self.provider_var.get()]]

    def _missing_key(self) -> bool:
        provider = self._provider()
        return provider.needs_key and not self.key_var.get().strip() and not any(map(os.environ.get, provider.env_keys))

    def _update_form(self) -> None:
        provider = self._provider()
        for widget in self.llm_line:
            widget.grid() if self._mode() != "local" else widget.grid_remove()
        model = self.model_var.get().strip()
        problem = "needs a model name" if not model else "needs an API key" if self._missing_key() else ""
        self.llm_summary.config(text=" · ".join(filter(None, (provider.label, model, problem))),
                                fg=DANGER if problem else INK)
        if self.llm_window is not None and self.llm_window.winfo_exists():
            shown = {"Provider": True, "Model": True, "API key": bool(provider.env_keys),
                     "Server URL": provider.name in SERVER_PROVIDERS}
            for title, widgets in self.llm_rows.items():
                for widget in widgets:
                    widget.grid() if shown[title] else widget.grid_remove()
        self._fit_to_screen()

    def _mode_changed(self) -> None:
        if self._mode() != "local" and (self._missing_key() or not self.model_var.get().strip()):
            self.open_llm_settings()

    def _provider_changed(self, initial: bool = False) -> None:
        provider = self._provider()
        if self.model_box is not None and self.model_box.winfo_exists():
            self.model_box["values"] = provider.models
        if not initial:
            self.model_var.set(provider.default_model or "")
            self.url_var.set((provider.base_url or "") if provider.name in SERVER_PROVIDERS else "")
            self.key_var.set("")  # never send one provider's key to another
        elif provider.name == "ollama" and not self.url_var.get():
            self.url_var.set(provider.base_url)
        in_env = next((key for key in provider.env_keys if os.environ.get(key)), None)
        if in_env:
            hint = f"Leave empty to use {in_env} from the environment or .env."
        elif provider.needs_key:
            hint = f"Never saved. To keep it, set {provider.env_keys[0]} in a .env file."
        else:
            hint = "Optional, never saved."
        self.key_hint.set(hint)
        self._update_form()

    def _settings_changed(self) -> None:
        self._update_form()
        self.settings.update(mode=self._mode(), provider=self._provider().name, model=self.model_var.get().strip(),
                             base_url=self.url_var.get().strip(), cache=self.cache_var.get())
        save_settings(self.settings)

    def _get_categorizer(self) -> Categorizer | None:
        mode, provider = self._mode(), self._provider()
        model, api_key = self.model_var.get().strip(), self.key_var.get().strip()
        url = self.url_var.get().strip() if provider.name in SERVER_PROVIDERS else ""
        options = self.settings
        key = (mode, self.cache_var.get(), json.dumps(options["categories"]), json.dumps(options["sources"]),
               options["cache_days"], options["timeout"])
        key += () if mode == "local" else (provider.name, model, api_key, url)
        if self.categorizer is not None and key == self._categorizer_key:
            return self.categorizer
        if mode != "local" and self._missing_key():
            self._set_message(f"{provider.label} needs an API key: type it in the provider window, "
                              f"or set {provider.env_keys[0]} in a .env file.")
            self.open_llm_settings()
            return None
        try:
            categorizer = Categorizer(
                mode,
                provider=provider.name if mode != "local" else None,
                model=model or None,
                api_key=api_key or None,
                base_url=url or None,
                categories=options["categories"],
                sources=options["sources"],
                cache=self.cache_var.get(),
                cache_days=options["cache_days"],
                timeout=options["timeout"],
                on_progress=lambda name, message: self.worker.call_soon(lambda: self._progress(message)),
            )
        except (ValueError, LLMError) as exc:
            text = str(exc)
            self._set_message(text[:1].upper() + text[1:])
            return None
        if self.categorizer is not None:
            self.worker.run(self.categorizer.aclose(), lambda _f: None)
        self.categorizer, self._categorizer_key = categorizer, key
        return categorizer

    def _category_names(self) -> list[str]:
        return list(self.settings["categories"] or DEFAULT_CATEGORIES)

    def open_settings(self) -> None:
        if self.settings_window is not None and self.settings_window.window.winfo_exists():
            self.settings_window.window.lift()
            return
        self.settings_window = SettingsWindow(self)

    def apply_settings(self, **options) -> None:
        """Keep the Settings window's choices (categories, sources, numbers); the next lookups use them."""
        self.settings.update(options)
        check_settings(self.settings)  # the defaults are kept as None
        save_settings(self.settings)
        self.theme.use_categories(self._category_names())
        self.cache_check.config(text=f"Remember results for {days_text(self.settings['cache_days'])}")
        self._set_message("Settings saved. They apply to the next apps you categorize.", MUTED)

    def clear_cache(self) -> int:
        """Forget every remembered result (a button of the Settings window); returns how many there were."""
        cache = ResultCache()
        try:
            return cache.clear()
        finally:
            cache.close()

    # -- categorizing ------------------------------------------------------------

    def toggle(self) -> None:
        if self.job is None:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        if self.job is not None:
            return
        names = split_names(self.names_entry.get())
        if not names:
            self._set_message("Type an app name first, for example GIMP.")
            self.names_entry.focus_set()
            return
        categorizer = self._get_categorizer()
        if categorizer is None:
            return
        self._set_message()
        self.total, self.done, self.errors = len(names), 0, 0
        self.action.config(text="Stop", style="Danger.TButton")
        self._set_status("Working…" if len(names) == 1 else f"Working… 0 / {len(names)}", WAIT)
        if len(names) == 1:
            # The card waits for this app, so the list must follow its row when it comes
            self.tree.selection_remove(*self.tree.selection())
            self._show(None, waiting=names[0])
        self.job = self.worker.run(self._categorize_all(categorizer, names, self.settings["concurrency"]),
                                   self._finished)

    async def _categorize_all(self, categorizer: Categorizer, names: list[str], concurrency: int) -> None:
        semaphore = asyncio.Semaphore(concurrency)

        async def one(name: str) -> None:
            async with semaphore:
                started = time.perf_counter()
                try:
                    result = await categorizer.acategorize(name)
                except Exception as exc:  # noqa: BLE001 - shown in the list
                    result = Result(name, OTHERS, 0.0, categorizer.mode, error=f"{type(exc).__name__}: {exc}")
                seconds = time.perf_counter() - started
            self.worker.call_soon(lambda: self._add(result, seconds))

        await asyncio.gather(*(one(name) for name in names))

    def _progress(self, message: str) -> None:
        if self.job is not None and self.total == 1:
            self._set_side(shorten(message))

    def _add(self, result: Result, seconds: float) -> None:
        self.done += 1
        self.errors += bool(result.error)
        row = self.tree.insert("", tk.END, image=self.theme.dot(result.category, bool(result.error)),
                               tags=("error",) if result.error else (), values=(
            result.name, "Error" if result.error else result.category,
            "" if result.error else f"{result.confidence:.0%}"))
        self.results[row] = (result, seconds)
        self.list_title.config(text=f"Results ({len(self.results)})")
        # Follow new results, unless the user picked another row meanwhile
        if self.tree.selection() in ((), (self._auto_row,)):
            self._auto_row = row
            self.tree.selection_set(row)
            self.tree.see(row)
        if self.job is not None and self.total > 1:
            self._set_status(f"Working… {self.done} / {self.total}", WAIT)

    def _finished(self, future: Future) -> None:
        self.job = None
        self.action.config(text="Categorize", style="Primary.TButton", state=tk.NORMAL)
        if future.cancelled():
            self._set_status("Stopped", MUTED)
        elif future.exception() is not None:
            self._set_status("Error", DANGER)
            self._set_message(f"{type(future.exception()).__name__}: {future.exception()}")
        elif self.errors:
            self._set_status(f"Done, {self.errors} failed", DANGER)
        else:
            self._set_status("Done", DONE)
        self._show(*self.results.get(self._selected(), (None, 0.0)))  # also ends a "waiting" card
        self.names_entry.focus_set()

    def stop(self) -> None:
        if self.job is not None:
            self._set_status("Stopping…", WAIT)
            self.action.config(text="Stopping…", state=tk.DISABLED)
            self.job.cancel()

    # -- showing results ---------------------------------------------------------

    def _selected(self) -> str:
        selection = self.tree.selection()
        return selection[0] if selection else ""

    def _on_select(self, _event=None) -> None:
        entry = self.results.get(self._selected())
        if entry:
            self._set_message()
            self._show(*entry)

    def _show(self, result: Result | None, seconds: float = 0.0, waiting: str = "") -> None:
        self.shown = result
        theme = self.theme
        if result is None:
            if waiting:
                self.app_label.config(text=waiting, fg=INK, font=theme.strong)
            else:
                self.app_label.config(text="Type an app name, or several separated by commas.", fg=MUTED,
                                      font=theme.body)
            self.meta_label.config(text="")
            self._set_category("Looking it up…" if waiting else "—")
            self._set_side("")
            return
        self.app_label.config(text=result.name, fg=INK, font=theme.strong)
        if result.error:
            self._set_category("Not categorized", error=True)
        else:
            self._set_category(result.category, result.category, result.confidence)
        found = len({e.source for e in result.evidence})
        about = ["remembered"] if result.cached else []
        if result.mode != "llm":
            about.append(f"{found} source{'' if found == 1 else 's'}")
        about += [f"{MODE_NAMES.get(result.mode, result.mode)} mode", f"{seconds:.1f} s"]
        self.meta_label.config(text=" · ".join(about))
        if result.error:
            self._set_message(result.error)
        has_details = bool(result.evidence or (result.votes and result.mode != "local"))
        self._set_side("Details" if has_details else "", link=has_details)

    def _set_category(self, text: str, category: str | None = None, confidence: float = 0.0,
                      error: bool = False) -> None:
        """The tag (plain text when there is no category), and the bar and figure under it."""
        style, dot = self.theme.tag(category, error)
        self.category_label.config(text=text, style=style, image=dot)
        self.confidence_bar.config(style=self.theme.bar(category), value=round(confidence * 100))
        self.confidence_label.config(text=f"{confidence:.0%}" if category else "")

    def open_llm_settings(self) -> None:
        """A small window for the LLM provider, model, API key and server."""
        if self.llm_window is not None and self.llm_window.winfo_exists():
            self.llm_window.lift()
            return
        theme, px = self.theme, self.px
        window = self.llm_window = self._dialog("LLM provider")
        window.minsize(px(460), 0)
        window.geometry(f"+{self.root.winfo_rootx() + px(30)}+{self.root.winfo_rooty() + px(60)}")

        card = self._card(window, inset=theme.ring)
        card.columnconfigure(1, weight=1)
        self.model_box = ttk.Combobox(card, textvariable=self.model_var, values=self._provider().models, font=theme.body)
        fields = {
            "Provider": ttk.Combobox(card, textvariable=self.provider_var, values=list(PROVIDER_NAMES),
                                     state="readonly", font=theme.body, width=max(map(len, PROVIDER_NAMES))),
            "Model": self.model_box,
            "API key": ttk.Entry(card, textvariable=self.key_var, show="•", font=theme.body),
            "Server URL": ttk.Entry(card, textvariable=self.url_var, font=theme.body),
        }
        self.llm_rows = {}
        for row, (title, field) in enumerate(fields.items()):
            row += title == "Server URL"  # the key hint sits under the key
            space = 0 if row == 0 else self.row_gap
            field.grid(row=row, column=1, sticky=tk.EW, pady=(space, 0))
            self.llm_rows[title] = [self._label(card, title, row, top=space), field]
        hint = tk.Label(card, textvariable=self.key_hint, bg=SURFACE, fg=MUTED, font=theme.small,
                        justify=tk.LEFT, anchor=tk.W)
        hint.grid(row=3, column=1, sticky=tk.EW, padx=(theme.ring, 0), pady=(px(2), 0))
        hint.bind("<Configure>", lambda e: hint.config(wraplength=e.width))
        self.llm_rows["API key"].append(hint)

        ttk.Button(card, text="Done", style="Small.Primary.TButton", command=window.destroy,
                   cursor="hand2").grid(row=5, column=1, sticky=tk.E, pady=(px(12), 0))
        for sequence in ("<Return>", "<Escape>"):
            window.bind(sequence, lambda _e: window.destroy())
        self._update_form()
        (fields["API key"] if self._missing_key() else fields["Provider"]).focus_set()

    def show_details(self) -> None:
        """A window listing what each source found, and how it voted."""
        result = self.shown
        if result is None or not (result.evidence or result.votes):
            return
        theme, px = self.theme, self.px
        window = self._dialog(f"{result.name}: sources", result.name)
        mode = MODE_NAMES.get(result.mode, result.mode)
        tk.Label(window, text=f"{result.category}, {result.confidence:.0%} confidence, {mode} mode",
                 bg=CANVAS, fg=MUTED, font=theme.body).pack(anchor=tk.W, padx=theme.card_margin)

        card = self._card(window, expand=True)
        body = tk.Frame(card, bg=SURFACE)
        body.pack(fill=tk.BOTH, expand=True)
        votes = {vote.source: vote for vote in result.votes}
        rows, urls = [], []
        for item in result.evidence:
            source = SOURCES.get(item.source)
            vote = votes.get((source.group if source else None) or item.source) if result.mode == "local" else None
            rows.append((source.label if source else item.source, item.matched_name,
                         vote.category if vote else "", ", ".join(item.tags[:5])))
            urls.append(item.url)
        if result.mode != "local":  # the LLM gave one answer for all sources
            rows += [(vote.source, "", vote.category, "") for vote in result.votes]

        measure = font.Font(root=self.root, font=theme.body).measure
        titles = ("Source", "Found as", "Voted for", "Labels")
        widths = [min(px(380), max(measure(text) for text in column)) for column in zip(titles, *rows)]
        tree = self._table(body, zip(("source", "found", "vote", "labels"), titles, widths), min(12, len(rows)),
                           dots=True)
        links = {}
        for values, url in zip(rows, urls + [None] * len(rows)):
            row = tree.insert("", tk.END, values=values, image=theme.dot(values[2]) if values[2] else "")
            if url := web_url(url):
                links[row] = url
        tree.bind("<Double-1>", lambda _e: links.get(tree.focus()) and webbrowser.open(links[tree.focus()]))

        notes = ["Double-click a row to open its page."] if links else []
        if result.mode == "local":
            notes.append("Debian, Fedora and Arch share one vote, and so do Steam, GOG and itch.io.")
        if not notes:
            return
        note = tk.Label(window, text=" ".join(notes), bg=CANVAS, fg=MUTED, font=theme.small, justify=tk.LEFT,
                        anchor=tk.W)
        note.pack(fill=tk.X, padx=theme.card_margin, pady=(px(8), 0))
        note.bind("<Configure>", lambda e: note.config(wraplength=e.width))

    # -- files -------------------------------------------------------------------

    def open_list(self) -> None:
        path = filedialog.askopenfilename(title="Open a list of apps",
                                          filetypes=[("Text or CSV files", "*.txt *.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            names = read_names(Path(path))
        except (OSError, UnicodeDecodeError) as exc:
            self._set_message(f"Cannot read {Path(path).name}: {exc}")
            return
        self.names_entry.delete(0, tk.END)
        self.names_entry.insert(0, ", ".join(names))
        self._set_message(f"{len(names)} apps loaded from {Path(path).name}. Press Categorize to start.", MUTED)

    def save_csv(self) -> None:
        rows = [self.results[row][0] for row in self.tree.get_children()]
        if not rows:
            self._set_message("Nothing to save yet.", MUTED)
            return
        path = filedialog.asksaveasfilename(title="Save the results", defaultextension=".csv",
                                            initialfile="appcategorizer.csv",
                                            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            # utf-8-sig: the byte order mark makes Excel read accents right
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.writer(fh)
                writer.writerow(["name", "category", "confidence", "mode", "cached", "error"])
                for r in rows:
                    writer.writerow([csv_cell(value) for value in (
                        r.name, r.category, f"{r.confidence:.2f}", r.mode, r.cached, r.error or "")])
        except OSError as exc:
            self._set_message(f"Could not save {Path(path).name}: {exc}")
            return
        self._set_message(f"Saved {len(rows)} results to {Path(path).name}.", MUTED)

    def clear_results(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self.list_title.config(text="Results")
        self._set_message()
        if self.job is None:
            self._show(None)

    def close(self) -> None:
        self._settings_changed()
        if self.job is not None:
            self.job.cancel()
        if self.categorizer is not None:
            self.worker.run(self.categorizer.aclose(), lambda _f: None)
        self.root.after(150, self.root.destroy)


def load_env_files() -> None:
    """API keys from a .env file: the current folder's (or a parent's), then the settings folder's.

    Started from the Start menu or a dock, the current folder is anywhere, so a
    .env next to settings.json is always found. Variables already set win.
    """
    load_dotenv_file()
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    path = CONFIG_DIR / ".env"
    if path.is_file():
        load_dotenv(path, override=False)


def main() -> int:
    load_env_files()
    if sys.platform == "win32":
        try:  # sharp text on scaled displays
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    # The window class lets Linux desktops match the window to the installed
    # menu entry (StartupWMClass in packaging/linux), for its icon and dock place.
    root = tk.Tk(className="AppCategorizer")
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
