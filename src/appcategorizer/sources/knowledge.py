# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Wikidata and (as a last resort) GitHub."""

import os
import re

from ..matching import normalize
from ..results import Evidence
from .base import Source

_WIKIDATA_API = "https://www.wikidata.org/w/api.php"
# Wikidata items that are software usually say so in their short description;
# this keeps "Opera" the browser and drops "opera" the art form.
_SOFTWARE_HINT = re.compile(
    r"\b(software|browser|app|application|program|game|client|editor|player|tool|utility|platform|"
    r"service|messenger|messaging|office|suite|ide|environment|manager|engine|emulator|viewer|reader|"
    r"framework|system|launcher|interpreter|compiler|library)s?\b",
    re.I,
)
# Alternative names are looser ("postman" is also an alias of "mail carrier"),
# so they only count when the description plainly names a kind of software.
_CLEARLY_SOFTWARE = re.compile(
    r"\b(software|app|application|browser|program|client|editor|player|viewer|reader|messenger|"
    r"launcher|emulator|game|utility|ide)s?\b",
    re.I,
)
_PROPERTIES = ("P31", "P136", "P366")  # instance of, genre, has use


def _names(result: dict) -> list[str]:
    """The item's label, plus the alternative name the search matched if it is clearly software."""
    match = result.get("match") or {}
    alias = match.get("type") == "alias" and _CLEARLY_SOFTWARE.search(result.get("description", ""))
    return [result.get("label", ""), match.get("text", "") if alias else ""]


class WikidataSource(Source):
    name = "wikidata"
    label = "Wikidata"
    min_interval = 0.2  # Wikimedia asks API clients not to send requests in parallel bursts

    async def search(self, client, query) -> Evidence | None:
        data = await self.get_json(client, _WIKIDATA_API, params={
            "action": "wbsearchentities", "search": query, "format": "json",
            "language": "en", "type": "item", "limit": 10,
        })
        candidates = [r for r in (data or {}).get("search", []) if _SOFTWARE_HINT.search(r.get("description", ""))]
        # The search also matches alternative names ("VS Code" finds Visual Studio
        # Code) and says which one it matched. Wikidata lists the best-known item
        # first, which wins ties ("Chrome": the browser before the 2003 game).
        item, score = self.pick(query, candidates, _names)
        if item is None:
            return None
        qid = item["id"]

        data = await self.get_json(client, _WIKIDATA_API, params={
            "action": "wbgetentities", "ids": qid, "format": "json",
            "languages": "en", "props": "descriptions|claims",
        })
        entity = ((data or {}).get("entities") or {}).get(qid, {})
        description = entity.get("descriptions", {}).get("en", {}).get("value") or item.get("description", "")
        ids = []
        for prop in _PROPERTIES:
            for claim in entity.get("claims", {}).get(prop, []):
                value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
                if isinstance(value, dict) and value.get("id") and value["id"] not in ids:
                    ids.append(value["id"])

        tags = []
        if ids:  # one request for all labels instead of one per claim
            data = await self.get_json(client, _WIKIDATA_API, params={
                "action": "wbgetentities", "ids": "|".join(ids[:20]), "format": "json",
                "languages": "en", "props": "labels",
            })
            entities = (data or {}).get("entities") or {}
            tags = [entities.get(i, {}).get("labels", {}).get("en", {}).get("value", "") for i in ids[:20]]

        return self.evidence(
            item.get("label", ""), score, tags=tags, texts=[description],
            url=f"https://www.wikidata.org/wiki/{qid}",
        )


class GithubSource(Source):
    """Last resort: an exact, popular repository name only.

    GitHub search covers every public repository, so for most apps it returns
    unrelated projects that merely share a word in their name. It is therefore
    asked only when no other source found anything, and the result must have
    the same name as the query and at least ``MIN_STARS`` stars; when several
    repositories qualify, the one with the most stars wins. Repositories that
    merely share an app's name almost all have fewer than 50 stars, while tools
    published only on GitHub often have a few hundred. A name of several words
    can take a second search, written as one word. Searches are paced to
    GitHub's limit (10/min without ``GITHUB_TOKEN``, 30/min with one).
    """

    name = "github"
    label = "GitHub"
    last_resort = True
    MIN_STARS = 100
    min_interval = 6.5  # 10 searches a minute without a token
    min_interval_with_token = 2.1  # 30 a minute with one

    def request_interval(self) -> float:
        return self.min_interval_with_token if os.environ.get("GITHUB_TOKEN") else self.min_interval

    async def search(self, client, query) -> Evidence | None:
        token = os.environ.get("GITHUB_TOKEN")
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        wanted = normalize(query).replace(" ", "")
        if not wanted:
            return None
        # GitHub matches the words of a repository name, so "Green Metrics Tool"
        # finds green-metrics-tool, but "Joular Core" misses joularcore. A name
        # of several words that finds nothing is searched again as one word.
        terms = [query] if wanted == normalize(query) else [query, wanted]
        for term in terms:
            data = await self.get_json(
                client, "https://api.github.com/search/repositories",
                params={"q": f"{term} in:name", "per_page": 10}, headers=headers,
            )
            candidates = [
                repo for repo in (data or {}).get("items", [])
                if normalize(repo.get("name", "")).replace(" ", "") == wanted
                and (repo.get("stargazers_count") or 0) >= self.MIN_STARS
            ]
            if candidates:
                repo = max(candidates, key=lambda r: r.get("stargazers_count") or 0)
                return self.evidence(
                    repo.get("full_name", ""), 1.0,
                    tags=repo.get("topics") or [],
                    texts=[repo.get("description") or ""],
                    url=repo.get("html_url"),
                )
        return None
