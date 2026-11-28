# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""How the desktop window looks: its colours, fonts and rounded shapes.

Tk only draws square corners, so the rounded panels, buttons, fields and tags
are small images painted here with numpy (already needed by the model) and
given to ttk as image elements, which stretch their middle and keep their
corners. Each image is painted over the colour it sits on, so its smoothed
edges, and the panels' soft shadows, blend in on every system.

The window is light and calm: white panels on a cool grey, and one indigo
accent for the main button, the ticks, the keyboard focus and the picked row.
The other colours belong to the categories, each with its own hue for its tag,
its confidence bar and its dot in the list.
"""

import base64
import itertools
import math
import struct
import tkinter as tk
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from tkinter import font, ttk

import numpy as np

from .categories import Category

# Neutrals
CANVAS = "#F3F4F8"  # window background
SURFACE = "#FFFFFF"  # panels, fields and lists
HAIRLINE = "#E4E7EE"  # panel edges and rules
LINE = "#D3D8E1"  # field and button outlines
LINE_HOVER = "#ABB3C1"
INK = "#141927"  # text
MUTED = "#5E6779"
FAINT = "#9099A8"
HOVER = "#F3F4F8"
PRESSED = "#E8EAF0"
TRACK = "#EBEDF2"  # the empty part of the confidence bar
DISABLED = "#F6F7F9"
DISABLED_STRONG = "#C6CBD5"
SHADOW = "#1B2440"  # under the panels, very faint

# The accent
ACCENT, ACCENT_HOVER, ACCENT_PRESSED = "#4F46E5", "#4338CA", "#3730A3"
ACCENT_RING = "#DCDDFC"  # the soft ring around the control that has the keyboard focus
SELECTED = "#ECEDFD"  # the picked row of a list, selected text

# States
DANGER, DANGER_HOVER, DANGER_PRESSED = "#D0313F", "#B42634", "#951E2A"
DANGER_TINT, DANGER_RING = "#FCEBED", "#F8D5D9"
DONE, DONE_TINT = "#17784A", "#E1F4EA"
WAIT, WAIT_TINT = "#A0600A", "#FCF0D7"
IDLE_TINT = "#E6E8EE"


@dataclass(frozen=True)
class Hue:
    strong: str  # dots and bars
    tint: str  # tag background
    deep: str  # text on the tint


HUES = {category.value: hue for category, hue in {
    Category.INTERNET_BROWSERS: Hue("#2E6FE8", "#E5EEFD", "#1D4FB0"),
    Category.PRODUCTIVITY: Hue("#E0900B", "#FDF1D8", "#8A4D04"),
    Category.COMMUNICATION: Hue("#8B4FE6", "#F1E9FD", "#5F2BAE"),
    Category.ENTERTAINMENT: Hue("#EE5A45", "#FDEAE6", "#AE3220"),
    Category.UTILITIES: Hue("#0F9A8E", "#DDF4F1", "#0B675F"),
    Category.MEDIA_CREATION: Hue("#DB3A8C", "#FCE7F2", "#9C1F5F"),
    Category.DEVELOPMENT: Hue("#2E9E4F", "#E1F4E6", "#1D6B35"),
    Category.OTHERS: Hue("#97A0AF", "#EEF0F4", "#4A5466"),
}.items()}
OTHERS_HUE = HUES[Category.OTHERS.value]
# For the user's own categories, after the default hues their names left free
EXTRA_HUES = [
    Hue("#0B93C1", "#DDF1F8", "#08627F"),  # cyan
    Hue("#7C9A12", "#EEF4D6", "#516610"),  # olive
    Hue("#B0703C", "#F7EBE0", "#74461F"),  # brown
    Hue("#B34BA6", "#F8E7F5", "#7D2C73"),  # plum
    Hue("#5A6FD6", "#E9ECFB", "#3A4AA3"),  # periwinkle
    Hue("#4E7397", "#E6EDF4", "#33516E"),  # slate blue
]
ERROR = Hue(DANGER, DANGER_TINT, "#A2222F")
STATUS = {  # kind -> (background, text, dot)
    "idle": (IDLE_TINT, MUTED, FAINT),
    "wait": (WAIT_TINT, WAIT, WAIT),
    "done": (DONE_TINT, DONE, DONE),
    "error": (DANGER_TINT, DANGER, DANGER),
}


def assign_hues(categories: Iterable[str]) -> dict[str, Hue]:
    """A colour for each category: its own for a default name, else one no other category uses."""
    names = list(categories)
    taken = {HUES[name] for name in names if name in HUES}
    free = [hue for hue in HUES.values() if hue not in taken and hue != OTHERS_HUE] + EXTRA_HUES
    spare = itertools.cycle(free)  # more categories than colours: they repeat
    hues = {name: HUES[name] if name in HUES else next(spare) for name in names}
    hues[Category.OTHERS.value] = OTHERS_HUE
    return hues


def _rgb(color: str) -> np.ndarray:
    return np.array([int(color[i : i + 2], 16) for i in (1, 3, 5)], dtype=float)


class Sketch:
    """A small RGBA picture built from anti-aliased shapes (coverage 0..1 per pixel)."""

    def __init__(self, width: int, height: int, background: str | None = None):
        self.y, self.x = np.mgrid[0:height, 0:width] + 0.5  # pixel centres
        self.color = np.zeros((height, width, 3))
        self.alpha = np.zeros((height, width))
        if background:
            self.color[:] = _rgb(background)
            self.alpha[:] = 1.0

    def paint(self, coverage: np.ndarray, color: str) -> "Sketch":
        alpha = coverage + self.alpha * (1 - coverage)
        mixed = _rgb(color) * coverage[..., None] + self.color * (self.alpha * (1 - coverage))[..., None]
        self.color = mixed / np.maximum(alpha, 1e-9)[..., None]
        self.alpha = alpha
        return self

    def distance(self, left: float, top: float, right: float, bottom: float, radius: float) -> np.ndarray:
        """Distance from each pixel centre to a rounded box (negative inside)."""
        radius = max(0.0, min(radius, (right - left) / 2, (bottom - top) / 2))
        qx = np.abs(self.x - (left + right) / 2) - ((right - left) / 2 - radius)
        qy = np.abs(self.y - (top + bottom) / 2) - ((bottom - top) / 2 - radius)
        return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - radius

    def box(self, left: float, top: float, right: float, bottom: float, radius: float) -> np.ndarray:
        return np.clip(0.5 - self.distance(left, top, right, bottom, radius), 0, 1)

    def shadow(self, left: float, top: float, right: float, bottom: float, radius: float, spread: float,
               strength: float) -> np.ndarray:
        """The soft shadow of a rounded box, fading out over ``spread`` pixels."""
        fade = np.clip(1 - self.distance(left, top, right, bottom, radius) / spread, 0, 1)
        return strength * fade**2

    def dot(self, x: float, y: float, radius: float) -> np.ndarray:
        return np.clip(0.5 - (np.hypot(self.x - x, self.y - y) - radius), 0, 1)

    def stroke(self, points: list[tuple[float, float]], width: float) -> np.ndarray:
        """A line through ``points`` with round ends."""
        distance = np.full(self.x.shape, np.inf)
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            dx, dy = x1 - x0, y1 - y0
            t = np.clip(((self.x - x0) * dx + (self.y - y0) * dy) / (dx * dx + dy * dy), 0, 1)
            distance = np.minimum(distance, np.hypot(self.x - x0 - t * dx, self.y - y0 - t * dy))
        return np.clip(width / 2 + 0.5 - distance, 0, 1)

    def widened(self, width: int, height: int) -> "Sketch":
        """A copy ``width`` × ``height`` big, its middle row and column repeated (cheaper than painting it)."""
        h, w = self.alpha.shape
        columns = np.r_[0 : w // 2, np.full(width - w + 1, w // 2), w // 2 + 1 : w]
        rows = np.r_[0 : h // 2, np.full(height - h + 1, h // 2), h // 2 + 1 : h]
        copy = Sketch(0, 0)
        copy.color, copy.alpha = self.color[rows][:, columns], self.alpha[rows][:, columns]
        return copy

    def png(self) -> bytes:
        rgba = np.dstack([self.color, self.alpha[..., None] * 255]).round().clip(0, 255).astype(np.uint8)
        height, width = rgba.shape[:2]
        rows = np.zeros((height, width * 4 + 1), dtype=np.uint8)  # each row starts with filter 0
        rows[:, 1:] = rgba.reshape(height, -1)

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        header = struct.pack(">2I5B", width, height, 8, 6, 0, 0, 0)  # 8-bit RGBA
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                + chunk(b"IDAT", zlib.compress(rows.tobytes(), 1)) + chunk(b"IEND", b""))


Layers = list[tuple[float, str]]  # (inset, colour) boxes painted in order: an outline, then the fill

# ttk fills a widget by repeating the middle of its image, one draw per copy
# (about 50 µs each), so the middle must be large: a 1-pixel middle means a
# draw per pixel, and a window that lags. Fields, buttons and tags are wide and
# short, so their middle is too. Elements get their own small minimum size.
TILE = 256  # length of a repeated middle
FLAT_TILE = 16  # height of the middle of short elements


class Theme:
    """The fonts, images and ttk styles of one window and its dialogs."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)  # 1.5 on a 150% Windows display
        self.line = max(1, round(self.scale * 0.75))
        # Buttons and fields keep this much room around them for the focus ring,
        # and panels for their shadow; the layout counts it in its spacing.
        self.ring = self.px(3)
        self.card_margin = self.px(4)
        self._images: list[tk.PhotoImage] = []  # Tk forgets an image once Python drops it
        self._hues = assign_hues(HUES)
        self._dots_by_hue: dict[Hue, tk.PhotoImage] = {}  # made on first use
        self._fonts()
        self.style = ttk.Style(root)
        self.style.theme_use("clam")  # the built-in theme that takes custom colours on every system
        self._buttons()
        self._fields()
        self._checkbutton()
        self._lists()
        self._panel()
        self._tags()
        self.logo = self._mark(self.px(26), CANVAS)
        self.icons = [self._mark(size) for size in (64, 32, 16)]

    def px(self, value: float) -> int:
        """``value`` pixels of a 100% display, on this one."""
        return round(value * self.scale)

    # -- per category ------------------------------------------------------------

    def tag(self, category: str | None, error: bool = False) -> tuple[str, tk.PhotoImage | str]:
        """Style and dot image of the category tag; plain text when there is no category."""
        if category is None and not error:
            return "Tag.TLabel", ""
        tag, _bar = self._category_look(ERROR if error else self.hue(category))
        return tag

    def bar(self, category: str | None) -> str:
        """Style of the confidence bar for ``category``."""
        _tag, bar = self._category_look(self.hue(category))
        return bar

    def dot(self, category: str | None, error: bool = False) -> tk.PhotoImage:
        """The dot before a row of the results list."""
        return self.hue_dot(ERROR if error else self.hue(category))

    def use_categories(self, categories: Iterable[str]) -> None:
        """Colour these categories from now on (see ``assign_hues``)."""
        self._hues = assign_hues(categories)

    def hue(self, category: str | None) -> Hue:
        return self._hues.get(category or "") or HUES.get(category or "", OTHERS_HUE)

    def hue_dot(self, hue: Hue) -> tk.PhotoImage:
        if hue not in self._dots_by_hue:
            self._dots_by_hue[hue] = self._dot_image(hue.strong, None, self.px(8))
        return self._dots_by_hue[hue]

    def status(self, kind: str) -> tuple[str, tk.PhotoImage]:
        """Style and dot of the status in the header: idle, wait, done or error."""
        return f"Status{kind.title()}.TLabel", self._status_dots[kind]

    # -- building blocks ---------------------------------------------------------

    def _fonts(self) -> None:
        families = set(font.families(self.root))

        def first(*names: str) -> str | None:
            return next((name for name in names if name in families), None)

        text = first("Segoe UI Variable Text", "Segoe UI") or font.nametofont("TkDefaultFont").actual("family")
        semibold = first("Segoe UI Variable Text Semibold", "Segoe UI Semibold")
        display = first("Segoe UI Variable Display Semib", "Segoe UI Semibold")  # Windows cuts names at 31 letters

        # Sizes in pixels of a 100% display (negative: Tk reads them as pixels)
        def regular(size: float, *extra: str) -> tuple:
            return (text, -self.px(size), *extra)

        def strong(size: float, family: str | None = semibold) -> tuple:
            return (family, -self.px(size)) if family else (text, -self.px(size), "bold")

        self.body = regular(14)
        self.small = regular(12.5)
        self.strong = strong(14)
        self.small_strong = strong(12.5)
        self.button = strong(14)
        self.number = strong(15)
        self.title = strong(18, display)
        self.hero = strong(16, display)
        self.link = regular(14, "underline")
        self.small_link = regular(12.5, "underline")

    def _photo(self, sketch: Sketch) -> tk.PhotoImage:
        data = base64.b64encode(sketch.png()).decode("ascii")
        image = tk.PhotoImage(master=self.root, format="png", data=data)
        self._images.append(image)
        return image

    def _surface(self, name: str, radius: int, on: str, looks: list[tuple[tuple[str, ...], Layers]],
                 tile_height: int = FLAT_TILE, padding: int = 0) -> None:
        """A stretchable rounded element; ``looks`` pairs ttk states with layers, the default look last.

        ``padding`` keeps the element's content off its edge (its focus ring and outline).
        """
        border = radius + 1
        width, height = 2 * border + TILE, 2 * border + tile_height  # corners, and a middle repeated to fill
        size = 2 * border + 1  # painted this small, then widened

        def image(layers: Layers) -> tk.PhotoImage:
            sketch = Sketch(size, size, on)
            for inset, color in layers:
                sketch.paint(sketch.box(inset, inset, size - inset, size - inset, radius - inset), color)
            return self._photo(sketch.widened(width, height))

        images = [(states, image(layers)) for states, layers in looks]
        *specs, (_, default) = images
        self.style.element_create(name, "image", default, *[(*states, image) for states, image in specs],
                                  border=border, width=2 * border + 1, height=2 * border + 1, padding=padding,
                                  sticky="nswe")

    def _dot_image(self, color: str, on: str | None, size: int, gap: int = 0) -> tk.PhotoImage:
        sketch = Sketch(size + gap, size, on)
        return self._photo(sketch.paint(sketch.dot(size / 2, size / 2, size / 2 - 0.5), color))

    # -- widgets -----------------------------------------------------------------

    def _buttons(self) -> None:
        px, line, ring, style = self.px, self.line, self.ring, self.style
        radius = px(7) + ring  # the ring sits outside the button's own corners

        def surface(name: str, on: str, looks: list[tuple[tuple[str, ...], Layers]]) -> None:
            self._surface(name, radius, on, looks, padding=ring)

        # Painted on the panels, and on the window background ("Canvas": a dialog's Cancel and Save)
        for prefix, on in (("", SURFACE), ("Canvas", CANVAS)):
            surface(f"{prefix}Secondary.surface", on, [
                (("disabled",), [(ring, HAIRLINE), (ring + line, DISABLED)]),
                (("pressed",), [(ring, LINE_HOVER), (ring + line, PRESSED)]),
                (("active",), [(ring, LINE_HOVER), (ring + line, HOVER)]),
                (("focus",), [(0, ACCENT_RING), (ring, ACCENT), (ring + line, SURFACE)]),
                ((), [(ring, LINE), (ring + line, SURFACE)]),
            ])
            surface(f"{prefix}Primary.surface", on, [
                (("disabled",), [(ring, DISABLED_STRONG)]),
                (("pressed",), [(ring, ACCENT_PRESSED)]),
                (("active",), [(ring, ACCENT_HOVER)]),
                (("focus",), [(0, ACCENT_RING), (ring, ACCENT)]),
                ((), [(ring, ACCENT)]),
            ])
        surface("Danger.surface", SURFACE, [
            (("disabled",), [(ring, DISABLED_STRONG)]),
            (("pressed",), [(ring, DANGER_PRESSED)]),
            (("active",), [(ring, DANGER_HOVER)]),
            (("focus",), [(0, DANGER_RING), (ring, DANGER)]),
            ((), [(ring, DANGER)]),
        ])
        surface("Quiet.surface", SURFACE, [
            (("pressed",), [(ring, PRESSED)]),
            (("active",), [(ring, HOVER)]),
            (("focus",), [(0, ACCENT_RING), (ring, SURFACE)]),
            ((), [(0, SURFACE)]),
        ])
        # A quiet button on the window background (the header)
        surface("Toolbar.surface", CANVAS, [
            (("pressed",), [(ring, "#E2E5EC")]),
            (("active",), [(ring, "#E9EBF0")]),
            (("focus",), [(0, ACCENT_RING), (ring, CANVAS)]),
            ((), [(0, CANVAS)]),
        ])
        for style_name, surface_name in (("TButton", "Secondary"), ("Quiet.TButton", "Quiet"),
                                         ("Primary.TButton", "Primary"), ("Danger.TButton", "Danger"),
                                         ("Toolbar.TButton", "Toolbar"), ("Canvas.TButton", "CanvasSecondary"),
                                         ("Canvas.Primary.TButton", "CanvasPrimary")):
            style.layout(style_name, [(f"{surface_name}.surface", {"sticky": "nswe", "children": [
                ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        # Every button is as tall as a field: same text, same padding
        tall = px(5) + line
        style.configure("TButton", background=SURFACE, foreground=INK, font=self.body,
                        padding=(px(12), tall), anchor=tk.CENTER)
        style.map("TButton", foreground=[("disabled", FAINT)])
        style.configure("Canvas.TButton", background=CANVAS)
        style.configure("Quiet.TButton", foreground=MUTED, padding=(px(9), tall))
        style.map("Quiet.TButton", foreground=[("disabled", FAINT), ("active", INK)])
        style.configure("Toolbar.TButton", background=CANVAS, foreground=MUTED, padding=(px(9), px(4)))
        style.map("Toolbar.TButton", foreground=[("active", INK)])
        self.gear = self._gear(px(15), CANVAS)
        for name in ("Primary.TButton", "Danger.TButton"):
            style.configure(name, foreground=SURFACE, font=self.button, padding=(px(18), tall))
            style.map(name, foreground=[("disabled", SURFACE)])
        for name in ("Small.Primary.TButton", "Canvas.Primary.TButton"):  # the main button of a dialog
            style.configure(name, padding=(px(16), tall))
        # Small buttons, for actions on a panel (Save CSV…, Clear)
        for name in ("Small.TButton", "Small.Quiet.TButton"):
            style.configure(name, font=self.small, padding=(px(9), px(2)))

    def _fields(self) -> None:
        px, line, ring, style = self.px, self.line, self.ring, self.style
        self._surface("Field.field", px(7) + ring, SURFACE, [
            (("disabled",), [(ring, HAIRLINE), (ring + line, DISABLED)]),
            (("focus",), [(0, ACCENT_RING), (ring, ACCENT), (ring + line, SURFACE)]),
            (("hover",), [(ring, LINE_HOVER), (ring + line, SURFACE)]),
            ((), [(ring, LINE), (ring + line, SURFACE)]),
        ], padding=ring + line)
        # A multi-line text (which Tk cannot round) sits in a frame drawn like a
        # field; a frame does not use its element's padding, so it gets this one.
        self.field_padding = (ring + line + px(9), ring + line + px(5))
        width, height, half = px(28), px(16), px(4)
        x, y = width - px(14), height / 2

        def chevron(on: str, color: str) -> tk.PhotoImage:
            sketch = Sketch(width, height, on)
            points = [(x - half, y - half / 2), (x, y + half / 2), (x + half, y - half / 2)]
            return self._photo(sketch.paint(sketch.stroke(points, 1.6 * self.scale), color))

        style.element_create("Field.chevron", "image", chevron(SURFACE, MUTED), ("disabled", chevron(DISABLED, FAINT)),
                             sticky="", padding=0)
        style.layout("Field.TFrame", [("Field.field", {"sticky": "nswe"})])
        style.configure("Field.TFrame", background=SURFACE)
        style.layout("TEntry", [("Field.field", {"sticky": "nswe", "children": [
            ("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
        style.layout("TCombobox", [("Field.field", {"sticky": "nswe", "children": [
            ("Field.chevron", {"side": "right", "sticky": ""}),
            ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [
                ("Combobox.textarea", {"sticky": "nswe"})]})]})])
        common = dict(background=SURFACE, fieldbackground=SURFACE, foreground=INK, insertcolor=INK,
                      insertwidth=max(1, px(1.5)), selectbackground=SELECTED, selectforeground=INK,
                      placeholderforeground=FAINT)
        style.configure("TEntry", padding=(px(9), px(5)), **common)
        style.configure("TCombobox", padding=(px(9), px(5), 0, px(5)), **common)
        for name in ("TEntry", "TCombobox"):
            style.map(name, foreground=[("disabled", FAINT)])
        style.map("TCombobox", selectbackground=[("readonly", SURFACE)], selectforeground=[("readonly", INK)])
        # The open list of a combobox is a classic Tk listbox
        style.configure("ComboboxPopdownFrame", background=SURFACE, bordercolor=LINE, lightcolor=SURFACE,
                        darkcolor=SURFACE, relief="solid", borderwidth=1)
        for option, value in (("font", self.body), ("background", SURFACE), ("foreground", INK),
                              ("selectBackground", SELECTED), ("selectForeground", INK), ("borderWidth", 0),
                              ("highlightThickness", 0), ("relief", "flat"), ("activeStyle", "none")):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

    def _checkbutton(self) -> None:
        px, style = self.px, self.style
        size, gap, radius, edge = px(17), px(8), px(5), 1.25 * self.scale
        tick_points = [(0.27 * size, 0.53 * size), (0.43 * size, 0.69 * size), (0.74 * size, 0.35 * size)]

        def box(layers: Layers, tick: str | None = None) -> tk.PhotoImage:
            sketch = Sketch(size + gap, size, SURFACE)  # the gap separates it from its text
            for inset, color in layers:
                sketch.paint(sketch.box(inset, inset, size - inset, size - inset, radius - inset), color)
            if tick:
                sketch.paint(sketch.stroke(tick_points, 0.12 * size), tick)
            return self._photo(sketch)

        style.element_create(
            "Check.indicator", "image", box([(0, LINE), (edge, SURFACE)]),
            ("disabled", "selected", box([(0, DISABLED_STRONG)], SURFACE)),
            ("disabled", box([(0, HAIRLINE), (edge, DISABLED)])),
            ("selected", "active", box([(0, ACCENT_HOVER)], SURFACE)),
            ("selected", box([(0, ACCENT)], SURFACE)),
            ("active", box([(0, LINE_HOVER), (edge, SURFACE)])),
            ("focus", box([(0, ACCENT), (edge, SURFACE)])),
            sticky="", padding=0)
        style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Check.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
        style.configure("TCheckbutton", background=SURFACE, foreground=INK, font=self.body, padding=0)
        style.map("TCheckbutton", background=[("active", SURFACE)], foreground=[("disabled", FAINT)])

    def _lists(self) -> None:
        px, line, style = self.px, self.line, self.style
        self.row_height = font.Font(root=self.root, font=self.body).metrics("linespace") + px(9)
        style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=INK, bordercolor=SURFACE,
                        lightcolor=SURFACE, darkcolor=SURFACE, borderwidth=0, rowheight=self.row_height,
                        font=self.body)
        style.map("Treeview", background=[("selected", SELECTED)], foreground=[("selected", INK)])
        # Headings: quiet text over a hairline, no boxes
        cell = Sketch(TILE, FLAT_TILE + line, SURFACE)
        cell.paint(cell.box(0, FLAT_TILE, TILE, FLAT_TILE + line, 0), HAIRLINE)
        style.element_create("Heading.cell", "image", self._photo(cell), border=(1, 1, 1, line + 1),
                             width=3, height=line + 3, padding=0, sticky="nswe")
        style.layout("Treeview.Heading", [("Heading.cell", {"sticky": "nswe", "children": [
            ("Treeheading.padding", {"sticky": "nswe", "children": [
                ("Treeheading.image", {"side": "right", "sticky": ""}),
                ("Treeheading.text", {"sticky": "we"})]})]})])
        style.configure("Treeview.Heading", background=SURFACE, foreground=MUTED, font=self.small,
                        padding=(px(6), px(1), px(6), px(6)))
        style.map("Treeview.Heading", background=[("active", SURFACE)])
        # Rows: no tree lines or expand arrows, just the category dot
        style.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.image", {"side": "left", "sticky": ""}),
            ("Treeitem.text", {"sticky": "nswe"})]})])

        # A slim scroll bar: a rounded thumb, no arrows
        width, margin = px(10), px(2.5)
        radius = (width - 2 * margin) / 2
        cap = math.ceil(radius) + 1
        height = 2 * cap + TILE

        def thumb(color: str) -> tk.PhotoImage:
            sketch = Sketch(width, height, SURFACE)
            return self._photo(sketch.paint(sketch.box(margin, 0, width - margin, height, radius), color))

        style.element_create("Slim.thumb", "image", thumb("#CDD2DB"), ("pressed", thumb(FAINT)),
                             ("active", thumb("#B3BAC6")), border=(0, cap, 0, cap), height=2 * cap + 1,
                             padding=0, sticky="nswe")
        style.element_create("Slim.trough", "image", self._photo(Sketch(width, TILE, SURFACE)), border=(0, 1, 0, 1),
                             height=3, padding=0, sticky="ns")
        style.layout("Slim.Vertical.TScrollbar", [("Slim.trough", {"sticky": "ns", "children": [
            ("Slim.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("Slim.Vertical.TScrollbar", background=SURFACE, troughcolor=SURFACE)

    def _panel(self) -> None:
        """A white panel with a hairline edge and a soft shadow, in ``card_margin`` of room."""
        px, line, margin = self.px, self.line, self.card_margin
        radius, drop = px(12), max(1, px(1.5))  # the shadow falls a little lower than the panel
        border = margin + radius + 1
        size = 2 * border + 1
        far = size - margin
        sketch = Sketch(size, size, CANVAS)
        sketch.paint(sketch.shadow(margin, margin + drop, far, far + drop, radius, margin - drop + 1, 0.09), SHADOW)
        sketch.paint(sketch.box(margin, margin, far, far, radius), HAIRLINE)
        sketch.paint(sketch.box(margin + line, margin + line, far - line, far - line, radius - line), SURFACE)
        image = self._photo(sketch.widened(2 * border + TILE, 2 * border + TILE))
        self.style.element_create("Panel.surface", "image", image, border=border, width=size, height=size,
                                  padding=0, sticky="nswe")
        self.style.layout("Panel.TFrame", [("Panel.surface", {"sticky": "nswe"})])
        self.style.configure("Panel.TFrame", background=SURFACE)

    def _tags(self) -> None:
        px, style = self.px, self.style
        self._looks: dict[Hue, tuple[tuple[str, tk.PhotoImage], str]] = {}  # made on first use, see _category_look
        self._bar_trough = self._bar_image(TRACK, SURFACE)
        style.element_create("Bar.trough", "image", self._bar_trough, border=(self._bar_cap, 0, self._bar_cap, 0),
                             width=2 * self._bar_cap + 1, padding=0, sticky="nswe")
        # The category is a pill; with no category yet, the same place holds plain faint text, on an
        # invisible pill: a different height would resize, and so redraw, the whole window.
        self._tag_padding = (px(11), px(3), px(14), px(4))
        height = font.Font(root=self.root, font=self.hero).metrics("linespace") + px(3) + px(4)
        self._tag_radius = height // 2 - 1
        self._surface("Tag.surface", self._tag_radius, SURFACE, [((), [(0, SURFACE)])])
        style.layout("Tag.TLabel", [("Tag.surface", {"sticky": "nswe", "children": [
            ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})]})])
        style.configure("Tag.TLabel", background=SURFACE, foreground=FAINT, font=self.hero,
                        padding=(0, px(3), 0, px(4)))

        # The status in the header, a small pill on the window background
        height = font.Font(root=self.root, font=self.small_strong).metrics("linespace") + 2 * px(3)
        self._status_dots: dict[str, tk.PhotoImage] = {}
        for kind, (background, text, dot) in STATUS.items():
            name = f"Status{kind.title()}"
            self._surface(f"{name}.surface", height // 2 - 1, CANVAS, [((), [(0, background)])])
            style.layout(f"{name}.TLabel", [(f"{name}.surface", {"sticky": "nswe", "children": [
                ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})]})])
            style.configure(f"{name}.TLabel", background=background, foreground=text, font=self.small_strong,
                            padding=(px(9), px(3), px(11), px(3)))
            self._status_dots[kind] = self._dot_image(dot, background, px(7), px(6))

    def _bar_image(self, color: str, on: str | None) -> tk.PhotoImage:
        thickness = self.px(6)
        self._bar_cap = cap = math.ceil(thickness / 2)
        sketch = Sketch(2 * cap + 1, thickness, on)
        sketch.paint(sketch.box(0, 0, 2 * cap + 1, thickness, thickness / 2), color)
        return self._photo(sketch.widened(2 * cap + TILE, thickness))

    def _category_look(self, hue: Hue) -> tuple[tuple[str, tk.PhotoImage], str]:
        """The tag style and dot, and the bar style, of one category colour, made the first time it is shown."""
        if hue not in self._looks:
            px, style, number = self.px, self.style, len(self._looks)
            tag = f"Tag{number}"
            self._surface(f"{tag}.surface", self._tag_radius, SURFACE, [((), [(0, hue.tint)])])
            style.layout(f"{tag}.TLabel", [(f"{tag}.surface", {"sticky": "nswe", "children": [
                ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})]})])
            style.configure(f"{tag}.TLabel", background=hue.tint, foreground=hue.deep, font=self.hero,
                            padding=self._tag_padding)
            bar = f"Bar{number}.Horizontal.TProgressbar"
            cap = self._bar_cap  # its ends see-through, drawn over the trough
            style.element_create(f"Bar{number}.pbar", "image", self._bar_image(hue.strong, None),
                                 border=(cap, 0, cap, 0), width=2 * cap + 1, padding=0, sticky="nswe")
            style.layout(bar, [("Bar.trough", {"sticky": "nswe", "children": [
                (f"Bar{number}.pbar", {"side": "left", "sticky": "ns"})]})])
            style.configure(bar, background=SURFACE, troughcolor=SURFACE)
            self._looks[hue] = ((f"{tag}.TLabel", self._dot_image(hue.strong, hue.tint, px(9), px(8))), bar)
        return self._looks[hue]

    def _gear(self, size: int, on: str) -> tk.PhotoImage:
        """A small gear, for the Settings button."""
        gap = self.px(6)
        sketch = Sketch(size + gap, size, on)
        x, y = sketch.x - size / 2, sketch.y - size / 2
        angle, distance = np.arctan2(y, x), np.hypot(x, y)
        teeth = np.clip((np.cos(8 * angle) - 0.1) * 3, 0, 1)  # eight flat-topped teeth
        outline = size * 0.36 + size * 0.12 * teeth
        body = np.clip(0.5 - (distance - outline), 0, 1) * (1 - np.clip(0.5 - (distance - size * 0.16), 0, 1))
        return self._photo(sketch.paint(body, MUTED))

    def _mark(self, size: int, on: str | None = None) -> tk.PhotoImage:
        return self._photo(paint_mark(Sketch(size, size, on), 0, 0, size))


# The app's mark: a short list whose rows carry category dots, like the results
# list. Lengths are fractions of its side. The window paints it with paint_mark;
# tools/make_icons.py turns the same numbers into the icon files of the installers.
MARK_RADIUS = 0.28
MARK_COLORS = (ACCENT, "#9B5CF6")  # indigo at the top left, fading to violet at the lower right
MARK_ROWS = ((0.31, "#A9C8FF", 0.75), (0.5, "#FFB8DA", 0.62), (0.69, "#A6EBBB", 0.69))  # (y, dot colour, line end)
MARK_DOT = (0.31, 0.08)  # x and radius of the dots
MARK_LINE = (0.46, 0.075)  # where the white lines start, and their width
MARK_LINE_COLOR = SURFACE


def paint_mark(sketch: Sketch, left: float, top: float, side: float) -> Sketch:
    """Paint the app's mark into the square at ``left``, ``top`` whose sides are ``side`` long."""
    shape = sketch.box(left, top, left + side, top + side, side * MARK_RADIUS)
    sketch.paint(shape, MARK_COLORS[0])
    sketch.paint(shape * np.clip((sketch.x - left + sketch.y - top) / (2 * side), 0, 1), MARK_COLORS[1])
    for y, dot, end in MARK_ROWS:
        y = top + side * y
        sketch.paint(sketch.dot(left + side * MARK_DOT[0], y, side * MARK_DOT[1]), dot)
        line = [(left + side * MARK_LINE[0], y), (left + side * end, y)]
        sketch.paint(sketch.stroke(line, side * MARK_LINE[1]), MARK_LINE_COLOR)
    return sketch


def match_title_bar(window: tk.Misc) -> None:
    """On Windows 11, colour the title bar like the window, so the two read as one."""
    try:
        import ctypes

        hwnd = int(window.winfo_toplevel().wm_frame(), 16)
        for attribute, color in ((35, CANVAS), (36, INK)):  # DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR
            value = ctypes.c_int(int(color[5:7] + color[3:5] + color[1:3], 16))  # COLORREF is 0x00BBGGRR
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError, ValueError, tk.TclError):  # other systems, older Windows
        pass
