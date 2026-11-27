# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

import json
import logging

import pytest

from appcategorizer import cli
from appcategorizer.results import Evidence, Result, Vote

CATEGORIES = {"GIMP": "Media Creation", "Slack": "Communication & Collaboration"}


class FakeCategorizer:
    created = []

    def __init__(self, mode="local", **options):
        self.mode, self.options, self.on_progress = mode, options, None
        FakeCategorizer.created.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def categorize_many(self, names, concurrency=4, on_result=None):
        results = []
        for name in names:
            if name == "Interrupt":
                raise KeyboardInterrupt
            if name in CATEGORIES:
                r = Result(name, CATEGORIES[name], 0.9, self.mode,
                           votes=(Vote("flathub", CATEGORIES[name], 1.0, "model"),),
                           evidence=(Evidence("flathub", name, 1.0, ("Graphics",), ("An app",)),))
            elif name in ODD:
                r = ODD[name]
            else:
                r = Result(name, "Others", 0.0, self.mode, error="RuntimeError: nope")
            if on_result:
                on_result(r)
            results.append(r)
        return results


ODD = {
    "Paint.NET [beta]": Result("Paint.NET [beta]", "Media Creation", 0.9, "local", evidence=(
        Evidence("apple", "Paint.NET [beta]", 1.0, ("[bold]",), ("Installs to [/usr/local] by default",)),)),
    "=HYPERLINK(\"http://x\")": Result("=HYPERLINK(\"http://x\")", "Others", 0.0, "local"),
    "微信": Result("微信", "Communication & Collaboration", 0.9, "local", failed_sources=("apple",)),
}


class FakeCache:
    cleared = 0

    def clear(self):
        FakeCache.cleared += 1
        return 3


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeCategorizer.created.clear()
    FakeCache.cleared = 0
    monkeypatch.setattr(cli, "Categorizer", FakeCategorizer)
    monkeypatch.setattr(cli, "ResultCache", FakeCache)


def test_single_name_prints_the_category(capsys):
    assert cli.main(["GIMP"]) == 0
    assert capsys.readouterr().out == "Media Creation\n"


def test_several_names_when_piped(capsys):
    assert cli.main(["GIMP", "Slack"]) == 0
    assert capsys.readouterr().out == "GIMP\tMedia Creation\nSlack\tCommunication & Collaboration\n"


def test_json_output(capsys):
    assert cli.main(["GIMP", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["category"] == "Media Creation"
    assert data[0]["evidence"][0]["tags"] == ["Graphics"]


def test_csv_output_and_error_exit_code(capsys):
    assert cli.main(["GIMP", "Unknown", "--format", "csv"]) == 1
    out = capsys.readouterr()
    assert out.out.splitlines() == [
        "name,category,confidence,mode,cached,error",
        "GIMP,Media Creation,0.90,local,False,",
        "Unknown,Others,0.00,local,False,RuntimeError: nope",
    ]
    assert "nope" in out.err


def test_names_from_text_and_csv_files(tmp_path, capsys):
    (tmp_path / "apps.txt").write_text("# my apps\nGIMP\n\nSlack\n", encoding="utf-8")
    (tmp_path / "apps.csv").write_text("id,Name\n1,GIMP\n2,Slack\n", encoding="utf-8")
    for filename in ("apps.txt", "apps.csv"):
        assert cli.main(["-f", str(tmp_path / filename)]) == 0
        assert capsys.readouterr().out.count("\t") == 2


def test_options_are_passed_through(tmp_path):
    categories = tmp_path / "cats.json"
    categories.write_text('{"Games": "video games", "Tools": "utilities"}', encoding="utf-8")
    cli.main(["GIMP", "--mode", "llm", "--provider", "ollama", "--model", "qwen3", "--no-cache",
              "--sources", "flathub,steam", "--categories", str(categories)])
    created = FakeCategorizer.created[0]
    assert created.mode == "llm"
    assert created.options["provider"] == "ollama" and created.options["model"] == "qwen3"
    assert created.options["cache"] is False
    assert created.options["sources"] == ["flathub", "steam"]
    assert created.options["categories"] == {"Games": "video games", "Tools": "utilities"}


def test_explain_shows_sources(capsys):
    assert cli.main(["GIMP", "--explain"]) == 0
    out = capsys.readouterr().out
    assert "flathub" in out and "Graphics" in out and "votes:" in out


def test_clear_cache_alone(capsys):
    assert cli.main(["--clear-cache"]) == 0
    assert "Cleared 3" in capsys.readouterr().err
    assert not FakeCategorizer.created  # no Categorizer (nor LLM settings) needed


def test_clear_cache_works_with_no_cache(capsys):
    assert cli.main(["--clear-cache", "--no-cache"]) == 0
    assert FakeCache.cleared == 1


def test_names_in_brackets_are_shown_as_they_are(capsys):
    assert cli.main(["Paint.NET [beta]", "GIMP", "--explain"]) == 0
    out = capsys.readouterr().out
    assert "Paint.NET [beta]" in out and "[/usr/local]" in out and "[bold]" in out


def test_output_file_is_utf8_and_safe_for_excel(tmp_path, capsys):
    target = tmp_path / "results.csv"
    assert cli.main(["微信", '=HYPERLINK("http://x")', "--format", "csv", "-o", str(target)]) == 0
    assert capsys.readouterr().out == ""
    data = target.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")  # Excel needs the BOM to read UTF-8
    text = data.decode("utf-8-sig")
    assert "微信,Communication & Collaboration" in text
    assert "'=HYPERLINK" in text  # not run as a formula


def test_partial_results_are_mentioned(capsys):
    assert cli.main(["微信"]) == 0
    assert "without an answer from apple" in capsys.readouterr().err


def test_ctrl_c_keeps_finished_results(capsys):
    assert cli.main(["GIMP", "Interrupt", "Slack"]) == 130
    out = capsys.readouterr()
    assert "Interrupted" in out.err


@pytest.mark.parametrize("content, encoding", [
    ("Name;Publisher\nGIMP;GIMP Team\nSlack;Slack Technologies\n", "utf-8"),      # French/German Excel
    ("DisplayName,Version\nGIMP,2.10\nSlack,4.41\n", "utf-16"),                     # PowerShell 5.1 Export-Csv >
    ("Software,Version\nGIMP,2.10\nSlack,4.41\n", "cp1252"),
    ("Application\tÉditeur\nGIMP\tGIMP Team\nSlack\tSlack\n", "cp1252"),            # Excel "CSV (Comma delimited)"
])
def test_csv_files_from_common_programs(tmp_path, content, encoding):
    path = tmp_path / "apps.csv"
    path.write_bytes(content.encode(encoding))
    assert cli.read_names(path) == ["GIMP", "Slack"]


def test_text_file_with_utf16_bom(tmp_path):
    path = tmp_path / "apps.txt"
    path.write_bytes("GIMP\r\n# comment\r\nSlack\r\n".encode("utf-16"))
    assert cli.read_names(path) == ["GIMP", "Slack"]


def test_logs_go_to_stderr(monkeypatch):
    seen = {}
    monkeypatch.setattr(logging, "basicConfig", lambda **kw: seen.update(kw))
    cli.setup_logging(verbose=False)
    assert seen["handlers"][0].console.stderr


def test_list_sources_and_providers(capsys, monkeypatch):
    monkeypatch.setattr(cli, "Categorizer", None)  # must not be needed
    assert cli.main(["--list-sources"]) == 0
    assert "wikidata" in capsys.readouterr().out
    assert cli.main(["--list-providers"]) == 0
    assert "anthropic" in capsys.readouterr().out
