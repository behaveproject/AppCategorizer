# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Result types returned by the library."""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Evidence:
    """What one metadata source found for an app."""

    source: str
    matched_name: str
    match: float
    tags: tuple[str, ...] = ()
    texts: tuple[str, ...] = ()
    url: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Evidence":
        return cls(
            source=data["source"],
            matched_name=data.get("matched_name", ""),
            match=float(data.get("match", 0.0)),
            tags=tuple(data.get("tags", ())),
            texts=tuple(data.get("texts", ())),
            url=data.get("url"),
        )


@dataclass(frozen=True)
class Vote:
    """How one source (or source group, e.g. ``linux``) voted."""

    source: str
    category: str
    weight: float
    method: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Vote":
        return cls(data["source"], data["category"], float(data["weight"]), data["method"])


@dataclass(frozen=True)
class Result:
    """The outcome of categorizing one app name."""

    name: str
    category: str
    confidence: float
    mode: str
    scores: dict[str, float] = field(default_factory=dict)
    votes: tuple[Vote, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    cached: bool = False
    error: str | None = None
    # Sources that could not answer (network error, timeout, refusal): the
    # result may be incomplete, so it is only cached for a day.
    failed_sources: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["votes"] = [asdict(v) for v in self.votes]
        data["evidence"] = [asdict(e) for e in self.evidence]
        data["failed_sources"] = list(self.failed_sources)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Result":
        return cls(
            name=data["name"],
            category=data["category"],
            confidence=float(data.get("confidence", 0.0)),
            mode=data.get("mode", ""),
            scores=dict(data.get("scores", {})),
            votes=tuple(Vote.from_dict(v) for v in data.get("votes", ())),
            evidence=tuple(Evidence.from_dict(e) for e in data.get("evidence", ())),
            cached=bool(data.get("cached", False)),
            error=data.get("error"),
            failed_sources=tuple(data.get("failed_sources", ())),
        )
