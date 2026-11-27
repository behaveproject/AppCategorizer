# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Game stores: Steam, GOG, itch.io.

Game stores list many products with ordinary names ("Audacity", "TimeShift"
are also games), so they only accept close name matches, count for less, and
share one vote: when all three find the same game, it counts once.
"""

import asyncio
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from ..matching import STRICT_MATCH
from ..results import Evidence
from .base import Source


def _on_itch(url: str) -> bool:
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        return False
    host = parsed.host or ""
    return parsed.scheme == "https" and (host == "itch.io" or host.endswith(".itch.io"))


class SteamSource(Source):
    name = "steam"
    group = "games"
    label = "Steam"
    weight = 0.7
    min_match = STRICT_MATCH

    async def search(self, client, query) -> Evidence | None:
        data = await self.get_json(
            client, "https://store.steampowered.com/api/storesearch/",
            params={"term": query, "l": "english", "cc": "US"},
        )
        item, score = self.pick(query, (data or {}).get("items", [])[:5], lambda i: [i.get("name", "")])
        if item is None or not item.get("id"):
            return None
        details = await self.get_json(
            client, "https://store.steampowered.com/api/appdetails/",
            params={"appids": item["id"], "filters": "basic,genres", "l": "english"},
        )
        app = ((details or {}).get(str(item["id"])) or {}).get("data") or {}
        return self.evidence(
            item.get("name", ""), score,
            tags=[g.get("description", "") for g in app.get("genres", [])],
            texts=[app.get("short_description", "")],
            url=f"https://store.steampowered.com/app/{item['id']}",
        )


class GogSource(Source):
    name = "gog"
    group = "games"
    label = "GOG"
    weight = 0.7
    min_match = STRICT_MATCH
    # The catalog answers 400 "Something went wrong", every time, to some queries
    # ("Weather Underground"): there is nothing to find there.
    not_found = frozenset({400, 404, 410})

    async def search(self, client, query) -> Evidence | None:
        data = await self.get_json(
            client, "https://catalog.gog.com/v1/catalog",
            params={"limit": 5, "locale": "en-US", "query": " ".join(query.replace(":", " ").split())},
            headers={"Cookie": "gog_lc=US_USD_en-US"},  # US store, English titles
        )

        def names(product):
            slug = product.get("slug", "")
            return [product.get("title", ""), slug.replace("_", " ").replace("-", " ")]

        item, score = self.pick(query, (data or {}).get("products", []), names)
        if item is None:
            return None
        tags = [g.get("name", "") for g in item.get("genres", [])]
        if (item.get("productType") or "").lower() == "game":
            tags.append("Game")
        return self.evidence(
            item.get("title", ""), score, tags=tags,
            url=item.get("storeLink") or f"https://www.gog.com/game/{item.get('slug', '')}",
        )


class ItchSource(Source):
    name = "itch"
    group = "games"
    label = "itch.io"
    weight = 0.7
    min_match = STRICT_MATCH

    async def search(self, client, query) -> Evidence | None:
        reply = await self.fetch(client, "https://itch.io/search", params={"q": query})
        if reply is None:
            return None
        cells = await asyncio.to_thread(self.parse_search, reply.text)

        def names(cell):
            title, href, _ = cell
            slug = href.rstrip("/").rsplit("/", 1)[-1]
            return [title, slug.replace("-", " ")]

        cell, score = self.pick(query, cells, names)
        if cell is None:
            return None
        title, href, genre = cell
        url = urljoin("https://itch.io", href)
        # The link was read from the search page's HTML: never fetch a host
        # outside itch.io, and don't follow redirects away from it either.
        if not _on_itch(url):
            return None
        detail = await self.fetch(client, url, follow_redirects=False)
        tags, texts = [genre], []
        if detail is not None and detail.status_code == 200:
            tags, texts = await asyncio.to_thread(self.parse_page, detail.text, genre)
        return self.evidence(title, score, tags=tags, texts=texts, url=url)

    @staticmethod
    def parse_search(html: str) -> list[tuple[str, str, str]]:
        cells = []
        for cell in BeautifulSoup(html, "html.parser").select("div.game_cell")[:20]:
            link = cell.select_one(".game_title a, .title a")
            if link and link.get("href"):
                genre = cell.select_one(".game_genre")
                cells.append((link.get_text(strip=True), link["href"], genre.get_text(strip=True) if genre else ""))
        return cells

    @staticmethod
    def parse_page(html: str, genre: str = "") -> tuple[list[str], list[str]]:
        soup = BeautifulSoup(html, "html.parser")
        tags = [genre] if genre else []
        panel = soup.find("table", class_="game_info_panel") or soup.select_one(".game_info_panel_widget table")
        for row in panel.find_all("tr") if panel else []:
            cells = row.find_all("td")
            if len(cells) < 2:
                continue
            label = cells[0].get_text(strip=True).lower()
            values = [a.get_text(strip=True) for a in cells[1].find_all("a")] or [cells[1].get_text(strip=True)]
            if label in ("category", "genre"):
                tags.extend(values)
            elif label == "tags":
                tags.extend(values[:5])
        meta = soup.find("meta", attrs={"name": "description"})
        texts = [meta["content"]] if meta and meta.get("content") else []
        return tags, texts
