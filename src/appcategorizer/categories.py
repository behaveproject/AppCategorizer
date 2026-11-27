# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Category definitions.

The default set has seven categories plus the ``Others`` fallback. Callers can
pass their own ``{name: description}`` mapping instead; the description is what
the local model compares app metadata against and what the LLM prompt shows.
"""

from collections.abc import Iterable, Mapping
from enum import StrEnum


class Category(StrEnum):
    """The default categories. Members compare equal to their string values."""

    INTERNET_BROWSERS = "Internet Browsers"
    PRODUCTIVITY = "Productivity Tools"
    COMMUNICATION = "Communication & Collaboration"
    ENTERTAINMENT = "Out-of-browser Entertainment"
    UTILITIES = "Utilities & Maintenance"
    MEDIA_CREATION = "Media Creation"
    DEVELOPMENT = "Development & Programming"
    OTHERS = "Others"


OTHERS = Category.OTHERS.value

DEFAULT_CATEGORIES: dict[str, str] = {
    Category.INTERNET_BROWSERS: (
        "Web browser used to open and navigate websites on the internet, with tabs, "
        "bookmarks, an address bar, private browsing and extensions"
    ),
    Category.PRODUCTIVITY: (
        "Office and personal productivity software: word processor, spreadsheet, presentations, "
        "notes and knowledge base, to-do lists and task planning, calendar, PDF reader, "
        "reference manager, AI assistant"
    ),
    Category.COMMUNICATION: (
        "Software for talking with other people: chat and instant messaging, email client, "
        "voice and video calls, online meetings, team workspaces with channels, social network, IRC"
    ),
    Category.ENTERTAINMENT: (
        "Entertainment for leisure: video games, game launchers and stores, console emulators, "
        "music and podcast streaming, home media centers and media players to watch films, "
        "series and videos or listen to music"
    ),
    Category.UTILITIES: (
        "System tools to look after a computer: file manager, archiver and compression, disk cleanup "
        "and partitioning, backup and restore, antivirus and security, system monitor and optimizer, "
        "bootable USB creator, drivers, VPN, operating system"
    ),
    Category.MEDIA_CREATION: (
        "Creative software for making media: photo and image editing, drawing and painting, "
        "vector illustration and graphic design, 3D modelling and animation, video editing, "
        "audio recording and editing, music production in a digital audio workstation"
    ),
    Category.DEVELOPMENT: (
        "Tools for writing software: code editor, IDE, compiler and debugger, version control and Git, "
        "terminal emulator, database client, API testing client, SDKs and developer utilities"
    ),
}
DEFAULT_CATEGORIES = {str(name): text for name, text in DEFAULT_CATEGORIES.items()}


def resolve_categories(categories: Mapping[str, str] | Iterable[str] | None) -> dict[str, str]:
    """Validate a category set and return it as ``{name: description}``.

    Accepts ``None`` (the default set), a mapping of names to descriptions, or
    a plain list of names (each name is then its own description). ``Others``
    is always the fallback and is removed if supplied.
    """
    if categories is None:
        return dict(DEFAULT_CATEGORIES)

    if isinstance(categories, Mapping):
        items = [(str(k).strip(), str(v).strip()) for k, v in categories.items()]
    elif isinstance(categories, str):
        raise TypeError("categories must be a mapping or a list of names, not a single string")
    else:
        items = [(str(k).strip(), str(k).strip()) for k in categories]

    resolved = {name: text or name for name, text in items if name and name != OTHERS}
    if len(resolved) < 2:
        raise ValueError("at least two categories (besides 'Others') are required")
    return resolved


def is_default(categories: Mapping[str, str]) -> bool:
    """True for the default category names, in any order (store labels then apply)."""
    return set(categories) == set(DEFAULT_CATEGORIES)
