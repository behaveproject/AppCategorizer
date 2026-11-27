# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

import pytest

from appcategorizer.cache import ResultCache
from appcategorizer.matching import (
    MIN_MATCH, STRICT_MATCH, best_match, clean_app_name, match_score, normalize, package_names,
)


@pytest.mark.parametrize("raw, expected", [
    ("gimp.exe", "gimp"),
    ("Visual_Studio_Code", "Visual Studio Code"),
    ("7-Zip", "7 Zip"),
    ("  Firefox.dmg ", "Firefox"),
    ("Code::Blocks", "Code::Blocks"),
    ("gimp-2.10.exe", "gimp"),
    ("Firefox Setup 120.0.exe", "Firefox"),
    ("vlc-3.0.20-win64.exe", "vlc"),
    ("python-3.12.1-amd64.exe", "python"),
    ("Git-2.47.1-64-bit.exe", "Git 64 bit"),
    ("Office 365", "Office 365"),
    ("0 A.D.", "0 A.D."),
    ("Setup Factory", "Setup Factory"),  # the first word always stays
    ("v1.2", "v1.2"),
    ("7-Zip 23.01 (x64)", "7 Zip"),
    ("Paint.NET [beta]", "Paint.NET"),
    ("Mozilla Firefox (x64 en-US)", "Mozilla Firefox"),
    ("(beta)", "(beta)"),  # nothing else left: keep it
])
def test_clean_app_name(raw, expected):
    assert clean_app_name(raw) == expected


@pytest.mark.parametrize("query, candidate", [
    ("gimp", "GIMP"),
    ("pale moon", "PaleMoon"),
    ("rocket.chat", "Rocket.Chat"),
    ("xournal++", "Xournal++"),
    ("0 A.D.", "0 A.D."),
])
def test_same_name_scores_one(query, candidate):
    assert match_score(query, candidate) == 1.0


@pytest.mark.parametrize("query, candidate", [
    ("vlc", "VLC media player"),
    ("firefox", "firefox-esr"),
    ("microsoft word", "Word"),
    ("google chrome", "Chrome"),
])
def test_generic_extra_words_still_match_strictly(query, candidate):
    assert match_score(query, candidate) >= STRICT_MATCH


@pytest.mark.parametrize("query, candidate", [
    ("audacity", "Audacious"),     # different apps with similar names
    ("code", "CodeCombat"),
    ("zoom", "jquery zoom plugin"),
    ("go", "Go to market"),
    ("visual studio code", "Visual Studio"),
    ("visual studio code", "Code"),
])
def test_different_products_are_rejected(query, candidate):
    assert match_score(query, candidate) < MIN_MATCH


def test_subtitles_are_ignored_for_store_titles():
    assert best_match("spotify", ["Spotify - Music and Podcasts"]) == 1.0
    assert best_match("slack", ["Slack: Team Communication"]) == 1.0


def test_extra_words_are_a_weaker_match_than_exact():
    assert MIN_MATCH <= match_score("spotify", "spotify downloader") < STRICT_MATCH


def test_package_names():
    assert package_names("Visual Studio Code") == ["visual-studio-code", "visualstudiocode"]
    assert package_names("gimp") == ["gimp"]
    assert package_names("Xournal++") == ["xournalpp"]  # not "xournal", an older, different program
    assert package_names("Disney+") == ["disney"]


@pytest.mark.parametrize("name", ["微信", "Яндекс Браузер", "カカオトーク", "ガレージバンド", "Блокнот"])
def test_names_in_any_script_match_themselves(name):
    assert match_score(name, name) == 1.0
    assert normalize(name)  # nothing is dropped


def test_letters_of_other_scripts_are_not_dropped():
    assert match_score("QQ音乐", "QQ") < MIN_MATCH  # QQ Music is not the QQ messenger
    assert normalize("ガム") != normalize("カム")  # the voiced mark makes another letter
    assert normalize("Йота") != normalize("Иота")
    assert normalize("Café Ñandú") == "cafe nandu"  # accents on Latin letters still go


def test_cache_keys_ignore_case_and_spacing_but_not_letters():
    key = ResultCache.key
    assert key("GIMP", "s") == key(" gimp ", "s") == key("Gimp", "s")
    assert key("微信", "s") != key("钉钉", "s")
    assert key("QQ音乐", "s") != key("QQ", "s")
