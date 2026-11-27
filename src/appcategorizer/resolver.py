# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Ask every source about an app, in parallel, and tell "not found" from "could not answer"."""

import asyncio
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import httpx

from ._version import PROJECT_URL, __version__
from .matching import clean_app_name
from .results import Evidence
from .sources import Source, build_sources
from .sources.base import SourceFailure

logger = logging.getLogger(__name__)

USER_AGENT = f"appcategorizer/{__version__} (+{PROJECT_URL})"

# Called once per source asked: (source, evidence or None, failure message or None).
SourceCallback = Callable[[Source, Evidence | None, str | None], None]


@dataclass
class Resolution:
    """What the sources said about one app."""

    evidence: list[Evidence] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)  # names of the sources that could not answer
    asked: int = 0

    @property
    def unreachable(self) -> bool:
        """Nothing found because no source could answer (offline?), not because the app is unknown."""
        return not self.evidence and self.asked > 0 and len(self.failed) == self.asked


def new_client(timeout: float = 10.0) -> httpx.AsyncClient:
    """HTTP client shared by all sources (connection pooling, honest User-Agent)."""
    return httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
        limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
    )


class Resolver:
    def __init__(self, sources: Iterable[str] | None = None, timeout: float = 10.0):
        self.sources = build_sources(sources)
        self.timeout = timeout
        for source in self.sources:
            source.timeout = timeout  # per request; waiting for a rate limit does not count

    async def resolve(
        self, client: httpx.AsyncClient, name: str, on_source: SourceCallback | None = None
    ) -> Resolution:
        found = Resolution()
        query = clean_app_name(name)
        if not query:
            return found
        await self._ask([s for s in self.sources if not s.last_resort], client, query, on_source, found)
        if not found.evidence:
            await self._ask([s for s in self.sources if s.last_resort], client, query, on_source, found)
        return found

    async def _ask(self, sources, client, query, on_source, found: Resolution) -> None:
        async def one(source: Source) -> None:
            evidence, failure = None, None
            try:
                evidence = await source.lookup(client, query)
            except SourceFailure as exc:
                failure = str(exc) or type(exc).__name__
                logger.debug("%s could not answer for %r: %s", source.name, query, failure)
                found.failed.append(source.name)
            if evidence is not None:
                found.evidence.append(evidence)
            if on_source is not None:
                on_source(source, evidence, failure)

        found.asked += len(sources)
        await asyncio.gather(*(one(s) for s in sources))
        # Keep the sources' own order, whatever order they answered in.
        order = {s.name: i for i, s in enumerate(self.sources)}
        found.evidence.sort(key=lambda e: order.get(e.source, len(order)))
