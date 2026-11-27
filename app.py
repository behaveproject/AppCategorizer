#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "beautifulsoup4>=4.12",
#     "httpx>=0.27",
#     "numpy>=1.26",
#     "platformdirs>=4.0",
#     "python-dotenv>=1.0",
#     "rich>=13.0",
#     "safetensors>=0.4",
#     "tokenizers>=0.19",
# ]
# ///
# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Run AppCategorizer straight from a copy of the repository.

    python app.py                 open the window
    python app.py GIMP Slack      categorize in the terminal
    python app.py --help          all terminal options

Needs the packages listed above (``python -m pip install -e .``), or run it
with ``uv run app.py`` to have them installed automatically.
"""

# This file must keep to Python 3.6 syntax, so that older Pythons reach the
# version check below instead of failing with a syntax error.
import sys

if sys.version_info < (3, 11):
    print("AppCategorizer needs Python 3.11 or newer, but this is Python %d.%d (%s)."
          % (sys.version_info[0], sys.version_info[1], sys.executable))
    sys.exit(1)

from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from appcategorizer.launcher import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
