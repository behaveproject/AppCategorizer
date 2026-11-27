# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Test doubles shared by the test modules."""

import asyncio
import re

import httpx
import numpy as np

from appcategorizer.resolver import Resolution
from appcategorizer.results import Evidence

# One distinctive phrase from each default category description.
KEYWORDS = ["web browser", "spreadsheet", "messaging", "video game", "antivirus", "photo", r"\bide\b"]


class KeywordEncoder:
    """Stands in for the real model: one dimension per keyword group."""

    def __init__(self, keywords=KEYWORDS):
        self.keywords = keywords

    def encode(self, texts):
        out = np.full((len(texts), len(self.keywords)), 0.01, np.float32)
        for row, text in enumerate(texts):
            for col, pattern in enumerate(self.keywords):
                if re.search(pattern, text.lower()):
                    out[row, col] += 1.0
        return out / np.linalg.norm(out, axis=1, keepdims=True)


class FakeResolver:
    """Stands in for the network: evidence per name, errors per name, failed sources per name."""

    def __init__(self, evidence=None, error=None, failed=None, asked=3):
        self.evidence = evidence or {}
        self.error = error
        self.failed = failed or {}
        self.asked = asked
        self.sources = []
        self.calls = []

    async def resolve(self, client, name, on_source=None):
        self.calls.append(name)
        if self.error and name in self.error:
            raise RuntimeError(self.error[name])
        await asyncio.sleep(0)
        return Resolution(list(self.evidence.get(name, [])), list(self.failed.get(name, [])), self.asked)


def ev(source, name="App", match=1.0, tags=(), texts=()):
    return Evidence(source, name, match, tuple(tags), tuple(texts))


def mock_client(routes):
    """httpx client whose responses come from ``routes``: {(method, url-prefix): response-or-callable}."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for (method, prefix), response in routes.items():
            if request.method == method and url.startswith(prefix):
                return response(request) if callable(response) else response
        return httpx.Response(404, text="not found")

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run(coro):
    return asyncio.run(coro)
