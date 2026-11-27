# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Name cleaning and matching.

``match_score`` says how sure we are that a name returned by a store is the app
that was asked for (1.0 = same name). Sources only keep results at or above
their threshold, and the score also weights that source's vote.
"""

import re
import unicodedata

MIN_MATCH = 0.6
STRICT_MATCH = 0.85

# Extra words that do not change which product a name refers to.
_GENERIC = frozenset(
    """app apps application browser web desktop client editor player media studio ide
    esr stable beta nightly free pro the for linux windows mac macos os edition official
    bin git appimage flatpak snap portable lite community version""".split()
)
_VENDORS = frozenset(
    """google microsoft adobe mozilla apple gnu kde gnome jetbrains oracle amazon meta
    facebook valve canonical ibm""".split()
)
# Installer and launcher file types people may paste instead of an app name.
_PACKAGE_FILES = frozenset("exe msi msix app dmg pkg appimage deb rpm snap flatpakref lnk".split())
_VERSION = re.compile(r"(?i)v?\d+(\.\d+)+[a-z]*\d*")
_BRACKETS = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")
_INSTALLER_WORDS = frozenset("setup installer install x64 x86 win32 win64 amd64 arm64 portable".split())
_TITLE_SPLIT = re.compile(r"\s+[-–—:|]\s+|:\s+")


def clean_app_name(raw: str) -> str:
    """Turn a raw app or file name into a search query (``vlc-3.0.20-win64.exe`` -> ``vlc``)."""
    name = raw.strip()
    stem, dot, extension = name.rpartition(".")
    if dot and stem and extension.lower() in _PACKAGE_FILES:
        name = stem
    # Inventories add notes in brackets: "7-Zip 23.01 (x64)", "Paint.NET [beta]".
    name = _BRACKETS.sub(" ", name).strip() or name
    name = re.sub(r"(?i)x86[_-]64", "x64", name)
    words = name.replace("_", " ").split(" ")
    # "7-Zip" -> "7 Zip", but leave "Code::Blocks" or "C++" alone.
    words = " ".join(re.sub(r"(?<=\w)-(?=\w)", " ", word) for word in words).split()
    # Installer file names carry versions and installer words: "Firefox Setup 120.0",
    # "vlc 3.0.20 win64". The first word is always kept ("Setup Factory").
    kept = words[:1] + [w for w in words[1:] if not _VERSION.fullmatch(w) and w.lower() not in _INSTALLER_WORDS]
    return " ".join(kept)


def normalize(text: str) -> str:
    """Lowercase words for comparing names, in any script; accents on Latin letters are dropped."""
    text = _fold_accents(text).casefold().replace("&", " and ").replace("+", " plus ")
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


def _fold_accents(text: str) -> str:
    # Only marks on ASCII letters go ("é" -> "e"); elsewhere a mark makes another
    # letter (Japanese "ガ", Cyrillic "й"), so it stays.
    out: list[str] = []
    for char in unicodedata.normalize("NFKD", text):
        if unicodedata.combining(char) and out and out[-1].isascii():
            continue
        out.append(char)
    return unicodedata.normalize("NFC", "".join(out))


def tokens(text: str) -> list[str]:
    return normalize(text).split()


def package_names(query: str) -> list[str]:
    """Likely Linux package names for a query (``visual studio code`` -> two variants)."""
    # "Xournal++" is packaged as "xournalpp"; a lone "+" ("Disney+") is dropped.
    words = [w for w in normalize(query.replace("++", "pp")).split() if w != "plus"]
    variants = ["-".join(words), "".join(words)]
    return [v for i, v in enumerate(variants) if v and v not in variants[:i]]


def title_variants(title: str) -> list[str]:
    """A store title plus its part before a subtitle (``Spotify - Music`` -> ``Spotify``)."""
    title = title.strip()
    head = _TITLE_SPLIT.split(title, maxsplit=1)[0].strip()
    return [title, head] if head and head != title else [title]


def _find(haystack: list[str], needle: list[str]) -> int:
    n = len(needle)
    for i in range(len(haystack) - n + 1):
        if haystack[i:i + n] == needle:
            return i
    return -1


def match_score(query: str, candidate: str) -> float:
    q, c = tokens(query), tokens(candidate)
    if not q or not c:
        return 0.0
    if q == c or "".join(q) == "".join(c):
        return 1.0

    short, long_ = (q, c) if len(q) <= len(c) else (c, q)
    at = _find(long_, short)
    if at >= 0:
        extra = long_[:at] + long_[at + len(short):]
        if all(t in _GENERIC or t in _VENDORS or t.isdigit() for t in extra):
            return 0.9
        # "spotify" -> "Spotify Music and Podcasts" is plausible; "zoom" -> "jQuery zoom
        # plugin" or "visual studio code" -> "Visual Studio" usually is another product.
        if long_ is c and at == 0 and len("".join(short)) >= 4:
            return 0.7
        return 0.4

    # No fuzzy matching: near-identical spellings are usually other products
    # ("Stacer" vs "Stacker", "Hoppscotch" vs "Hopscotch", "Audacity" vs "Audacious").
    return 0.0


def best_match(query: str, names: list[str]) -> float:
    return max((match_score(query, v) for n in names if n for v in title_variants(n)), default=0.0)
