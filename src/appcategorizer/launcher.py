# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""One entry point for people: no arguments opens the window, arguments run in the terminal.

Used by ``python app.py`` (source checkout) and ``python -m appcategorizer``.
"""

import importlib.util
import platform
import sys
from pathlib import Path

# import name -> pip package name
REQUIRED = {
    "bs4": "beautifulsoup4", "httpx": "httpx", "numpy": "numpy", "platformdirs": "platformdirs",
    "dotenv": "python-dotenv", "rich": "rich", "safetensors": "safetensors",
    "tokenizers": "tokenizers",
}


def _missing(modules: dict[str, str]) -> list[str]:
    return [pip for module, pip in modules.items() if importlib.util.find_spec(module) is None]


def _install_hint(packages: list[str]) -> str:
    checkout = Path(__file__).resolve().parents[2] / "pyproject.toml"
    if checkout.exists():
        return (f"Install them from the project folder with:\n\n    python -m pip install -e \"{checkout.parent}\"\n\n"
                "or run without installing anything using uv:  uv run app.py")
    return f"Install them with:\n\n    python -m pip install {' '.join(packages)}"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    want_gui = not argv

    missing = _missing(REQUIRED)
    if missing:
        print(f"AppCategorizer needs a few Python packages that are not installed: {', '.join(missing)}.\n")
        print(_install_hint(missing))
        return 1

    if not want_gui:
        from .cli import main as cli_main

        return cli_main(argv)

    try:
        # An import, not find_spec: some Pythons (Homebrew, pyenv) ship the tkinter
        # package without the _tkinter extension it needs.
        import tkinter  # noqa: F401
    except ImportError:
        hint = {
            "Linux": "Install your distribution's Tk package, e.g. 'sudo apt install python3-tk' or 'sudo dnf install python3-tkinter'.",
            "Darwin": "Use the python.org installer, or 'brew install python-tk'.",
        }.get(platform.system(), "Reinstall Python with the 'tcl/tk and IDLE' option enabled.")
        print("The window needs tkinter, which is missing from this Python. " + hint)
        print("The terminal tool still works: python app.py --help")
        return 1

    from .gui import main as gui_main

    return gui_main()
