# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Point the README's relative links at GitHub, for the PyPI page.

PyPI shows README.md as the project page, where a relative link such as
``screenshots/gui-main.png`` leads nowhere. The release workflow runs this just
before building, so the published page shows the files of that release:

    python tools/pypi_readme.py behaveproject/AppCategorizer v0.2.0
"""

import re
import sys
from pathlib import Path

README = Path(__file__).resolve().parents[1] / "README.md"
# The target of a Markdown link or image, or of an HTML src or href, when it is a relative path
LINK = re.compile(r'(\]\(|src="|href=")(?!https?:|#|mailto:)([^)"\s]+)')
_IMAGES = (".png", ".svg", ".jpg", ".jpeg", ".gif")


def absolute_links(text: str, repository: str, ref: str) -> str:
    def replace(match: re.Match) -> str:
        start, path = match.groups()
        if path.lower().endswith(_IMAGES):
            return f"{start}https://raw.githubusercontent.com/{repository}/{ref}/{path}"
        return f"{start}https://github.com/{repository}/blob/{ref}/{path}"

    return LINK.sub(replace, text)


if __name__ == "__main__":
    repository, ref = sys.argv[1:3]
    README.write_text(absolute_links(README.read_text(encoding="utf-8"), repository, ref), encoding="utf-8")
