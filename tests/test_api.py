# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

import asyncio
import threading

import pytest

from appcategorizer import Categorizer, Category, Result
from appcategorizer.api import UNREACHABLE
from appcategorizer.cache import ResultCache
from appcategorizer.categories import DEFAULT_CATEGORIES
from appcategorizer.scoring import LocalScorer

from helpers import FakeResolver, KeywordEncoder, ev

EVIDENCE = {
    "GIMP": [ev("flathub", "GIMP", tags=["RasterGraphics"], texts=["photo editor"])],
    "Firefox": [ev("flathub", "Firefox", texts=["web browser"]), ev("debian", "firefox-esr", 0.9, texts=["web browser"])],
}


@pytest.fixture
def categorizer(tmp_path):
    c = Categorizer(cache_path=tmp_path / "cache.sqlite3")
    c.resolver = FakeResolver(EVIDENCE, error={"Broken": "boom"})
    c.scorer = LocalScorer(DEFAULT_CATEGORIES, encoder=KeywordEncoder())
    yield c
    c.close()


def test_categorize(categorizer):
    result = categorizer.categorize("GIMP")
    assert isinstance(result, Result)
    assert result.category == Category.MEDIA_CREATION
    assert result.mode == "local"
    assert result.evidence[0].source == "flathub"
    assert not result.cached


def test_second_lookup_comes_from_cache(categorizer):
    categorizer.categorize("Firefox")
    again = categorizer.categorize("firefox")
    assert again.cached and again.category == Category.INTERNET_BROWSERS
    assert again.name == "firefox"  # the spelling asked for, not the one cached
    assert categorizer.resolver.calls == ["Firefox"]
    assert categorizer.clear_cache() == 1


def test_offline_is_an_error_and_is_not_cached(categorizer):
    categorizer.resolver = FakeResolver({}, failed={"GIMP": ["apple", "flathub", "github"]}, asked=3)
    result = categorizer.categorize("GIMP")
    assert result.error == UNREACHABLE and result.category == "Others"
    assert result.failed_sources == ("apple", "flathub", "github")
    categorizer.resolver = FakeResolver(EVIDENCE)  # back online
    assert categorizer.categorize("GIMP").category == Category.MEDIA_CREATION


def test_incomplete_results_are_kept_for_a_day_only(tmp_path):
    cache = ResultCache(tmp_path / "c.sqlite3")
    cache.put("complete", Result("A", "Others", 0.0, "local"))
    cache.put("incomplete", Result("B", "Others", 0.0, "local", failed_sources=("apple",)))
    assert cache.get("incomplete").failed_sources == ("apple",)
    cache._db().execute("UPDATE results SET created = created - 2 * 86400")
    assert cache.get("complete") is not None
    assert cache.get("incomplete") is None
    cache.close()


def test_a_broken_cache_file_does_not_stop_lookups(tmp_path):
    path = tmp_path / "cache.sqlite3"
    path.write_bytes(b"this is not a database" * 100)
    with Categorizer(cache_path=path) as c:
        c.resolver = FakeResolver(EVIDENCE)
        c.scorer = LocalScorer(DEFAULT_CATEGORIES, encoder=KeywordEncoder())
        assert c.categorize("GIMP").category == Category.MEDIA_CREATION
        assert c.clear_cache() == 0  # deletes the broken file...
        c.categorize("GIMP")
        assert c.categorize("GIMP").cached  # ...and the cache works again


def test_no_cache(tmp_path):
    with Categorizer(cache=False) as c:
        c.resolver = FakeResolver(EVIDENCE)
        c.scorer = LocalScorer(DEFAULT_CATEGORIES, encoder=KeywordEncoder())
        c.categorize("GIMP")
        c.categorize("GIMP")
        assert c.resolver.calls == ["GIMP", "GIMP"]


def test_unknown_app_is_others(categorizer):
    result = categorizer.categorize("Nothing Like This")
    assert result.category == "Others" and result.confidence == 0.0


def test_batch_keeps_order_and_reports_errors(categorizer):
    seen = []
    results = categorizer.categorize_many(["GIMP", "Broken", " ", "Firefox"], on_result=seen.append)
    assert [r.name for r in results] == ["GIMP", "Broken", "", "Firefox"]  # one result per name
    assert results[1].error == "RuntimeError: boom" and results[1].category == "Others"
    assert results[2].error == "empty app name"
    assert len(seen) == 4


def test_batch_looks_up_each_spelling_once(categorizer):
    results = categorizer.categorize_many(["GIMP", "gimp", " Gimp ", "Firefox"])
    assert categorizer.resolver.calls == ["GIMP", "Firefox"]
    assert [r.name for r in results] == ["GIMP", "gimp", "Gimp", "Firefox"]
    assert {r.category for r in results[:3]} == {Category.MEDIA_CREATION}


def test_a_failing_callback_does_not_stop_the_batch(categorizer):
    def broken(result):
        raise ValueError("callback bug")

    results = categorizer.categorize_many(["GIMP", "Firefox"], on_result=broken)
    assert [r.category for r in results] == [Category.MEDIA_CREATION, Category.INTERNET_BROWSERS]


def test_close_does_not_leave_a_waiting_thread_stuck(tmp_path):
    started = threading.Event()

    class SlowResolver(FakeResolver):
        async def resolve(self, client, name, on_source=None):
            started.set()
            await asyncio.sleep(60)

    c = Categorizer(cache=False)
    c.resolver = SlowResolver()
    outcome = []

    def worker():
        try:
            c.categorize("GIMP")
        except BaseException as exc:  # CancelledError
            outcome.append(type(exc).__name__)

    thread = threading.Thread(target=worker)
    thread.start()
    assert started.wait(5)
    c.close()
    thread.join(5)
    assert not thread.is_alive() and outcome == ["CancelledError"]


def test_blocking_calls_from_callbacks_fail_clearly(categorizer):
    errors = []

    def callback(result):
        try:
            categorizer.categorize("Firefox")
        except RuntimeError as exc:
            errors.append(str(exc))

    categorizer.categorize_many(["GIMP"], on_result=callback)
    assert errors and "async" in errors[0]


def test_default_categories_in_another_order_still_use_store_labels():
    reordered = dict(reversed(list(DEFAULT_CATEGORIES.items())))
    assert LocalScorer(reordered, encoder=KeywordEncoder()).use_tags


def test_async_api(categorizer):
    async def go():
        return await categorizer.acategorize("GIMP")

    assert asyncio.run(go()).category == Category.MEDIA_CREATION


def test_sync_api_works_inside_a_running_loop(categorizer):
    async def go():
        return categorizer.categorize("GIMP")  # e.g. called from Jupyter

    assert asyncio.run(go()).category == Category.MEDIA_CREATION


def test_progress_messages(categorizer):
    messages = []
    categorizer.on_progress = lambda name, message: messages.append((name, message))
    categorizer.categorize("GIMP")
    assert messages[0] == ("GIMP", "Searching 0 sources…")
    assert messages[-1] == ("GIMP", "Done: Media Creation")


def test_validation():
    with pytest.raises(ValueError, match="mode"):
        Categorizer("cloud")
    with pytest.raises(ValueError, match="provider"):
        Categorizer("llm")
    with Categorizer(cache=False) as c, pytest.raises(ValueError):
        c.categorize("  ")


def test_results_round_trip_through_dicts(categorizer):
    result = categorizer.categorize("Firefox")
    assert Result.from_dict(result.to_dict()) == result


def test_cache_expiry(tmp_path):
    cache = ResultCache(tmp_path / "c.sqlite3", ttl_days=0)
    result = Result("A", "Others", 0.0, "local")
    cache.put("k", result)
    assert cache.get("k") is None
    cache.close()
