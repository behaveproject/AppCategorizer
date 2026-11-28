# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Make the app's icon files from the mark the window draws (``gui_theme.paint_mark``).

    python tools/make_icons.py

writes into packaging/icons/:

    appcategorizer.svg        the mark as a vector image (Linux menus, the README)
    appcategorizer.ico        Windows: the programs, the installer and the shortcuts
    appcategorizer.icns       macOS: the app bundle, drawn on Apple's icon grid
    appcategorizer-<n>.png    Linux: the fixed sizes of the icon theme

and into packaging/windows/Assets/ the logos of the MSIX package (Microsoft
Store), one file per size, named so that Windows picks the right one for the
Start menu, the taskbar and the Store.

Run it again after changing the mark; tests/test_packaging.py checks that the
SVG still matches it. Needs only numpy, like the window.
"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from appcategorizer.gui_theme import (MARK_COLORS, MARK_DOT, MARK_LINE, MARK_LINE_COLOR, MARK_RADIUS,  # noqa: E402
                                      MARK_ROWS, SHADOW, Sketch, paint_mark)

OUT = ROOT / "packaging" / "icons"
MSIX_ASSETS = ROOT / "packaging" / "windows" / "Assets"
NAME = "appcategorizer"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
PNG_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
# The PNG entries of an .icns file, by type: the size of the picture in pixels
ICNS_TYPES = {b"ic11": 32, b"ic12": 64, b"ic07": 128, b"ic13": 256, b"ic08": 256, b"ic14": 512, b"ic09": 512,
              b"ic10": 1024}
# Apple's grid: on a 1024 canvas the icon is an 824 square, 100 from the edges, over a soft shadow
MAC_INSET, MAC_SHADOW_DROP, MAC_SHADOW_SPREAD, MAC_SHADOW_STRENGTH = 100 / 1024, 12 / 1024, 28 / 1024, 0.3
SVG_SIDE = 512
# MSIX logos, by name: (width, height) at 100% display scale. The tiles show the
# mark smaller, in their middle; the others are filled by it, like the .ico.
MSIX_LOGOS = {"StoreLogo": (50, 50), "Square44x44Logo": (44, 44), "Square150x150Logo": (150, 150),
              "Wide310x150Logo": (310, 150)}
MSIX_SCALES = (100, 200)
MSIX_TARGET_SIZES = (16, 24, 32, 48, 256)  # Square44x44Logo at exact sizes, for the taskbar and file lists
TILE_MARK = 0.55  # side of the mark on a tile, as a share of the tile's height


def full_png(size: int) -> bytes:
    """The mark filling the whole square, as the window shows it."""
    return paint_mark(Sketch(size, size), 0, 0, size).png()


def mac_png(size: int) -> bytes:
    sketch = Sketch(size, size)
    left, side = size * MAC_INSET, size * (1 - 2 * MAC_INSET)
    drop, radius = size * MAC_SHADOW_DROP, side * MARK_RADIUS
    sketch.paint(sketch.shadow(left, left + drop, left + side, left + drop + side, radius,
                               max(1.0, size * MAC_SHADOW_SPREAD), MAC_SHADOW_STRENGTH), SHADOW)
    return paint_mark(sketch, left, left, side).png()


def tile_png(width: int, height: int) -> bytes:
    side = height * TILE_MARK
    return paint_mark(Sketch(width, height), (width - side) / 2, (height - side) / 2, side).png()


def msix_assets() -> dict[str, bytes]:
    """The MSIX logos, named with the qualifiers (scale, target size) that resources.pri indexes."""
    assets = {}
    for name, (width, height) in MSIX_LOGOS.items():
        for scale in MSIX_SCALES:
            w, h = width * scale // 100, height * scale // 100
            assets[f"{name}.scale-{scale}.png"] = full_png(w) if name in ("StoreLogo", "Square44x44Logo") \
                else tile_png(w, h)
    for size in MSIX_TARGET_SIZES:
        # "unplated" is drawn as is on the taskbar, without a coloured plate behind it
        assets[f"Square44x44Logo.targetsize-{size}.png"] = full_png(size)
        assets[f"Square44x44Logo.targetsize-{size}_altform-unplated.png"] = full_png(size)
    return assets


def ico(pictures: dict[int, bytes]) -> bytes:
    """A Windows icon holding one PNG per size (read by Windows Vista and later)."""
    header = struct.pack("<3H", 0, 1, len(pictures))
    offset = len(header) + 16 * len(pictures)
    entries, data = b"", b""
    for size, png in sorted(pictures.items()):
        # width and height take one byte each, where 0 means 256
        entries += struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


def icns(pictures: dict[bytes, bytes]) -> bytes:
    """A macOS icon: a header, then each picture as type, length and PNG data."""
    body = b"".join(kind + struct.pack(">I", 8 + len(png)) + png for kind, png in pictures.items())
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def svg() -> str:
    def n(value: float) -> str:
        return f"{value * SVG_SIDE:.2f}".rstrip("0").rstrip(".")

    rows = []
    for y, dot, end in MARK_ROWS:
        rows.append(f'  <circle cx="{n(MARK_DOT[0])}" cy="{n(y)}" r="{n(MARK_DOT[1])}" fill="{dot}"/>')
        rows.append(f'  <line x1="{n(MARK_LINE[0])}" y1="{n(y)}" x2="{n(end)}" y2="{n(y)}" stroke="{MARK_LINE_COLOR}"'
                    f' stroke-width="{n(MARK_LINE[1])}" stroke-linecap="round"/>')
    side, radius = n(1), n(MARK_RADIUS)
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{side}" height="{side}" viewBox="0 0 {side} {side}">',
        "  <title>AppCategorizer</title>",
        '  <linearGradient id="violet" x1="0" y1="0" x2="1" y2="1">',
        f'    <stop offset="0" stop-color="{MARK_COLORS[1]}" stop-opacity="0"/>',
        f'    <stop offset="1" stop-color="{MARK_COLORS[1]}"/>',
        "  </linearGradient>",
        f'  <rect width="{side}" height="{side}" rx="{radius}" fill="{MARK_COLORS[0]}"/>',
        f'  <rect width="{side}" height="{side}" rx="{radius}" fill="url(#violet)"/>',
        *rows,
        "</svg>",
        "",
    ])


def main() -> int:
    written = {OUT / f"{NAME}.svg": svg().encode()}
    written[OUT / f"{NAME}.ico"] = ico({size: full_png(size) for size in ICO_SIZES})
    mac = {size: mac_png(size) for size in set(ICNS_TYPES.values())}
    written[OUT / f"{NAME}.icns"] = icns({kind: mac[size] for kind, size in ICNS_TYPES.items()})
    for size in PNG_SIZES:
        written[OUT / f"{NAME}-{size}.png"] = full_png(size)
    for name, data in msix_assets().items():
        written[MSIX_ASSETS / name] = data
    for path, data in written.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"{path.relative_to(ROOT).as_posix()}  {len(data) // 1024 or 1} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
