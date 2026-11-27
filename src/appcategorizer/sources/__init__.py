# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Metadata sources. All are plain HTTP (no browser)."""

from collections.abc import Iterable

from .base import Source
from .games import GogSource, ItchSource, SteamSource
from .knowledge import GithubSource, WikidataSource
from .linux import ArchSource, DebianSource, FedoraSource
from .stores import AppleSource, FlathubSource, MicrosoftStoreSource, SnapcraftSource

SOURCES: dict[str, type[Source]] = {
    cls.name: cls
    for cls in (
        FlathubSource, SnapcraftSource, AppleSource, MicrosoftStoreSource,
        DebianSource, FedoraSource, ArchSource,
        WikidataSource,
        SteamSource, GogSource, ItchSource,
        GithubSource,
    )
}


def build_sources(names: Iterable[str] | None = None) -> list[Source]:
    """Instantiate the named sources (all of them by default)."""
    if names is None:
        return [cls() for cls in SOURCES.values()]
    selected = []
    for name in names:
        key = name.strip().lower()
        if key not in SOURCES:
            raise ValueError(f"unknown source {name!r}; available: {', '.join(SOURCES)}")
        selected.append(SOURCES[key]())
    return selected


__all__ = ["SOURCES", "Source", "build_sources"]
