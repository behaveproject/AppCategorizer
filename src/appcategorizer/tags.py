# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Lookup table from store categories/genres to the default categories.

Stores already label apps by hand (Flathub ``WebBrowser``, Apple ``Productivity``,
Steam ``Indie``, Debian section ``graphics``, Wikidata ``web browser`` ...).
Known labels vote directly; anything not listed here is passed to the model as
text instead. Only used with the default category set.
"""

from .categories import Category
from .matching import normalize

B = Category.INTERNET_BROWSERS
P = Category.PRODUCTIVITY
C = Category.COMMUNICATION
E = Category.ENTERTAINMENT
U = Category.UTILITIES
M = Category.MEDIA_CREATION
D = Category.DEVELOPMENT

_TABLE: dict[Category, str] = {
    B: """webbrowser; web browser; browser; browsers; web browsers""",
    P: """office; productivity; wordprocessor; word processor; spreadsheet; presentation;
        calendar; contactmanagement; projectmanagement; project management; finance;
        office suite; note taking; note taking software; note taking application;
        personal information manager; reference management software; pdf reader;
        document viewer; spreadsheet software; word processing software; task management""",
    C: """chat; instantmessaging; instant messaging; ircclient; irc client; email; e mail;
        email client; mail; videoconference; video conferencing; videoconferencing software;
        telephony; voip; voip software; social; social networking; communication;
        instant messaging client; messaging; collaboration; team collaboration software""",
    E: """game; games; video game; entertainment; music; player; audio player; video player;
        media player; media player software; music player; music streaming service; tv;
        emulator; video game console emulator; action; adventure; casual; indie; rpg;
        role playing; role playing game; strategy; simulation; racing; sports; puzzle;
        arcade; platformer; shooter; massively multiplayer; actiongame; adventuregame;
        arcadegame; boardgame; blocksgame; cardgame; kidsgame; logicgame; roleplaying;
        sportsgame; strategygame; managerial; fighting; real time strategy;
        turn based strategy; city builder""",
    U: """utility; utilities; utilities and tools; system; security; filemanager; file manager;
        filetools; filesystem; archiving; compression; file archiver; diskburning; monitor;
        backup software; antivirus software; disk partitioning software; partition editor;
        system monitor; admin; utils; disk utility; file synchronization""",
    M: """graphics; photography; graphics and design; photo and video; multimedia design;
        design and illustration; photo editing; video production; audio production;
        animation and modeling; rastergraphics; vectorgraphics; 2dgraphics; 3dgraphics;
        audiovideoediting; recorder; midi; mixer; sequencer; art and design;
        raster graphics editor; vector graphics editor; graphics software;
        3d computer graphics software; digital audio workstation; audio editing software;
        video editing software; image editing software; image viewer and editor;
        scorewriter; animation software; digital painting software""",
    D: """development; developer tools; ide; debugger; revisioncontrol; version control;
        version control system; devel; vcs; editors; programming; programming tool;
        integrated development environment; text editor; source code editor; texteditor;
        terminalemulator; terminal emulator; database; webdevelopment; game development;
        api client; guidesigner; profiling; building; compiler; interpreters""",
}

TAG_TABLE: dict[str, str] = {
    normalize(tag): str(category)
    for category, raw in _TABLE.items()
    for tag in raw.replace("\n", " ").split(";")
    if tag.strip()
}

# Labels that say nothing about the category: dropped instead of sent to the model.
GENERIC_TAGS = frozenset(
    normalize(t)
    for t in (
        "software", "free software", "free and open source software", "open source software",
        "application", "computer program", "mobile app", "freeware", "proprietary software",
        "cross platform software", "app", "apps", "program", "tool", "featured", "lifestyle",
        "education", "science", "network", "audiovideo", "video", "sound", "web", "net",
        "misc", "text", "x11", "gnome", "kde", "qt", "gtk", "linux", "windows", "steam",
    )
)


def split_tags(tags) -> tuple[dict[str, float], list[str]]:
    """Return (category -> share of mapped tags, tags left for the model)."""
    counts: dict[str, float] = {}
    leftover: list[str] = []
    for tag in tags:
        key = normalize(tag)
        if not key or key in GENERIC_TAGS:
            continue
        category = TAG_TABLE.get(key)
        if category:
            counts[category] = counts.get(category, 0.0) + 1.0
        else:
            leftover.append(tag)
    total = sum(counts.values())
    return {k: v / total for k, v in counts.items()} if total else {}, leftover
