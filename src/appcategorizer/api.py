# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""The public entry point: :class:`Categorizer`."""

import asyncio
import hashlib
import json
import logging
import threading
import weakref
from collections.abc import Callable, Coroutine, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal, TypeVar

import httpx

from ._version import __version__
from .cache import DEFAULT_TTL_DAYS, ResultCache
from .categories import OTHERS, resolve_categories
from .llm import LLMClassifier
from .resolver import Resolution, Resolver, new_client
from .results import Evidence, Result, Vote
from .sources import Source

logger = logging.getLogger(__name__)

Mode = Literal["local", "llm", "llm+metadata"]
MODES: tuple[str, ...] = ("local", "llm", "llm+metadata")

ProgressCallback = Callable[[str, str], None]  # (app name, message)
ResultCallback = Callable[[Result], None]
T = TypeVar("T")

UNREACHABLE = "could not reach any source (no internet connection?)"


class _LoopThread:
    """A private event loop on a daemon thread, used by the synchronous methods.

    Lets ``categorize()`` work anywhere, including inside Jupyter or another
    running event loop, and keeps HTTP connections alive between calls.
    """

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name="appcategorizer", daemon=True)
        self.thread.start()

    def run(self, coro: Coroutine[Any, Any, T]) -> T:
        if threading.current_thread() is self.thread:
            coro.close()
            raise RuntimeError("a blocking Categorizer method was called from one of its own callbacks; "
                               "use the async methods there")
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()

    def stop(self, client: httpx.AsyncClient | None = None) -> None:
        """Cancel the work still running (callers waiting in ``run`` get
        ``CancelledError`` instead of waiting forever), close ``client``, stop."""
        if self.loop.is_closed():
            return
        if threading.current_thread() is self.thread:  # close() from a callback: stop when it returns
            self.loop.call_soon(self.loop.stop)
            return

        async def wind_down() -> None:
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if client is not None:
                await client.aclose()

        try:
            asyncio.run_coroutine_threadsafe(wind_down(), self.loop).result(timeout=10)
        except Exception as exc:  # noqa: BLE001 - shutting down regardless
            logger.debug("Categorizer shutdown: %s: %s", type(exc).__name__, exc)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
        if not self.thread.is_alive():
            self.loop.close()


class Categorizer:
    """Classify application names into categories.

    Modes:
      * ``"local"`` (default): look the app up in public stores and package
        repositories, then classify offline with the bundled model.
      * ``"llm"``: ask an LLM provider, sending only the app name.
      * ``"llm+metadata"``: look the app up first, then send the name and the
        metadata found to the LLM.

    Use it as a context manager (``with`` or ``async with``) or call
    :meth:`close` so network connections are released.
    """

    def __init__(
        self,
        mode: Mode = "local",
        *,
        categories: Mapping[str, str] | Iterable[str] | None = None,
        sources: Iterable[str] | None = None,
        provider: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        cache: bool = True,
        cache_path: str | Path | None = None,
        cache_days: float = DEFAULT_TTL_DAYS,
        timeout: float = 10.0,
        on_progress: ProgressCallback | None = None,
    ):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}; got {mode!r}")
        self.mode = mode
        self.categories = resolve_categories(categories)
        self.resolver = Resolver(sources, timeout)
        self.timeout = timeout
        self.on_progress = on_progress

        self.llm: LLMClassifier | None = None
        self.scorer = None
        if mode == "local":
            from .scoring import LocalScorer

            self.scorer = LocalScorer(self.categories)
        else:
            if not provider:
                raise ValueError(f"mode {mode!r} needs provider=... (one of the LLM providers)")
            self.llm = LLMClassifier(provider, model, api_key, base_url, self.categories)

        self.cache = ResultCache(cache_path, cache_days) if cache else None
        self._signature = self._make_signature()
        self._clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = weakref.WeakKeyDictionary()
        self._runner: _LoopThread | None = None
        self._finalizer: weakref.finalize | None = None
        self._runner_lock = threading.Lock()

    # -- public API ------------------------------------------------------------

    async def acategorize(self, name: str) -> Result:
        """Categorize one app name (async)."""
        name = (name or "").strip()
        if not name:
            raise ValueError("app name must not be empty")

        key = ResultCache.key(name, self._signature) if self.cache else None
        if key and (cached := self.cache.get(key)) is not None:
            self._progress(name, "Found in cache")
            return replace(cached, name=name)  # "gimp" stays "gimp" even if "GIMP" was cached

        client = self._client()
        if self.mode == "llm":
            self._progress(name, f"Asking {self.llm.label}…")
            result = self._llm_result(name, await self.llm.classify(client, name), ())
        else:
            found = await self._lookup(client, name)
            evidence, failed = found.evidence, tuple(found.failed)
            if self.mode == "local":
                if found.unreachable:
                    # Not "unknown app": nothing could be asked. Not cached.
                    return Result(name, OTHERS, 0.0, self.mode, error=UNREACHABLE, failed_sources=failed)
                if self.scorer._encoder is None:
                    self._progress(name, "Loading the local model…")
                self._progress(name, "Classifying…")
                category, confidence, scores, votes = await asyncio.to_thread(self.scorer.score, evidence)
                result = Result(name, category, confidence, self.mode, scores, votes, tuple(evidence),
                                failed_sources=failed)
            else:
                self._progress(name, f"Asking {self.llm.label} with {len(evidence)} sources' metadata…")
                category = await self.llm.classify(client, name, evidence)
                result = replace(self._llm_result(name, category, evidence), failed_sources=failed)

        if key:
            self.cache.put(key, result)
        self._progress(name, f"Done: {result.category}")
        return result

    async def acategorize_many(
        self, names: Iterable[str], *, concurrency: int = 4, on_result: ResultCallback | None = None
    ) -> list[Result]:
        """Categorize many names, a few at a time: one result per name, in the same order.

        Failures and blank names become results with ``error`` set. Names that
        differ only in case or spacing ("GIMP", "gimp") are looked up once.
        """
        names = [(n or "").strip() for n in names]
        semaphore = asyncio.Semaphore(max(1, concurrency))
        lookups: dict[str, asyncio.Future[Result]] = {}

        async def lookup(name: str) -> Result:
            async with semaphore:
                try:
                    return await self.acategorize(name)
                except Exception as exc:  # noqa: BLE001 - reported per app
                    return Result(name, OTHERS, 0.0, self.mode, error=f"{type(exc).__name__}: {exc}")

        async def one(name: str) -> Result:
            if not name:
                result = Result(name, OTHERS, 0.0, self.mode, error="empty app name")
            else:
                key = ResultCache.key(name, self._signature)
                if key not in lookups:
                    lookups[key] = asyncio.ensure_future(lookup(name))
                result = replace(await lookups[key], name=name)
            if on_result is not None:
                try:
                    on_result(result)
                except Exception:  # a broken callback must not abandon the other lookups
                    logger.exception("on_result callback failed for %r", name)
            return result

        return list(await asyncio.gather(*(one(n) for n in names)))

    def categorize(self, name: str) -> Result:
        """Categorize one app name (blocking)."""
        return self._sync(self.acategorize(name))

    def categorize_many(
        self, names: Iterable[str], *, concurrency: int = 4, on_result: ResultCallback | None = None
    ) -> list[Result]:
        """Categorize many names (blocking)."""
        return self._sync(self.acategorize_many(names, concurrency=concurrency, on_result=on_result))

    def clear_cache(self) -> int:
        return self.cache.clear() if self.cache else 0

    async def aclose(self) -> None:
        loop = asyncio.get_running_loop()
        client = self._clients.pop(loop, None)
        if client is not None:
            await client.aclose()
        self._shutdown()

    def close(self) -> None:
        self._shutdown()

    def __enter__(self) -> "Categorizer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    async def __aenter__(self) -> "Categorizer":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    # -- internals -------------------------------------------------------------

    def _shutdown(self) -> None:
        with self._runner_lock:
            runner, self._runner = self._runner, None
            finalizer, self._finalizer = self._finalizer, None
        if finalizer is not None:
            finalizer.detach()
        if runner is not None:
            runner.stop(self._clients.pop(runner.loop, None))
        # Clients of other event loops (e.g. finished asyncio.run calls) can't
        # be closed from here; dropping them releases their connections.
        self._clients.clear()
        if self.cache is not None:
            self.cache.close()

    def _sync(self, coro: Coroutine[Any, Any, T]) -> T:
        with self._runner_lock:
            if self._runner is None:
                self._runner = _LoopThread()
                # A Categorizer that is never closed still stops its thread.
                self._finalizer = weakref.finalize(self, self._runner.stop)
            runner = self._runner
        return runner.run(coro)

    def _client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        for old in [lp for lp in list(self._clients) if lp.is_closed()]:
            self._clients.pop(old, None)  # left over from a finished asyncio.run()
        client = self._clients.get(loop)
        if client is None or client.is_closed:
            client = self._clients[loop] = new_client(self.timeout)
        return client

    async def _lookup(self, client: httpx.AsyncClient, name: str) -> Resolution:
        self._progress(name, f"Searching {len(self.resolver.sources)} sources…")

        def on_source(source: Source, evidence: Evidence | None, failure: str | None) -> None:
            found = "no answer" if failure else f"found “{evidence.matched_name}”" if evidence else "nothing"
            self._progress(name, f"{source.label}: {found}")

        return await self.resolver.resolve(client, name, on_source)

    def _llm_result(self, name: str, category: str, evidence) -> Result:
        vote = Vote(self.llm.label, category, 1.0, "llm")
        return Result(name, category, 1.0 if category != OTHERS else 0.0, self.mode, {}, (vote,), tuple(evidence))

    def _progress(self, name: str, message: str) -> None:
        if self.on_progress is not None:
            self.on_progress(name, message)

    def _make_signature(self) -> str:
        parts = {
            "version": __version__,
            "mode": self.mode,
            "sources": [s.name for s in self.resolver.sources],
            "categories": self.categories,
            "llm": [self.llm.label, self.llm.base_url] if self.llm else None,
        }
        return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def categorize(name: str, **options: Any) -> Result:
    """One-off convenience: ``categorize("firefox").category``. Options as for :class:`Categorizer`."""
    with Categorizer(**options) as categorizer:
        return categorizer.categorize(name)


def categorize_many(names: Iterable[str], **options: Any) -> list[Result]:
    """One-off convenience for a list of names. Options as for :class:`Categorizer`."""
    concurrency = options.pop("concurrency", 4)
    with Categorizer(**options) as categorizer:
        return categorizer.categorize_many(names, concurrency=concurrency)
