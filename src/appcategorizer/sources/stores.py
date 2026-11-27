# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""App stores with JSON APIs: Apple, Flathub, Snapcraft, Microsoft Store."""

import re
from urllib.parse import quote

from ..matching import package_names
from ..results import Evidence
from .base import Source

_LINK = re.compile(r"(https?://|www\.)\S+")


class AppleSource(Source):
    name = "apple"
    label = "Apple App Store"
    throttled_interval = 3.0  # Apple documents about 20 searches a minute

    async def search(self, client, query) -> Evidence | None:
        data = await self.get_json(
            client, "https://itunes.apple.com/search",
            params={"term": query, "entity": "software", "limit": 5},
        )
        item, score = self.pick(query, (data or {}).get("results", []), lambda r: [r.get("trackName", "")])
        if item is None:
            return None
        return self.evidence(
            item.get("trackName", ""), score,
            tags=[item.get("primaryGenreName", ""), *item.get("genres", [])],
            texts=[opening(item.get("description"))],
            url=item.get("trackViewUrl"),
        )


class FlathubSource(Source):
    name = "flathub"
    label = "Flathub"

    async def search(self, client, query) -> Evidence | None:
        reply = await self.fetch(
            client, "https://flathub.org/api/v2/search", method="POST", json={"query": query, "filters": []},
        )
        if reply is None:
            return None
        data = reply.json()
        hits = data.get("hits", []) if isinstance(data, dict) else data

        def names(hit):
            app_id = hit.get("app_id", "")
            return [hit.get("name", ""), app_id.rsplit(".", 1)[-1]]

        hit, score = self.pick(query, hits[:10], names)
        if hit is None:
            return None
        main = hit.get("main_categories") or []
        main = [main] if isinstance(main, str) else list(main)
        return self.evidence(
            hit.get("name", ""), score,
            tags=[*main, *(hit.get("sub_categories") or [])],
            texts=[hit.get("summary", "")],
            url=f"https://flathub.org/apps/{hit.get('app_id', '')}",
        )


class SnapcraftSource(Source):
    name = "snapcraft"
    label = "Snapcraft"
    _headers = {"Snap-Device-Series": "16"}
    _fields = {"fields": "title,summary,categories"}

    async def search(self, client, query) -> Evidence | None:
        candidates = []
        for package in package_names(query)[:1]:
            data = await self.get_json(
                client, f"https://api.snapcraft.io/v2/snaps/info/{quote(package, safe='')}",
                headers=self._headers, params=self._fields,
            )
            if data:
                candidates.append(data)
        if not candidates:
            data = await self.get_json(
                client, "https://api.snapcraft.io/v2/snaps/find",
                headers=self._headers, params={"q": query, **self._fields},
            )
            candidates = (data or {}).get("results", [])[:10]

        item, score = self.pick(query, candidates, lambda r: [r.get("snap", {}).get("title", ""), r.get("name", "")])
        if item is None:
            return None
        snap = item.get("snap", {})
        return self.evidence(
            snap.get("title") or item.get("name", ""), score,
            tags=[c.get("name", "") if isinstance(c, dict) else str(c) for c in snap.get("categories", [])],
            texts=[snap.get("summary", "")],
            url=f"https://snapcraft.io/{item.get('name', '')}",
        )


class MicrosoftStoreSource(Source):
    name = "microsoft"
    label = "Microsoft Store"
    busy = Source.busy | {403}  # its way of saying "too many requests"
    # Its search answers bursts with 403 for tens of seconds, so keep a steady pace.
    min_interval = 1.0
    throttled_interval = 3.0

    async def search(self, client, query) -> Evidence | None:
        data = await self.get_json(
            client, "https://apps.microsoft.com/api/products/search",
            params={
                "query": query, "mediaType": "all", "age": "all", "price": "all",
                "category": "all", "subscription": "all", "gl": "US", "hl": "en-us",
            },
        )
        item, score = self.pick(query, (data or {}).get("productsList", [])[:10], lambda p: [p.get("title", "")])
        if item is None:
            return None
        tags = list(item.get("categories") or [])
        if item.get("isGame"):
            tags.append("Games")
        return self.evidence(
            item.get("title", ""), score,
            tags=tags,
            texts=[opening(item.get("description"))],
            url=f"https://apps.microsoft.com/detail/{item.get('productId', '')}",
        )


def opening(text: str, limit: int = 320) -> str:
    """The opening sentences of a store description, with links removed.

    Store descriptions start with what the app is and end with marketing,
    support addresses and legal text, so only the beginning is useful.
    """
    text = " ".join(_LINK.sub(" ", text or "").split())
    if len(text) <= limit:
        return text
    end = max(text.rfind(mark, 0, limit) for mark in (". ", "! ", "? "))
    return text[: end + 1] if end > limit // 3 else text[:limit]
