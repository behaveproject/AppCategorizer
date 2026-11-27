# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Check how well local mode categorizes the labelled app lists in tools/eval/.

    python tools/evaluate.py              look every app up live, save the evidence, score it
    python tools/evaluate.py --offline    score the saved evidence again (no network), e.g.
                                          after changing the scoring or the categories' texts

Each list is a JSON object ``{"app name": "expected category"}``; ``"Others"``
means the app fits none of the default categories. Evidence is saved under
``tools/eval/.evidence/`` (not committed: it holds the stores' own texts).
"""

import argparse
import json
import logging
import sys
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))

from appcategorizer import Categorizer  # noqa: E402
from appcategorizer.categories import DEFAULT_CATEGORIES  # noqa: E402
from appcategorizer.results import Evidence  # noqa: E402
from appcategorizer.scoring import LocalScorer  # noqa: E402

EVAL = ROOT / "eval"


class _Failures(logging.Handler):
    """Collects the resolver's "<source> could not answer for <name>: <reason>" messages."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.reasons: Counter[tuple[str, str]] = Counter()

    def emit(self, record: logging.LogRecord) -> None:
        if record.msg.startswith("%s could not answer"):
            source, _, reason = record.args
            # "HTTP 429 from https://..." -> "HTTP 429"; "ReadTimeout for https://..." -> "ReadTimeout"
            self.reasons[(source, reason.split(" from ")[0].split(" for ")[0])] += 1


def fetch(names: list[str], concurrency: int) -> tuple[dict[str, list[dict]], dict[str, str]]:
    """Live lookups (no cache). Returns saved evidence and per-app problems."""
    evidence, problems = {}, {}
    failures = _Failures()
    resolver_log = logging.getLogger("appcategorizer.resolver")
    resolver_log.addHandler(failures)
    resolver_log.setLevel(logging.DEBUG)
    try:
        with Categorizer(cache=False) as categorizer:
            for result in categorizer.categorize_many(names, concurrency=concurrency):
                evidence[result.name] = [asdict(e) for e in result.evidence]
                if result.error or result.failed_sources:
                    problems[result.name] = result.error or f"no answer from {', '.join(result.failed_sources)}"
    finally:
        resolver_log.removeHandler(failures)
    for (source, reason), count in failures.reasons.most_common():
        print(f"    {source} failed {count}x: {reason}")
    return evidence, problems


def score(scorer: LocalScorer, apps: dict[str, str], evidence: dict[str, list[dict]]) -> tuple[int, list[str], list[str]]:
    correct, misses, empty = 0, [], []
    for name, expected in apps.items():
        items = [Evidence.from_dict(e) for e in evidence.get(name, [])]
        if not items:
            empty.append(name)
        category, confidence, _, _ = scorer.score(items)
        if category == expected:
            correct += 1
        else:
            misses.append(f"{name} -> {category} ({confidence:.2f}), expected {expected}")
    return correct, misses, empty


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("lists", nargs="*", type=Path, help="lists to check (default: every tools/eval/*.json)")
    parser.add_argument("--offline", action="store_true", help="score the saved evidence again, without the network")
    parser.add_argument("--evidence", type=Path, default=EVAL / ".evidence" / "latest", help="where evidence is saved and read")
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()

    lists = args.lists or sorted(EVAL.glob("*.json"))
    scorer = LocalScorer(DEFAULT_CATEGORIES)
    args.evidence.mkdir(parents=True, exist_ok=True)
    for path in lists:
        apps = json.loads(path.read_text(encoding="utf-8"))
        saved = args.evidence / path.name
        if args.offline:
            if not saved.exists():
                print(f"{path.stem}: no saved evidence in {args.evidence}; run without --offline first")
                continue
            evidence, problems = json.loads(saved.read_text(encoding="utf-8")), {}
        else:
            started = time.perf_counter()
            evidence, problems = fetch(list(apps), args.concurrency)
            saved.write_text(json.dumps(evidence, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{path.stem}: looked up {len(apps)} apps in {time.perf_counter() - started:.0f} s")

        correct, misses, empty = score(scorer, apps, evidence)
        print(f"{path.stem}: {correct}/{len(apps)} ({correct / len(apps):.0%})")
        for line in misses:
            print(f"    miss: {line}")
        if empty:
            print(f"    nothing found: {', '.join(empty)}")
        for name, problem in problems.items():
            print(f"    problem: {name}: {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
