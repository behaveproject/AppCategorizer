# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""``python -m appcategorizer``: opens the window, or runs in the terminal when given arguments.

Works even when the installed ``appcategorizer`` command is not on PATH.
"""

import sys

from .launcher import main

if __name__ == "__main__":
    sys.exit(main())
