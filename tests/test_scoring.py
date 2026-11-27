# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

import numpy as np
import pytest

from appcategorizer.categories import DEFAULT_CATEGORIES, OTHERS, Category, resolve_categories
from appcategorizer.results import Evidence
from appcategorizer.scoring import LocalScorer
from appcategorizer.tags import split_tags

from helpers import KeywordEncoder, ev


@pytest.fixture
def scorer():
    return LocalScorer(DEFAULT_CATEGORIES, encoder=KeywordEncoder())


def test_no_evidence_is_others(scorer):
    assert scorer.score([]) == (OTHERS, 0.0, {}, ())


def test_sources_agreeing_win_with_full_confidence(scorer):
    category, confidence, scores, votes = scorer.score([
        ev("flathub", tags=["WebBrowser"], texts=["Fast web browser"]),
        ev("wikidata", tags=["web browser"], texts=["web browser by Mozilla"]),
    ])
    assert category == Category.INTERNET_BROWSERS
    assert confidence == 1.0
    assert max(scores, key=scores.get) == Category.INTERNET_BROWSERS
    assert {v.source for v in votes} == {"flathub", "wikidata"}


def test_linux_sources_share_one_vote(scorer):
    _, _, _, votes = scorer.score([
        ev("debian", texts=["photo editor"]),
        ev("fedora", texts=["photo editor"]),
        ev("arch", texts=["photo editor"]),
        ev("flathub", texts=["web browser"]),
    ])
    assert sorted(v.source for v in votes) == ["flathub", "linux"]


def test_weak_name_matches_count_less(scorer):
    category, *_ = scorer.score([
        ev("flathub", match=1.0, texts=["photo editor"]),
        ev("apple", match=0.6, texts=["video game"]),
    ])
    assert category == Category.MEDIA_CREATION


def test_game_stores_count_less_than_app_stores(scorer):
    category, *_ = scorer.score([
        ev("flathub", texts=["spreadsheet"]),
        ev("steam", tags=["Indie"]),
    ])
    assert category == Category.PRODUCTIVITY


def test_generic_labels_alone_do_not_vote(scorer):
    _, _, _, votes = scorer.score([ev("wikidata", tags=["free software", "application"])])
    assert votes == ()


def test_low_total_weight_lowers_confidence(scorer):
    _, confidence, _, _ = scorer.score([ev("flathub", match=0.6, texts=["photo editor"])])
    assert confidence == pytest.approx(0.3)


def test_custom_categories_use_the_model_for_labels_too():
    categories = {"Browsers": "web browser", "Games": "video game"}
    scorer = LocalScorer(categories, encoder=KeywordEncoder())
    assert not scorer.use_tags
    category, *_ = scorer.score([ev("steam", tags=["video game"])])
    assert category == "Games"


def test_split_tags():
    shares, leftover = split_tags(["WebBrowser", "Network", "free software", "Privacy"])
    assert shares == {Category.INTERNET_BROWSERS: 1.0}
    assert leftover == ["Privacy"]


def test_resolve_categories():
    assert resolve_categories(None) == DEFAULT_CATEGORIES
    assert resolve_categories(["A", "B", "Others"]) == {"A": "A", "B": "B"}
    with pytest.raises(ValueError):
        resolve_categories(["only one"])
    with pytest.raises(TypeError):
        resolve_categories("A,B")


def test_everyday_services_are_others_with_the_bundled_model():
    scorer = LocalScorer(DEFAULT_CATEGORIES)
    weather = [Evidence("apple", "AccuWeather", 1.0, (), ("Weather forecast with radar maps and severe weather alerts",)),
               Evidence("microsoft", "AccuWeather", 1.0, (), ("Local weather forecasts, hourly and daily",))]
    assert scorer.score(weather)[0] == OTHERS
    editor = [Evidence("flathub", "GIMP", 1.0, (), ("Create images and edit photographs",))]
    assert scorer.score(editor)[0] == Category.MEDIA_CREATION
    # A store label naming a category always wins over the description.
    labelled = [Evidence("flathub", "Weather Game", 1.0, ("Game",), ("Weather forecast",))]
    assert scorer.score(labelled)[0] == Category.ENTERTAINMENT
    # Custom categories (or another encoder) never use the Others description.
    assert LocalScorer({"A": "a", "B": "b"}).others_margin is None


def test_bundled_model_matches_reference_scores():
    """The int8 numpy model reproduces sentence-transformers' published similarities."""
    from appcategorizer.encoder import get_encoder

    encoder = get_encoder()
    pairs = [
        ("The cat sits outside", "The cat plays in the garden", 0.6788),
        ("A man is playing guitar", "A woman watches TV", -0.0327),
        ("The new movie is awesome", "The new movie is so great", 0.8939),
    ]
    left = encoder.encode([a for a, _, _ in pairs])
    right = encoder.encode([b for _, b, _ in pairs])
    for (_, _, expected), a, b in zip(pairs, left, right):
        assert float(a @ b) == pytest.approx(expected, abs=0.005)
    assert np.allclose(np.linalg.norm(left, axis=1), 1.0, atol=1e-5)
