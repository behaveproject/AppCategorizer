# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""On-disk cache of results (SQLite in the user cache folder)."""

import json
import logging
import sqlite3
import threading
import time
import unicodedata
from dataclasses import replace
from pathlib import Path

from platformdirs import user_cache_dir

from .results import Result

logger = logging.getLogger(__name__)

DEFAULT_TTL_DAYS = 30
INCOMPLETE_TTL_DAYS = 1  # for results some sources could not answer for


def default_cache_path() -> Path:
    return Path(user_cache_dir("appcategorizer", appauthor=False)) / "results.sqlite3"


class ResultCache:
    """Results remembered on disk for ``ttl_days``.

    The cache only saves time: if its file cannot be used (corrupt, locked,
    read-only folder), it logs a warning and switches itself off instead of
    making every lookup fail.
    """

    def __init__(self, path: str | Path | None = None, ttl_days: float = DEFAULT_TTL_DAYS):
        self.path = Path(path) if path else default_cache_path()
        self.ttl = ttl_days * 86400
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._off = False

    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=5)
            try:
                conn.execute("CREATE TABLE IF NOT EXISTS results (key TEXT PRIMARY KEY, created REAL, data TEXT)")
                # Rows are otherwise only removed when they are read again.
                conn.execute("DELETE FROM results WHERE created < ?", (time.time() - self.ttl,))
                conn.commit()
            except sqlite3.Error:
                conn.close()
                raise
            self._conn = conn
        return self._conn

    def _switch_off(self, exc: Exception) -> None:
        if not self._off:
            logger.warning("Not using the result cache %s: %s: %s", self.path, type(exc).__name__, exc)
        self._off = True

    @staticmethod
    def key(name: str, signature: str) -> str:
        # Case and spacing don't matter ("GIMP" = "gimp"), but every letter does:
        # "微信" and "钉钉" are different apps.
        folded = " ".join(unicodedata.normalize("NFKC", name).casefold().split())
        return f"{signature}|{folded}"

    def get(self, key: str) -> Result | None:
        if self._off:
            return None
        with self._lock:
            try:
                row = self._db().execute("SELECT created, data FROM results WHERE key = ?", (key,)).fetchone()
                if row is None:
                    return None
                created, data = row
                try:
                    result = Result.from_dict(json.loads(data))
                except (ValueError, KeyError, TypeError):  # an unreadable row is just a miss
                    result = None
                ttl = self.ttl
                if result is not None and result.failed_sources:
                    ttl = min(ttl, INCOMPLETE_TTL_DAYS * 86400)
                if result is None or time.time() - created > ttl:
                    self._db().execute("DELETE FROM results WHERE key = ?", (key,))
                    self._db().commit()
                    return None
            except (sqlite3.Error, OSError) as exc:
                self._switch_off(exc)
                return None
        return replace(result, cached=True)

    def put(self, key: str, result: Result) -> None:
        if self._off:
            return
        data = json.dumps({**result.to_dict(), "cached": False})
        with self._lock:
            try:
                self._db().execute("INSERT OR REPLACE INTO results VALUES (?, ?, ?)", (key, time.time(), data))
                self._db().commit()
            except (sqlite3.Error, OSError) as exc:
                self._switch_off(exc)

    def clear(self) -> int:
        """Delete every cached result; returns how many there were.

        A corrupt cache file is deleted. Raises ``sqlite3.OperationalError`` if
        the file is locked by another program.
        """
        with self._lock:
            if not self.path.exists():
                return 0
            try:
                count = self._db().execute("DELETE FROM results").rowcount
                self._db().commit()
            except sqlite3.OperationalError:  # locked or read-only: say so
                raise
            except sqlite3.DatabaseError:  # "file is not a database": start again
                self._close()
                self.path.unlink()
                count = 0
            self._off = False
            return count

    def close(self) -> None:
        with self._lock:
            self._close()

    def _close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
