# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Linux package repositories: Debian, Fedora, Arch (+ AUR).

They often carry the same upstream description, so they form one group and
cast a single combined vote.
"""

import asyncio
import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from ..matching import STRICT_MATCH, package_names
from ..results import Evidence
from .base import Source

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_AUR_SUFFIX = re.compile(r"-(bin|git|appimage|stable|nightly|beta|wayland|latest)$")
# Sentences about the packaging itself say nothing about what the software does.
_PACKAGING = re.compile(
    r"\b(this package|transitional|dummy package|meta-?package|package (contains|provides) the)\b", re.I,
)


class DebianSource(Source):
    name = "debian"
    label = "Debian"
    group = "linux"

    async def search(self, client, query) -> Evidence | None:
        for package in package_names(query):
            found = await self._package(client, query, package)
            if found:
                return found
        # Not an exact package name: look for e.g. "firefox-esr". In package
        # names, "signal-estimator" is another program than "signal", so only
        # close matches count (generic suffixes such as -esr still pass).
        reply = await self.fetch(
            client, "https://packages.debian.org/search",
            params={"keywords": query, "searchon": "names", "suite": "stable", "section": "all"},
        )
        if reply is None:
            return None
        names = await asyncio.to_thread(self.parse_search, reply.text)
        package, score = self.pick(query, names[:30], lambda n: [n], minimum=STRICT_MATCH)
        return await self._package(client, query, package, score) if package else None

    async def _package(self, client, query, package, score=1.0) -> Evidence | None:
        reply = await self.fetch(client, f"https://packages.debian.org/stable/{quote(package, safe='')}")
        if reply is None or "No such package" in reply.text:
            return None
        tags, texts = await asyncio.to_thread(self.parse_page, reply.text)
        return self.evidence(package, score, tags=tags, texts=texts, url=reply.url)

    @staticmethod
    def parse_search(html: str) -> list[str]:
        soup = BeautifulSoup(html, "html.parser")
        return [h.get_text(" ", strip=True).removeprefix("Package ").strip() for h in soup.select("#psearchres h3")]

    @staticmethod
    def parse_page(html: str) -> tuple[list[str], list[str]]:
        soup = BeautifulSoup(html, "html.parser")
        tags = []
        nav = soup.select("#pnavbar a")
        if len(nav) >= 3:  # "/ Packages / trixie (stable) / graphics / gimp"
            tags.append(nav[-1].get_text(strip=True))
        description = soup.find(id="pdesc")
        if description is None:
            return tags, []
        # The one-line summary, then the first two paragraphs of the long
        # description, without sentences about the packaging itself ("This
        # package contains the data files", "transitional package"). A
        # "graphical package manager" keeps its description.
        blocks = [b.get_text(" ", strip=True) for b in description.find_all(["h2", "p"])][:3]
        texts = []
        for block in blocks:
            sentences = _SENTENCE.split(" ".join(block.split()))
            kept = " ".join(s for s in sentences if not _PACKAGING.search(s))
            if kept:
                texts.append(kept)
        return tags, texts


class FedoraSource(Source):
    name = "fedora"
    label = "Fedora"
    group = "linux"
    not_found = frozenset({400, 404, 410})  # mdapi answers 400 for a package it doesn't have

    async def search(self, client, query) -> Evidence | None:
        for package in package_names(query):
            data = await self.get_json(client, f"https://mdapi.fedoraproject.org/rawhide/pkg/{quote(package, safe='')}")
            if data:
                description = (data.get("description") or "").split("\n\n")[0]
                return self.evidence(
                    package, 1.0,
                    texts=[data.get("summary", ""), description],
                    url=f"https://packages.fedoraproject.org/pkgs/{quote(data.get('basename') or package, safe='')}/",
                )
        return None


class ArchSource(Source):
    name = "arch"
    label = "Arch Linux (+AUR)"
    group = "linux"

    async def search(self, client, query) -> Evidence | None:
        for package in package_names(query):
            data = await self.get_json(client, "https://archlinux.org/packages/search/json/", params={"name": package})
            results = (data or {}).get("results", [])
            if results:
                pkg = results[0]
                return self.evidence(
                    pkg.get("pkgname", package), 1.0,
                    texts=[pkg.get("pkgdesc", "")],
                    url=f"https://archlinux.org/packages/{pkg.get('repo')}/{pkg.get('arch')}/{pkg.get('pkgname')}/",
                )

        # The AUR searches names by substring, so search package-style names
        # ("visual-studio-code" finds "visual-studio-code-bin"); a name with
        # spaces finds nothing. Only close matches count, as for Debian.
        pkg, score = None, 0.0
        for package in package_names(query):
            data = await self.get_json(
                client, "https://aur.archlinux.org/rpc/v5/search", params={"arg": package, "by": "name"},
            )
            results = sorted((data or {}).get("results", []), key=lambda r: -(r.get("Popularity") or 0))[:30]
            pkg, score = self.pick(query, results, lambda r: [_AUR_SUFFIX.sub("", r.get("Name", ""))],
                                   minimum=STRICT_MATCH)
            if pkg is not None:
                break
        if pkg is None:
            return None
        return self.evidence(
            pkg.get("Name", ""), score,
            tags=pkg.get("Keywords") or [],
            texts=[pkg.get("Description", "")],
            url=f"https://aur.archlinux.org/packages/{pkg.get('Name', '')}",
        )
