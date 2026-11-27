# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Classify applications into broad software categories.

>>> from appcategorizer import categorize
>>> categorize("GIMP").category
'Media Creation'
"""

import importlib
import logging
from typing import TYPE_CHECKING

from ._version import __version__

if TYPE_CHECKING:
    from .api import MODES, Categorizer, categorize, categorize_many
    from .categories import DEFAULT_CATEGORIES, OTHERS, Category
    from .llm import PROVIDERS, LLMConfigError, LLMError, LLMRequestError
    from .results import Evidence, Result, Vote
    from .sources import SOURCES

logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "Categorizer",
    "Category",
    "DEFAULT_CATEGORIES",
    "Evidence",
    "LLMConfigError",
    "LLMError",
    "LLMRequestError",
    "MODES",
    "OTHERS",
    "PROVIDERS",
    "Result",
    "SOURCES",
    "Vote",
    "__version__",
    "categorize",
    "categorize_many",
]

# Public name -> the submodule that defines it. Each is imported on first use
# (PEP 562), so ``import appcategorizer`` needs none of the third-party
# packages: the launcher can then explain which ones are missing.
_LAZY = {
    "MODES": "api", "Categorizer": "api", "categorize": "api", "categorize_many": "api",
    "DEFAULT_CATEGORIES": "categories", "OTHERS": "categories", "Category": "categories",
    "PROVIDERS": "llm", "LLMConfigError": "llm", "LLMError": "llm", "LLMRequestError": "llm",
    "Evidence": "results", "Result": "results", "Vote": "results",
    "SOURCES": "sources",
}


def __getattr__(name: str):
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f".{module}", __name__), name)
    globals()[name] = value  # later lookups no longer come here
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
