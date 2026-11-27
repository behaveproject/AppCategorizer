# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Local classification: turn the sources' evidence into one category.

Each source (or source group) produces a score per category:

* known store labels (Flathub ``WebBrowser``, Steam ``Indie``...) add a fixed
  bonus to their category (default categories only, see ``tags.py``);
* descriptions and remaining labels are embedded with the bundled model and
  compared with each category's description.

Each source's scores are turned into shares that add up to 1 (a softmax), so
every source has the same say whether its evidence was labels or text. Shares
are summed with weights ``source weight x name-match score``; sources in a
group (Linux repositories, game stores) are averaged into one vote first. The
category with the largest total wins, and ``scores`` in the result is that
total divided by the total weight (so it also adds up to 1).
"""

import threading
import weakref
from collections.abc import Mapping

import numpy as np

from .categories import DEFAULT_CATEGORIES, OTHERS, is_default
from .results import Evidence, Vote
from .sources import SOURCES
from .tags import split_tags

# Category description vectors, per encoder and set of descriptions.
_category_vectors: "weakref.WeakKeyDictionary[object, dict[tuple[str, ...], np.ndarray]]" = weakref.WeakKeyDictionary()
_vectors_lock = threading.Lock()

# Bonus for a category named by a store label, and how sharply each source's
# scores are turned into shares. Tuned on two labelled app lists (125 apps);
# results change by at most one or two apps across nearby values.
TAG_STRENGTH = 0.2
VOTE_TEMPERATURE = 0.1
# Below this much total weight (about two good sources) confidence is scaled down.
FULL_CONFIDENCE_WEIGHT = 2.0
# What "Others" covers next to the default categories: the everyday services
# none of them describes. A source whose labels name no category votes Others
# when its text is closer to this description than to every category's, by
# more than OTHERS_MARGIN. Tuned on the labelled lists in tools/eval/, for the
# bundled model and the default categories only.
OTHERS_DESCRIPTION = (
    "Everyday services and lifestyle apps: weather forecast, banking, payments, investing and "
    "cryptocurrency, online shopping and marketplaces, food delivery and restaurants, taxis, "
    "public transport, maps and navigation, travel, flights and hotel booking, health, fitness, "
    "sports and meditation, education, language learning and science"
)
# Between -0.02 and 0.02 the two app lists keep all their correct answers and
# 25 of 33 apps that fit no category come out Others; the first wrong Others
# (Docker) appears at -0.04. Three different wordings of the description gave
# about the same results.
OTHERS_MARGIN = 0.02


class LocalScorer:
    def __init__(self, categories: Mapping[str, str], encoder=None, others_margin: float | None = None):
        self.categories = dict(categories)
        self.names = list(self.categories)
        self.use_tags = is_default(self.categories)
        self._encoder = encoder
        self._category_vectors: np.ndarray | None = None
        if others_margin is None and encoder is None and self.categories == DEFAULT_CATEGORIES:
            others_margin = OTHERS_MARGIN
        self.others_margin = others_margin  # None: the model never votes Others

    @property
    def encoder(self):
        if self._encoder is None:
            from .encoder import get_encoder

            self._encoder = get_encoder()
        return self._encoder

    def _category_matrix(self) -> np.ndarray:
        if self._category_vectors is None:
            # Shared by every scorer in the process: a new Categorizer, a
            # one-off categorize() or a GUI settings change doesn't re-encode.
            texts = tuple(self.categories.values())
            if self.others_margin is not None:
                texts += (OTHERS_DESCRIPTION,)  # the last row
            encoder = self.encoder
            with _vectors_lock:
                known = _category_vectors.setdefault(encoder, {})
                if texts not in known:
                    known[texts] = encoder.encode(list(texts))
                self._category_vectors = known[texts]
        return self._category_vectors

    def score(self, evidence: list[Evidence]) -> tuple[str, float, dict[str, float], tuple[Vote, ...]]:
        """Return (category, confidence, mean scores, votes)."""
        return self.combine(self.unit_votes(evidence))

    def unit_votes(self, evidence: list[Evidence]) -> list[tuple[str, np.ndarray, float, str, float | None]]:
        """One (source or group, score vector, weight, method, lead) per voting unit.

        ``lead`` is how much closer the unit's text is to the Others description
        than to the best category's, or None (a store label named a category,
        or Others is not in use).
        """
        n = len(self.names)
        kept, vectors, weights, methods, model_texts, model_rows = [], [], [], [], [], []
        for item in evidence:
            vector = np.zeros(n, np.float32)
            method = []
            tags = list(item.tags)
            if self.use_tags:
                shares, tags = split_tags(tags)
                if shares:
                    onehot = np.array([shares.get(name, 0.0) for name in self.names], np.float32)
                    vector += TAG_STRENGTH * (onehot - onehot.mean())
                    method.append("tags")
            text = ". ".join([*tags, *item.texts]).strip()
            if text:
                model_rows.append(len(vectors))
                model_texts.append(text)
                method.append("model")
            if not method:
                continue  # only generic labels: nothing to vote with
            source = SOURCES.get(item.source)
            kept.append(item)
            weights.append((source.weight if source else 1.0) * item.match)
            vectors.append(vector)
            methods.append("+".join(method))

        leads: list[float | None] = [None] * len(vectors)
        if model_texts:
            sims = self.encoder.encode(model_texts) @ self._category_matrix().T
            for row, sim in zip(model_rows, sims):
                categories = sim[:n]
                vectors[row] += categories - categories.mean()
                if self.others_margin is not None:
                    leads[row] = float(sim[n] - categories.max())

        # Sources in a group (Debian/Fedora/Arch) count as one vote.
        units: dict[str, list[int]] = {}
        for i, item in enumerate(kept):
            source = SOURCES.get(item.source)
            key = (source.group if source and source.group else None) or item.source
            units.setdefault(key, []).append(i)

        out = []
        for key, members in units.items():
            member_weights = np.array([weights[i] for i in members], np.float32)
            if member_weights.sum() <= 0:
                continue
            vector = sum(vectors[i] * weights[i] for i in members) / member_weights.sum()
            method = "+".join(sorted({m for i in members for m in methods[i].split("+") if m}))
            with_text = [i for i in members if leads[i] is not None]
            lead = None
            if with_text and "tags" not in method:
                lead = sum(leads[i] * weights[i] for i in with_text) / max(sum(weights[i] for i in with_text), 1e-9)
            out.append((key, vector, float(member_weights.max()), method, lead))
        return out

    def combine(self, units: list[tuple[str, np.ndarray, float, str, float | None]]) -> tuple[str, float, dict[str, float], tuple[Vote, ...]]:
        n = len(self.names)
        total = np.zeros(n + 1, np.float32)  # the last slot is Others
        votes = []
        for key, vector, weight, method, lead in units:
            if self.others_margin is not None and lead is not None and lead > self.others_margin:
                # The text is about none of the categories: a vote for Others.
                total[n] += weight
                votes.append(Vote(key, OTHERS, round(weight, 3), method))
                continue
            # Shares that add up to 1, so a source counts by its weight and how
            # clear-cut its answer is, not by the size of its raw scores.
            z = vector / VOTE_TEMPERATURE
            shares = np.exp(z - z.max())
            total[:n] += weight * shares / shares.sum()
            votes.append(Vote(key, self.names[int(np.argmax(vector))], round(weight, 3), method))

        total_weight = sum(v.weight for v in votes)
        if total_weight <= 0:
            return OTHERS, 0.0, {}, tuple(votes)

        best = int(np.argmax(total))
        winner = OTHERS if best == n else self.names[best]
        agreement = sum(v.weight for v in votes if v.category == winner) / total_weight
        confidence = agreement * min(1.0, total_weight / FULL_CONFIDENCE_WEIGHT)
        mean = total / total_weight
        scores = {name: round(float(s), 4) for name, s in zip(self.names, mean[:n])}
        if total[n] > 0:
            scores[OTHERS] = round(float(mean[n]), 4)
        return winner, round(confidence, 3), scores, tuple(votes)
