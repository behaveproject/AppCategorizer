# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Base class shared by all metadata sources."""

import asyncio
import json
import logging
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, ClassVar, TypeVar

import httpx

from ..matching import MIN_MATCH, best_match
from ..results import Evidence

logger = logging.getLogger(__name__)
T = TypeVar("T")

_MAX_TEXT = 600
_MAX_BODY = 5 * 1024 * 1024  # no store page or API answer comes near this
_BUSY_STATUSES = frozenset({429, 500, 502, 503, 504})
_MAX_RETRY_WAIT = 10.0
_RECONNECT_WAIT = 1.0


class _Refused(Exception):
    """The connection was refused or dropped: often a busy server, worth one retry."""


class SourceFailure(Exception):
    """A source could not answer: network error, timeout, refusal or an unexpected reply.

    This is not "not found": the app may well be there, so the result must not
    be cached as if it were complete.
    """


class RateLimiter:
    """Spaces the requests to one service, across threads, event loops and Categorizers.

    After the service says "too many requests", it is :attr:`throttled` until
    it has gone ``recovery`` seconds without saying it again.
    """

    def __init__(self, recovery: float = 60.0) -> None:
        self._lock = threading.Lock()
        self._next = 0.0
        self._throttled_until = 0.0
        self.recovery = recovery

    @property
    def throttled(self) -> bool:
        return time.monotonic() < self._throttled_until

    def slow_down(self) -> None:
        """The service is busy: keep to its slower pace for the next ``recovery`` seconds."""
        self._throttled_until = time.monotonic() + self.recovery

    async def wait(self, interval: float) -> None:
        if interval <= 0:
            return
        with self._lock:  # reserve a slot; sleep outside the lock
            now = time.monotonic()
            slot = max(now, self._next)
            self._next = slot + interval
        if slot > now:
            await asyncio.sleep(slot - now)


@dataclass(frozen=True)
class Reply:
    """A response read in full (and capped in size) by :meth:`Source.fetch`."""

    status_code: int
    url: str
    content: bytes
    encoding: str | None = None
    retry_after: str | None = None  # the Retry-After header, if any

    @property
    def text(self) -> str:
        return self.content.decode(self.encoding or "utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.content)


class Source:
    """One place to look an app up. Subclasses implement :meth:`search`."""

    name: ClassVar[str]
    label: ClassVar[str]
    group: ClassVar[str | None] = None  # sources in a group share one vote
    weight: ClassVar[float] = 1.0
    min_match: ClassVar[float] = MIN_MATCH
    last_resort: ClassVar[bool] = False  # only asked when nothing else found anything
    # Seconds between two requests to the service: always, and once it has
    # answered "too many requests" (HTTP 429).
    min_interval: ClassVar[float] = 0.0
    throttled_interval: ClassVar[float] = 1.0
    # HTTP statuses that mean "the service has no such thing", not "it failed",
    # and those that mean "too many requests, slow down".
    not_found: ClassVar[frozenset[int]] = frozenset({404, 410})
    busy: ClassVar[frozenset[int]] = _BUSY_STATUSES
    timeout: float = 10.0  # per request; set by the Resolver

    _limiter: ClassVar[RateLimiter] = RateLimiter()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls._limiter = RateLimiter()  # one per service

    async def lookup(self, client: httpx.AsyncClient, query: str) -> Evidence | None:
        """The evidence found, or None if the source has nothing for this name.

        Raises :class:`SourceFailure` when the source could not answer.
        """
        try:
            return await self.search(client, query)
        except SourceFailure:
            raise
        except Exception as exc:  # unexpected data, a closed client...
            logger.debug("%s lookup failed for %r: %s: %s", self.name, query, type(exc).__name__, exc)
            raise SourceFailure(f"{type(exc).__name__}: {exc}") from exc

    async def search(self, client: httpx.AsyncClient, query: str) -> Evidence | None:
        raise NotImplementedError

    # -- helpers -------------------------------------------------------------

    def request_interval(self) -> float:
        limiter = type(self)._limiter
        return max(self.min_interval, self.throttled_interval if limiter.throttled else 0.0)

    async def fetch(
        self, client: httpx.AsyncClient, url: str, *, method: str = "GET",
        follow_redirects: bool = True, **kwargs: Any,
    ) -> Reply | None:
        """One paced, size-capped request with its own deadline.

        Returns None when the service says the thing does not exist (``not_found``).
        Retries once when the service is busy (``busy`` statuses, or a refused
        connection), and then keeps to ``throttled_interval`` until the service
        has been quiet for a minute. Raises :class:`SourceFailure` when it
        cannot answer.
        """
        limiter = type(self)._limiter
        for attempt in (1, 2):
            try:
                reply = await self._paced_send(client, method, url, follow_redirects, kwargs)
            except _Refused as exc:
                if attempt == 2:
                    raise SourceFailure(f"{type(exc.__cause__).__name__} for {url}") from exc.__cause__
                limiter.slow_down()
                await asyncio.sleep(_RECONNECT_WAIT)
                continue
            if reply.status_code in self.busy:
                limiter.slow_down()  # keep to the service's pace for a while
                if attempt == 1:
                    await asyncio.sleep(_retry_wait(reply.retry_after, self.request_interval()))
                    continue
            break
        if reply.status_code in self.not_found:
            return None
        if reply.status_code >= 400:
            raise SourceFailure(f"HTTP {reply.status_code} from {url}")
        return reply

    async def _paced_send(self, client, method: str, url: str, follow_redirects: bool, kwargs: dict) -> Reply:
        await type(self)._limiter.wait(self.request_interval())
        try:
            return await asyncio.wait_for(self._send(client, method, url, follow_redirects, kwargs), self.timeout)
        except (httpx.TimeoutException, TimeoutError) as exc:  # slow: not worth waiting twice
            raise SourceFailure(f"{type(exc).__name__} for {url}") from exc
        except httpx.TransportError as exc:  # refused, reset, dropped
            raise _Refused() from exc
        except httpx.HTTPError as exc:
            raise SourceFailure(f"{type(exc).__name__} for {url}") from exc

    @staticmethod
    async def _send(client: httpx.AsyncClient, method: str, url: str, follow_redirects: bool, kwargs: dict) -> Reply:
        request = client.build_request(method, url, **kwargs)
        response = await client.send(request, stream=True, follow_redirects=follow_redirects)
        try:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > _MAX_BODY:
                    raise SourceFailure(f"reply from {url} is over {_MAX_BODY // 2**20} MB")
        finally:
            await response.aclose()
        return Reply(
            response.status_code, str(response.url), bytes(body), response.charset_encoding,
            response.headers.get("retry-after"),
        )

    async def get_json(self, client: httpx.AsyncClient, url: str, **kwargs: Any) -> Any:
        reply = await self.fetch(client, url, **kwargs)
        return reply.json() if reply is not None else None

    def pick(
        self, query: str, items: Iterable[T], names: Callable[[T], list[str]], minimum: float | None = None,
    ) -> tuple[T | None, float]:
        """Best-matching item at or above ``minimum`` (default: this source's threshold)."""
        best, best_score = None, 0.0
        for item in items:
            score = best_match(query, names(item))
            if score > best_score:
                best, best_score = item, score
        return (best, best_score) if best_score >= (self.min_match if minimum is None else minimum) else (None, 0.0)

    def evidence(
        self,
        matched_name: str,
        match: float,
        tags: Iterable[str] = (),
        texts: Iterable[str] = (),
        url: str | None = None,
    ) -> Evidence | None:
        clean_tags = tuple(dict.fromkeys(t.strip() for t in tags if t and t.strip()))
        clean_texts = tuple(
            dict.fromkeys(" ".join(t.split())[:_MAX_TEXT] for t in texts if t and t.strip())
        )
        if not clean_tags and not clean_texts:
            return None
        return Evidence(self.name, matched_name, round(match, 3), clean_tags, clean_texts, url)


def _retry_wait(retry_after: str | None, interval: float) -> float:
    """Seconds to wait before retrying: the service's Retry-After (in seconds) if sensible."""
    try:
        wait = float(retry_after) if retry_after else max(interval, 2.0)
    except ValueError:  # an HTTP date: not worth parsing for a single retry
        wait = 2.0
    return min(max(wait, 0.0), _MAX_RETRY_WAIT)
