# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""The Settings window of the desktop app: categories, sources and lookups.

The choices are kept in the app's settings file with the others. Default
categories and sources are stored as ``None``, so a newer version's defaults
apply; only the user's own choices are written out.
"""

import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, ttk
from typing import TYPE_CHECKING

from .cache import DEFAULT_TTL_DAYS
from .categories import DEFAULT_CATEGORIES, OTHERS, resolve_categories
from .gui_theme import CANVAS, DANGER, INK, MUTED, SELECTED, SURFACE, assign_hues
from .sources import SOURCES

if TYPE_CHECKING:
    from .gui import App

DEFAULTS = {"categories": None, "sources": None, "cache_days": DEFAULT_TTL_DAYS, "timeout": 10, "concurrency": 4}
LIMITS = {  # setting -> (lowest, highest, choices offered in its menu)
    "cache_days": (1, 3650, (1, 7, 30, 90, 365)),
    "timeout": (2, 120, (5, 10, 20, 30, 60)),
    "concurrency": (1, 16, (1, 2, 4, 8, 16)),
}


def valid_categories(value: object) -> dict[str, str] | None:
    """Saved categories as ``{name: description}``; None for the defaults or anything unusable."""
    if not isinstance(value, (dict, list)):
        return None
    try:
        categories = resolve_categories(value)
    except (TypeError, ValueError):
        return None
    return None if categories == DEFAULT_CATEGORIES else categories


def valid_sources(value: object) -> list[str] | None:
    """Saved source names, in the usual order; None for all of them or anything unusable."""
    if not isinstance(value, list):
        return None
    chosen = [name for name in SOURCES if name in value]
    return chosen if chosen and len(chosen) < len(SOURCES) else None


def valid_number(key: str, value: object) -> int | float:
    low, high, _choices = LIMITS[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        return DEFAULTS[key]
    return int(value) if key == "concurrency" or float(value).is_integer() else value


def check_settings(settings: dict) -> dict:
    """``settings`` with the options of this window made valid (in place, and returned)."""
    for key in DEFAULTS:
        settings.setdefault(key, DEFAULTS[key])
    settings["categories"] = valid_categories(settings["categories"])
    settings["sources"] = valid_sources(settings["sources"])
    for key in LIMITS:
        settings[key] = valid_number(key, settings[key])
    return settings


def days_text(days: float) -> str:
    return f"{days:g} day{'s' if days != 1 else ''}"


class SettingsWindow:
    """Categories (names and descriptions), sources and lookup options, applied on Save."""

    def __init__(self, app: "App"):
        self.app = app
        theme, px, settings = app.theme, app.px, app.settings
        self.categories = list((settings["categories"] or DEFAULT_CATEGORIES).items())  # being edited
        self._filling = False  # True while the fields show the picked row (not an edit)
        self._shown: int | None = None  # the row the fields show

        window = self.window = app._dialog("Settings")
        window.geometry(f"+{app.root.winfo_rootx() + px(30)}+{app.root.winfo_rooty() + px(40)}")

        # Bottom row first, so it stays visible on a short screen
        margin = theme.card_margin
        bottom = tk.Frame(window, bg=CANVAS)
        bottom.pack(side=tk.BOTTOM, fill=tk.X, padx=margin - theme.ring, pady=(px(10) - theme.ring, 0))
        ttk.Button(bottom, text="Save", style="Canvas.Primary.TButton", command=self.save,
                   cursor="hand2").pack(side=tk.RIGHT)
        ttk.Button(bottom, text="Cancel", style="Canvas.TButton", command=window.destroy).pack(side=tk.RIGHT,
                                                                                            padx=(0, px(2)))
        self.message = tk.Label(bottom, bg=CANVAS, fg=DANGER, font=theme.body, justify=tk.LEFT, anchor=tk.W)
        self.message.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(theme.ring, 0))
        self.message.bind("<Configure>", lambda e: self.message.config(wraplength=e.width))

        columns = tk.Frame(window, bg=CANVAS)
        columns.pack(fill=tk.BOTH, expand=True)
        left = tk.Frame(columns, bg=CANVAS)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        right = tk.Frame(columns, bg=CANVAS)
        right.pack(side=tk.LEFT, fill=tk.Y, padx=(max(0, app.card_gap - 2 * margin), 0))
        self._build_categories(app._card(left, expand=True, inset=theme.ring))
        self._build_sources(app._card(right, inset=theme.ring))
        self._build_lookups(app._card(right, inset=theme.ring))
        self._fill_list()
        window.update_idletasks()
        window.minsize(window.winfo_reqwidth(), window.winfo_reqheight())

    # -- layout ------------------------------------------------------------------

    def _heading(self, card: tk.Misc, title: str, text: str, wrap: int = 0) -> None:
        theme, ring = self.app.theme, self.app.theme.ring
        tk.Label(card, text=title, bg=SURFACE, fg=INK, font=theme.strong, anchor=tk.W).pack(fill=tk.X, pady=(ring, 0))
        tk.Label(card, text=text, bg=SURFACE, fg=MUTED, font=theme.small, anchor=tk.W, justify=tk.LEFT,
                 wraplength=wrap).pack(fill=tk.X, pady=(0, self.app.px(6)))

    def _build_categories(self, card: ttk.Frame) -> None:
        app, theme, px, ring = self.app, self.app.theme, self.app.px, self.app.theme.ring
        self._heading(card, "Categories", f"Each app goes to one of them, or to {OTHERS} when none fits.")

        body = tk.Frame(card, bg=SURFACE)
        body.pack(fill=tk.BOTH, expand=True, padx=(0, ring))
        measure = font.Font(root=app.root, font=theme.body).measure
        self.tree = app._table(body, [("name", "Name", measure("Communication & Collaboration")),
                                      ("description", "Description", px(200))], 7, dots=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._picked())

        fields = tk.Frame(card, bg=SURFACE)
        fields.pack(fill=tk.X, pady=(px(10) - ring, 0))
        fields.columnconfigure(1, weight=1)
        app._label(fields, "Name", 0, top=0)
        self.name_var = tk.StringVar()
        self.name_entry = ttk.Entry(fields, textvariable=self.name_var, font=theme.body)
        self.name_entry.grid(row=0, column=1, sticky=tk.EW)
        self.name_var.trace_add("write", lambda *_: self._edited())
        frame = ttk.Frame(fields, style="Field.TFrame", padding=theme.field_padding)
        frame.grid(row=1, column=1, sticky=tk.EW, pady=(app.row_gap, 0))
        # Its label faces the first line of text, not the middle of the field
        app._label(fields, "Description", 1).grid(sticky=tk.NW, pady=(app.row_gap + theme.field_padding[1], 0))
        self.description = tk.Text(frame, height=3, width=1, wrap=tk.WORD, font=theme.body, bg=SURFACE, fg=INK,
                                   insertbackground=INK, relief=tk.FLAT, borderwidth=0, highlightthickness=0,
                                   selectbackground=SELECTED, selectforeground=INK, undo=True)
        self.description.pack(fill=tk.BOTH, expand=True)
        self.description.bind("<FocusIn>", lambda _e: frame.state(["focus"]))
        self.description.bind("<FocusOut>", lambda _e: frame.state(["!focus"]))
        self.description.bind("<<Modified>>", self._description_modified)
        self.description.bind("<Tab>", self._next_field)  # a Tab moves on, as in the other fields

        buttons = tk.Frame(card, bg=SURFACE)
        buttons.pack(fill=tk.X, pady=(px(10) - 2 * ring, 0))
        ttk.Button(buttons, text="New category", command=self.add).pack(side=tk.LEFT)
        self.remove_button = ttk.Button(buttons, text="Remove", command=self.remove)
        self.remove_button.pack(side=tk.LEFT, padx=(px(2), 0))
        for text, command in (("Reset to defaults", self.reset), ("Export…", self.export), ("Import…", self.import_)):
            ttk.Button(buttons, text=text, style="Quiet.TButton", command=command).pack(side=tk.RIGHT)
        self.note = tk.Label(card, bg=SURFACE, fg=MUTED, font=theme.small, anchor=tk.W, justify=tk.LEFT,
                             wraplength=px(520), text="Your own categories are matched on their descriptions alone (store labels only "
                                  "know the defaults), so describe each one in a few words, like the defaults.")
        self.note.bind("<Configure>", lambda e: self.note.config(wraplength=e.width))

    def _build_sources(self, card: ttk.Frame) -> None:
        px = self.app.px
        self._heading(card, "Sources", "Where apps are looked up (not used when the LLM gets the app name only).",
                      wrap=px(320))
        grid = tk.Frame(card, bg=SURFACE)
        grid.pack(fill=tk.X, pady=(0, self.app.theme.ring))  # the panel's padding counts on a focus ring
        chosen = self.app.settings["sources"] or list(SOURCES)
        self.source_vars: dict[str, tk.BooleanVar] = {}
        for number, (name, source) in enumerate(SOURCES.items()):
            var = self.source_vars[name] = tk.BooleanVar(value=name in chosen)
            ttk.Checkbutton(grid, text=source.label, variable=var).grid(
                row=number // 2, column=number % 2, sticky=tk.W, padx=(0, px(14)), pady=(0 if number < 2 else px(5), 0))

    def _build_lookups(self, card: ttk.Frame) -> None:
        app, theme, px, settings = self.app, self.app.theme, self.app.px, self.app.settings
        self._heading(card, "Lookups", "How long to keep results, and how hard to try.", wrap=px(320))
        grid = tk.Frame(card, bg=SURFACE)
        grid.pack(fill=tk.X)
        self.number_vars: dict[str, tk.StringVar] = {}
        rows = (("cache_days", "Remember results", "days"), ("timeout", "Wait per source", "seconds"),
                ("concurrency", "Apps at a time", ""))
        for row, (key, before, after) in enumerate(rows):
            var = self.number_vars[key] = tk.StringVar(value=f"{settings[key]:g}")
            space = 0 if row == 0 else app.row_gap
            tk.Label(grid, text=before, bg=SURFACE, fg=INK, font=theme.body).grid(
                row=row, column=0, sticky=tk.W, pady=(space, 0))
            ttk.Combobox(grid, textvariable=var, values=LIMITS[key][2], width=5, font=theme.body).grid(
                row=row, column=1, sticky=tk.W, padx=px(8) - theme.ring, pady=(space, 0))
            tk.Label(grid, text=after, bg=SURFACE, fg=INK, font=theme.body).grid(
                row=row, column=2, sticky=tk.W, pady=(space, 0))
        # Remembered results stay until they expire, or until this button
        ttk.Button(card, text="Forget remembered results", style="Small.TButton", command=self.clear_cache).pack(
            anchor=tk.W, pady=(px(10) - 2 * theme.ring, 0))

    def clear_cache(self) -> None:
        count = self.app.clear_cache()
        self._say(f"Forgot {count} remembered result{'' if count == 1 else 's'}.", MUTED)

    # -- the category list ---------------------------------------------------------

    def _fill_list(self, pick: int = 0) -> None:
        tree, theme = self.tree, self.app.theme
        tree.delete(*tree.get_children())
        self._shown = None
        hues = assign_hues(name for name, _ in self.categories)
        for name, description in self.categories:
            tree.insert("", tk.END, image=theme.hue_dot(hues[name]), values=(name, " ".join(description.split())))
        rows = tree.get_children()
        if rows:
            row = rows[min(pick, len(rows) - 1)]
            tree.selection_set(row)
            tree.see(row)
        self._picked()  # now, not when the selection event comes
        self._update_note()

    def _index(self) -> int | None:
        selection = self.tree.selection()
        return self.tree.index(selection[0]) if selection else None

    def _picked(self) -> None:
        index = self._index()
        if index is not None and index == self._shown:
            return  # a late event for the row already shown: keep what is being typed
        self._shown = index
        self._show_fields(None if index is None else self.categories[index])

    def _show_fields(self, category: tuple[str, str] | None) -> None:
        self._filling = True
        try:
            name, description = category or ("", "")
            self.name_var.set(name)
            self.description.config(state=tk.NORMAL)  # a disabled text ignores changes, even these
            self.description.delete("1.0", tk.END)
            self.description.insert("1.0", description)
            self.description.edit_modified(False)
            self.description.edit_reset()
            state = ["!disabled"] if category else ["disabled"]
            self.name_entry.state(state)
            self.remove_button.state(state)
            if not category:
                self.description.config(state=tk.DISABLED)
        finally:
            self._filling = False

    def _next_field(self, _event=None) -> str:
        self.description.tk_focusNext().focus_set()
        return "break"

    def _description_modified(self, _event=None) -> None:
        if self.description.edit_modified():
            self.description.edit_modified(False)  # so the next change fires again
            self._edited()

    def _edited(self) -> None:
        """Copy the fields to the picked category, and to its row."""
        index = self._index()
        if self._filling or index is None:
            return
        name, description = self.name_var.get(), self.description.get("1.0", "end-1c")
        self.categories[index] = (name, description)
        row = self.tree.selection()[0]
        self.tree.item(row, values=(name, " ".join(description.split())))
        self._update_note()

    def _update_note(self) -> None:
        names = [name.strip() for name, _ in self.categories]
        if set(names) == set(DEFAULT_CATEGORIES):
            self.note.pack_forget()
        elif not self.note.winfo_ismapped():
            self.note.pack(fill=tk.X, pady=(self.app.px(8), 0))

    def add(self) -> None:
        names = {name.strip().casefold() for name, _ in self.categories}
        name, number = "New category", 2
        while name.casefold() in names:
            name, number = f"New category {number}", number + 1
        self.categories.append((name, ""))
        self._fill_list(pick=len(self.categories) - 1)
        self.name_entry.focus_set()
        self.name_entry.select_range(0, tk.END)

    def remove(self) -> None:
        index = self._index()
        if index is not None:
            del self.categories[index]
            self._fill_list(pick=index)

    def reset(self) -> None:
        self.categories = list(DEFAULT_CATEGORIES.items())
        self._fill_list()
        self._say("")

    def import_(self) -> None:
        path = filedialog.askopenfilename(parent=self.window, title="Import categories",
                                          filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            categories = resolve_categories(json.loads(Path(path).read_text(encoding="utf-8-sig")))
        except (OSError, UnicodeDecodeError, ValueError, TypeError, AttributeError) as exc:
            self._say(f"Cannot import {Path(path).name}: {exc}")
            return
        self.categories = list(categories.items())
        self._fill_list()
        self._say(f"Imported {len(categories)} categories from {Path(path).name}.", MUTED)

    def export(self) -> None:
        categories, problem = self._checked_categories()
        if problem:
            self._say(problem)
            return
        path = filedialog.asksaveasfilename(parent=self.window, title="Export categories", defaultextension=".json",
                                            initialfile="categories.json",
                                            filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(categories, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError as exc:
            self._say(f"Could not save {Path(path).name}: {exc}")
            return
        self._say(f"Exported {len(categories)} categories to {Path(path).name}.", MUTED)

    # -- saving ------------------------------------------------------------------

    def _say(self, text: str, color: str = DANGER) -> None:
        self.message.config(text=text, fg=color)

    def _checked_categories(self) -> tuple[dict[str, str], str]:
        """The edited categories, and what is wrong with them ('' when nothing)."""
        categories: dict[str, str] = {}
        seen: set[str] = set()
        for name, description in self.categories:
            name = " ".join(name.split())
            if not name:
                return {}, "Every category needs a name."
            if name.casefold() == OTHERS.casefold():
                return {}, f"{OTHERS} is always there, for apps that fit no category: pick another name."
            if name.casefold() in seen:
                return {}, f"Two categories are called {name}."
            seen.add(name.casefold())
            categories[name] = " ".join(description.split()) or name
        if len(categories) < 2:
            return {}, "Keep at least two categories."
        return categories, ""

    def save(self) -> None:
        categories, problem = self._checked_categories()
        sources = [name for name, var in self.source_vars.items() if var.get()]
        if not problem and not sources:
            problem = "Pick at least one source."
        numbers = {}
        for key, var in self.number_vars.items():
            low, high, _choices = LIMITS[key]
            try:
                value = float(var.get().strip().replace(",", "."))
            except ValueError:
                value = -1
            if not low <= value <= high:
                problem = problem or f"{self._number_name(key)} must be between {low} and {high}."
            numbers[key] = int(value) if key == "concurrency" or value.is_integer() else value
        if problem:
            self._say(problem)
            return
        self.app.apply_settings(categories=categories, sources=sources, **numbers)
        self.window.destroy()

    @staticmethod
    def _number_name(key: str) -> str:
        return {"cache_days": "Days to remember results", "timeout": "Seconds to wait for a source",
                "concurrency": "Apps looked up at the same time"}[key]
