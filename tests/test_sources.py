# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Each source parses a trimmed copy of the real response; no network is used."""

import asyncio
import threading
import time

import httpx
import pytest

from appcategorizer.resolver import Resolver
from appcategorizer.sources import SOURCES, base, build_sources
from appcategorizer.sources.base import Source, SourceFailure
from appcategorizer.sources.games import GogSource, ItchSource, SteamSource
from appcategorizer.sources.knowledge import GithubSource, WikidataSource
from appcategorizer.sources.linux import ArchSource, DebianSource, FedoraSource
from appcategorizer.sources.stores import AppleSource, FlathubSource, MicrosoftStoreSource, SnapcraftSource

from helpers import ev, mock_client, run

J = httpx.Response
REAL_REQUEST_INTERVAL = Source.request_interval  # before no_pacing replaces it


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch):
    """Unit tests don't wait for rate limits; the limiter has its own test."""
    monkeypatch.setattr(Source, "request_interval", lambda self: 0.0)
    monkeypatch.setattr(GithubSource, "request_interval", lambda self: 0.0)
    monkeypatch.setattr(base, "_RECONNECT_WAIT", 0.0)


def lookup(source, routes, query):
    async def go():
        async with mock_client(routes) as client:
            return await source.lookup(client, query)
    return run(go())


def test_flathub():
    routes = {("POST", "https://flathub.org/api/v2/search"): J(200, json={"hits": [
        {"name": "GIMP Plugin Pack", "app_id": "org.example.Pack", "summary": "x", "main_categories": "graphics"},
        {"name": "GNU Image Manipulation Program", "app_id": "org.gimp.GIMP", "summary": "High-end image creation",
         "main_categories": "graphics", "sub_categories": ["2DGraphics", "RasterGraphics"]},
    ]})}
    e = lookup(FlathubSource(), routes, "gimp")
    assert e.matched_name == "GNU Image Manipulation Program"
    assert e.match == 1.0
    assert e.tags == ("graphics", "2DGraphics", "RasterGraphics")
    assert e.texts == ("High-end image creation",)


def test_apple_picks_the_matching_title():
    routes = {("GET", "https://itunes.apple.com/search"): J(200, json={"results": [
        {"trackName": "Slack Off: Idle Game", "primaryGenreName": "Games", "genres": ["Games"]},
        {"trackName": "Slack", "primaryGenreName": "Business", "genres": ["Business", "Productivity"], "description": "Team chat"},
    ]})}
    e = lookup(AppleSource(), routes, "slack")
    assert e.matched_name == "Slack"
    assert e.tags == ("Business", "Productivity")


def test_snapcraft_info_by_name():
    routes = {("GET", "https://api.snapcraft.io/v2/snaps/info/gimp"): J(200, json={
        "name": "gimp", "snap": {"title": "GNU Image Manipulation Program", "summary": "High-end image creation",
                                 "categories": [{"name": "art-and-design", "featured": True}]}})}
    e = lookup(SnapcraftSource(), routes, "gimp")
    assert e.tags == ("art-and-design",)


def test_microsoft_store():
    routes = {("GET", "https://apps.microsoft.com/api/products/search"): J(200, json={"productsList": [
        {"productId": "9ncbcszsjrsb", "title": "Spotify - Music and Podcasts", "categories": ["Music"], "isGame": False,
         "description": "Love music and podcasts?\nhttps://spotify.com\nPlay your favourite songs."},
    ]})}
    e = lookup(MicrosoftStoreSource(), routes, "spotify")
    assert e.match == 1.0
    assert e.tags == ("Music",)
    assert e.texts == ("Love music and podcasts? Play your favourite songs.",)


def test_steam_needs_a_close_name():
    routes = {
        ("GET", "https://store.steampowered.com/api/storesearch/"): J(200, json={"items": [{"id": 1, "name": "Tenacity Saga"}]}),
    }
    assert lookup(SteamSource(), routes, "tenacity") is None


def test_steam():
    routes = {
        ("GET", "https://store.steampowered.com/api/storesearch/"): J(200, json={"items": [{"id": 413150, "name": "Stardew Valley"}]}),
        ("GET", "https://store.steampowered.com/api/appdetails/"): J(200, json={"413150": {"data": {
            "short_description": "Farming RPG", "genres": [{"description": "Indie"}, {"description": "RPG"}]}}}),
    }
    e = lookup(SteamSource(), routes, "stardew valley")
    assert e.tags == ("Indie", "RPG")
    assert e.url == "https://store.steampowered.com/app/413150"


def test_gog():
    routes = {("GET", "https://catalog.gog.com/v1/catalog"): J(200, json={"products": [
        {"title": "Stardew Valley", "slug": "stardew_valley", "productType": "game", "genres": [{"name": "Simulation"}]}]})}
    e = lookup(GogSource(), routes, "stardew valley")
    assert e.tags == ("Simulation", "Game")


ITCH_SEARCH = """<div class="game_cell"><div class="game_title"><a href="https://dl.itch.io/mindustry-mod">Mindustry Mod Construct</a></div></div>
<div class="game_cell"><div class="game_title"><a href="https://anuke.itch.io/mindustry">Mindustry</a></div><div class="game_genre">Strategy</div></div>
<div class="game_cell"><div class="game_title"><a href="https://evil.example.com/mindustry">Mindustry</a></div></div>"""
ITCH_PAGE = """<meta name="description" content="A factory-building game with tower defense elements.">
<table class="game_info_panel"><tr><td>Genre</td><td><a>Strategy</a></td></tr>
<tr><td>Tags</td><td><a>Automation</a><a>Tower Defense</a></td></tr></table>"""


def test_itch():
    routes = {
        ("GET", "https://itch.io/search"): J(200, text=ITCH_SEARCH),
        ("GET", "https://anuke.itch.io/mindustry"): J(200, text=ITCH_PAGE),
    }
    e = lookup(ItchSource(), routes, "mindustry")
    assert e.matched_name == "Mindustry"
    assert e.tags == ("Strategy", "Automation", "Tower Defense")
    assert e.texts == ("A factory-building game with tower defense elements.",)


def test_itch_does_not_follow_other_hosts():
    routes = {("GET", "https://itch.io/search"): J(200, text=ITCH_SEARCH.split("\n")[2])}
    assert lookup(ItchSource(), routes, "mindustry") is None


DEBIAN_PAGE = """<div id="pnavbar">&nbsp;&#47; <a href="/">Packages</a> &#47; <a href="/trixie/">trixie (stable)</a>
&#47; <a href="/trixie/graphics/">graphics</a> &#47; gimp</div>
<div id="pdesc"><h2>GNU Image Manipulation Program</h2><p>GIMP lets you draw, paint, edit images.</p>
<p>This is a transitional package.</p></div>"""


def test_debian_direct_page():
    routes = {("GET", "https://packages.debian.org/stable/gimp"): J(200, text=DEBIAN_PAGE)}
    e = lookup(DebianSource(), routes, "gimp")
    assert e.tags == ("graphics",)
    assert e.texts == ("GNU Image Manipulation Program", "GIMP lets you draw, paint, edit images.")


def test_debian_falls_back_to_search():
    routes = {
        ("GET", "https://packages.debian.org/stable/firefox-esr"): J(200, text=DEBIAN_PAGE.replace("gimp", "firefox-esr")),
        ("GET", "https://packages.debian.org/stable/firefox"): J(200, text="<p>No such package.</p>"),
        ("GET", "https://packages.debian.org/search"): J(200, text=(
            '<div id="psearchres"><h3>Package firefox-esr</h3><h3>Package firefox-esr-l10n-fr</h3></div>')),
    }
    e = lookup(DebianSource(), routes, "firefox")
    assert e.matched_name == "firefox-esr"
    assert e.match >= 0.85


def test_fedora_mdapi():
    routes = {
        ("GET", "https://mdapi.fedoraproject.org/rawhide/pkg/gimp"): J(200, json={
            "basename": "gimp", "summary": "GNU Image Manipulation Program",
            "description": "GIMP is a powerful image\ncomposition program.\n\nSecond paragraph."}),
    }
    e = lookup(FedoraSource(), routes, "gimp")
    assert e.texts == ("GNU Image Manipulation Program", "GIMP is a powerful image composition program.")


def test_arch_falls_back_to_aur_and_strips_suffixes():
    routes = {
        ("GET", "https://archlinux.org/packages/search/json/"): J(200, json={"results": []}),
        ("GET", "https://aur.archlinux.org/rpc/v5/search?arg=floorp"): J(200, json={"results": [
            {"Name": "floorp-bin", "Description": "Firefox-based web browser", "Keywords": ["browser"], "Popularity": 3}]}),
    }
    e = lookup(ArchSource(), routes, "floorp")
    assert e.matched_name == "floorp-bin"
    assert e.match == 1.0
    assert e.tags == ("browser",)


def wikidata_routes(search_results):
    def handler(request):
        action = request.url.params["action"]
        if action == "wbsearchentities":
            return J(200, json={"search": search_results})
        if request.url.params["props"] == "descriptions|claims":
            return J(200, json={"entities": {"Q41242": {"descriptions": {"en": {"value": "web browser"}}, "claims": {
                "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q6368"}}}}]}}}})
        return J(200, json={"entities": {"Q6368": {"labels": {"en": {"value": "web browser"}}}}})
    return {("GET", "https://www.wikidata.org/w/api.php"): handler}


def test_wikidata_skips_items_that_are_not_software():
    routes = wikidata_routes([
        {"id": "Q1344", "label": "opera", "description": "artform combining sung text and musical score"},
        {"id": "Q41242", "label": "Opera", "description": "web browser developed by Opera Software"},
    ])
    e = lookup(WikidataSource(), routes, "opera")
    assert e.url.endswith("Q41242")
    assert e.tags == ("web browser",)


def test_wikidata_accepts_the_alternative_name_it_matched():
    routes = wikidata_routes([
        {"id": "Q41242", "label": "Visual Studio Code", "description": "source code editor developed by Microsoft",
         "match": {"type": "alias", "language": "en", "text": "VS Code"}, "aliases": ["VS Code"]},
    ])
    e = lookup(WikidataSource(), routes, "VS Code")
    assert e.matched_name == "Visual Studio Code"
    assert e.match == 1.0


def test_wikidata_prefers_the_first_item_on_a_tie():
    routes = wikidata_routes([
        {"id": "Q41242", "label": "Google Chrome", "description": "web browser by Google",
         "match": {"type": "alias", "language": "en", "text": "Chrome"}},
        {"id": "Q1069930", "label": "Chrome", "description": "2003 first-person shooter video game",
         "match": {"type": "label", "language": "en", "text": "Chrome"}},
    ])
    e = lookup(WikidataSource(), routes, "chrome")
    assert e.matched_name == "Google Chrome"


def test_wikidata_ignores_alternative_names_of_things_that_are_not_clearly_software():
    routes = wikidata_routes([
        {"id": "Q1", "label": "mail carrier", "description": "employee of the post office or postal service",
         "match": {"type": "alias", "language": "en", "text": "postman"}},
        {"id": "Q41242", "label": "Postman", "description": "API development platform",
         "match": {"type": "label", "language": "en", "text": "Postman"}},
    ])
    e = lookup(WikidataSource(), routes, "postman")
    assert e.matched_name == "Postman"


def test_github_needs_exact_name_and_stars():
    routes = {("GET", "https://api.github.com/search/repositories"): J(200, json={"items": [
        {"name": "spotify-api", "full_name": "x/spotify-api", "stargazers_count": 9000, "description": "wrapper"},
        {"name": "Bulk-Crap-Uninstaller", "full_name": "Klocman/Bulk-Crap-Uninstaller", "stargazers_count": 15000,
         "description": "Remove large amounts of unwanted applications quickly.", "topics": ["uninstaller"]},
    ]})}
    e = lookup(GithubSource(), routes, "bulk crap uninstaller")
    assert e.matched_name == "Klocman/Bulk-Crap-Uninstaller"
    assert lookup(GithubSource(), routes, "spotify") is None


def test_github_star_threshold_and_most_starred_wins():
    def search(*repos):
        items = [{"name": name, "full_name": full, "stargazers_count": stars, "description": f"{full} tool"}
                 for full, name, stars in repos]
        return {("GET", "https://api.github.com/search/repositories"): J(200, json={"items": items})}

    assert lookup(GithubSource(), search(("a/msteams", "msteams", 99)), "msteams") is None
    e = lookup(GithubSource(), search(("joular/joularjx", "joularjx", 100)), "JoularJX")
    assert e.matched_name == "joular/joularjx"
    e = lookup(GithubSource(), search(("small/tool", "tool", 150), ("big/tool", "Tool", 20000), ("mid/tool", "tool", 900)), "tool")
    assert e.matched_name == "big/tool"


def test_github_searches_a_multi_word_name_again_as_one_word():
    searched = []

    def respond(request):
        q = request.url.params["q"]
        searched.append(q)
        items = [{"name": "lazydocker", "full_name": "x/lazydocker", "stargazers_count": 500,
                  "description": "terminal UI for docker"}] if q == "lazydocker in:name" else []
        return J(200, json={"items": items})

    routes = {("GET", "https://api.github.com/search/repositories"): respond}
    e = lookup(GithubSource(), routes, "Lazy Docker")
    assert e.matched_name == "x/lazydocker"
    assert searched == ["Lazy Docker in:name", "lazydocker in:name"]
    searched.clear()
    assert lookup(GithubSource(), routes, "Nothing") is None
    assert searched == ["Nothing in:name"]  # one word: no second search


def test_network_errors_are_failures_not_nothing_found():
    def fail(request):
        raise httpx.ConnectError("offline", request=request)

    with pytest.raises(SourceFailure):
        lookup(FlathubSource(), {("POST", "https://flathub.org"): fail}, "gimp")
    with pytest.raises(SourceFailure):  # refused
        lookup(AppleSource(), {("GET", "https://itunes.apple.com"): J(403)}, "gimp")
    with pytest.raises(SourceFailure):  # unexpected reply
        lookup(AppleSource(), {("GET", "https://itunes.apple.com"): J(200, text="<html>")}, "gimp")
    # "Not found" is not a failure, however the service says it.
    assert lookup(FedoraSource(), {("GET", "https://mdapi.fedoraproject.org"): J(404)}, "nothing") is None
    assert lookup(FedoraSource(), {("GET", "https://mdapi.fedoraproject.org"): J(400, text="400: Bad Request")},
                  "nothing") is None  # what mdapi really answers


def test_busy_services_are_retried_once_and_then_paced(monkeypatch):
    monkeypatch.setattr(base, "_retry_wait", lambda retry_after, interval: 0)
    monkeypatch.setattr(AppleSource, "_limiter", base.RateLimiter())
    calls = []

    def busy_once(request):
        calls.append(1)
        return J(429, headers={"Retry-After": "1"}) if len(calls) == 1 else J(200, json={"results": []})

    assert lookup(AppleSource(), {("GET", "https://itunes.apple.com"): busy_once}, "gimp") is None
    assert len(calls) == 2
    assert AppleSource._limiter.throttled  # from now on, about 20 searches a minute

    calls.clear()
    with pytest.raises(SourceFailure):
        lookup(AppleSource(), {("GET", "https://itunes.apple.com"): lambda r: calls.append(1) or J(503)}, "gimp")
    assert len(calls) == 2


def test_refused_connections_are_retried_once(monkeypatch):
    monkeypatch.setattr(AppleSource, "_limiter", base.RateLimiter())
    calls = []

    def refused_once(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("refused", request=request)
        return J(200, json={"results": []})

    assert lookup(AppleSource(), {("GET", "https://itunes.apple.com"): refused_once}, "gimp") is None
    assert len(calls) == 2 and AppleSource._limiter.throttled


def test_each_source_says_busy_and_not_found_its_own_way(monkeypatch):
    monkeypatch.setattr(base, "_retry_wait", lambda retry_after, interval: 0)
    calls = []

    def forbidden_once(request):
        calls.append(1)
        return J(403) if len(calls) == 1 else J(200, json={"productsList": []})

    assert lookup(MicrosoftStoreSource(), {("GET", "https://apps.microsoft.com"): forbidden_once}, "x") is None
    assert len(calls) == 2  # the Microsoft Store's 403 means "too many requests"
    gog_bug = {("GET", "https://catalog.gog.com"): J(400, json=["Something went wrong. Error Id is 6b0a"])}
    assert lookup(GogSource(), gog_bug, "Weather Underground") is None


def test_a_busy_service_is_paced_until_it_has_been_quiet_for_a_while(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(base.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(MicrosoftStoreSource, "_limiter", base.RateLimiter(recovery=60.0))
    store, limiter = MicrosoftStoreSource(), MicrosoftStoreSource._limiter
    assert REAL_REQUEST_INTERVAL(store) == 1.0  # its steady pace
    limiter.slow_down()
    assert REAL_REQUEST_INTERVAL(store) == 3.0
    now[0] += 59
    assert limiter.throttled
    limiter.slow_down()  # busy again: another minute
    now[0] += 59
    assert limiter.throttled
    now[0] += 2
    assert not limiter.throttled  # a quiet minute: back to the steady pace
    assert REAL_REQUEST_INTERVAL(store) == 1.0


def test_retry_wait():
    assert base._retry_wait("3", 0.0) == 3.0
    assert base._retry_wait("600", 0.0) == 10.0  # never more than 10 s
    assert base._retry_wait(None, 6.5) == 6.5
    assert base._retry_wait("Wed, 21 Oct 2026 07:28:00 GMT", 0.0) == 2.0


def test_rate_limiter_spaces_requests_across_threads():
    limiter = base.RateLimiter()
    times = []

    def one():
        asyncio.run(limiter.wait(0.2))
        times.append(time.monotonic())

    threads = [threading.Thread(target=one) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    times.sort()
    assert times[1] - times[0] >= 0.15 and times[2] - times[1] >= 0.15


def test_huge_replies_are_refused():
    routes = {("GET", "https://itunes.apple.com"): J(200, content=b"x" * (base._MAX_BODY + 1))}
    with pytest.raises(SourceFailure):
        lookup(AppleSource(), routes, "gimp")


def test_itch_does_not_follow_redirects_off_itch():
    routes = {
        ("GET", "https://itch.io/search"): J(200, text=ITCH_SEARCH),
        ("GET", "https://anuke.itch.io/mindustry"): J(302, headers={"Location": "https://tracker.example/x"}),
        ("GET", "https://tracker.example"): J(200, text=ITCH_PAGE.replace("factory", "tracked")),
    }
    e = lookup(ItchSource(), routes, "mindustry")
    assert e.tags == ("Strategy",) and e.texts == ()  # the search page's genre only


def test_debian_search_needs_a_close_name():
    routes = {
        ("GET", "https://packages.debian.org/stable/signal"): J(404),
        ("GET", "https://packages.debian.org/search"): J(200, text=(
            '<div id="psearchres"><h3>Package signal-estimator</h3></div>')),
    }
    assert lookup(DebianSource(), routes, "Signal") is None  # an audio tool, not the messenger


def test_debian_keeps_package_managers_descriptions():
    page = DEBIAN_PAGE.replace("GIMP lets you draw, paint, edit images.",
                               "Synaptic is a graphical package management tool. This package contains the docs.")
    _, texts = DebianSource.parse_page(page)
    assert texts[1] == "Synaptic is a graphical package management tool."


def test_aur_searches_package_style_names():
    searched = []

    def respond(request):
        searched.append(request.url.params["arg"])
        found = request.url.params["arg"] == "visual-studio-code"
        return J(200, json={"results": [
            {"Name": "visual-studio-code-bin", "Description": "Visual Studio Code (vscode)", "Popularity": 9}] if found else []})

    routes = {
        ("GET", "https://archlinux.org/packages/search/json/"): J(200, json={"results": []}),
        ("GET", "https://aur.archlinux.org/rpc/v5/search"): respond,
    }
    e = lookup(ArchSource(), routes, "Visual Studio Code")
    assert e.matched_name == "visual-studio-code-bin"
    assert searched == ["visual-studio-code"]


def test_registry():
    assert len(SOURCES) == 12
    assert [s.name for s in build_sources(["Steam", "debian"])] == ["steam", "debian"]
    assert "ubuntu" not in SOURCES and "myabandonware" not in SOURCES


class _Fake(Source):
    def __init__(self, name, result, last_resort=False):
        self.name, self.label, self.result, self.last_resort, self.called = name, name, result, last_resort, False

    async def search(self, client, query):
        self.called = True
        return self.result


def test_last_resort_only_when_nothing_found():
    async def go(primary_result):
        resolver = Resolver([])
        primary = _Fake("flathub", primary_result)
        backup = _Fake("github", ev("github"), last_resort=True)
        resolver.sources = [primary, backup]
        async with mock_client({}) as client:
            found = await resolver.resolve(client, "app")
        return found, backup.called

    found, backup_called = run(go(ev("flathub")))
    assert [e.source for e in found.evidence] == ["flathub"] and not backup_called
    found, backup_called = run(go(None))
    assert [e.source for e in found.evidence] == ["github"] and backup_called


class _Broken(_Fake):
    async def search(self, client, query):
        self.called = True
        raise SourceFailure("offline")


def test_resolver_tells_failures_from_nothing_found():
    async def go(*sources):
        resolver = Resolver([])
        resolver.sources = list(sources)
        messages = []
        async with mock_client({}) as client:
            found = await resolver.resolve(client, "app", lambda s, e, failure: messages.append((s.name, failure)))
        return found, messages

    found, messages = run(go(_Broken("apple", None), _Fake("flathub", None), _Broken("github", None, last_resort=True)))
    assert found.failed == ["apple", "github"] and found.asked == 3 and not found.unreachable
    assert ("apple", "offline") in messages and ("flathub", None) in messages

    found, _ = run(go(_Broken("apple", None), _Broken("github", None, last_resort=True)))
    assert found.unreachable  # offline: every source asked failed
